"""Read-only Firebase shadow forecasting. Independent local ledger and snapshot."""
import argparse
from contextlib import closing
import json
import sqlite3
import time

import numpy as np
import pandas as pd

from data_bridge import fetch_recent
from src.data import clean_records, regularize
from src.settings import ROOT, OUTPUTS
from src.model_selector import CONFIG, HORIZONS, TARGETS, choose_model, load_candidates
from src.adaptive_sampling import observed_interval, recommend_interval, eligible_window

OUT = OUTPUTS / 'adaptive'


def ms(timestamp):
    """Convert a pandas timestamp to Unix milliseconds."""
    return int(timestamp.timestamp() * 1000)


def load_policies():
    """Load the frozen model-selection and sampling policies used by this runner."""
    selection = json.loads((OUTPUTS / 'model_selection/selection_policy.json').read_text(encoding='utf-8'))
    sampling = json.loads((OUTPUTS / 'sampling_policy.json').read_text(encoding='utf-8'))
    if selection.get('selection_split') != 'validation' or selection.get('horizons_seconds') != list(HORIZONS):
        raise ValueError('Expected the frozen validation selection policy')
    rules = selection['rules']
    if len(rules) != 6 or {(r['target'], r['step_seconds']) for r in rules} != {(t, s) for t in TARGETS for s in CONFIG}:
        raise ValueError('Expected six distinct selection rules')
    for rule in rules:
        if rule['selected_model'] not in ('Persistence', f"LSTM {rule['step_seconds']}s"):
            raise ValueError('Invalid selected model')
    return selection, sampling


def forecast(grid, clean, now, selection, sampling, candidates=None):
    """Select using actual cadence, never the recommended interval."""
    if grid.empty or not grid.observed.iloc[-1]:
        raise ValueError('No valid closed observation bucket')
    origin = grid.index[-1]
    age = (now - origin).total_seconds()
    if age < 0 or age > 20:
        raise ValueError('Latest observation is stale or future-dated')
    closed = clean.loc[clean.timestamp < now.floor('2s')]
    step = observed_interval(closed)
    recommendation = recommend_interval(closed, step, sampling)
    window = eligible_window(grid, step)
    rows, selected, notes = [], {}, []
    for target in TARGETS:
        last = float(grid[target].iloc[-1])
        if not np.isfinite(last):
            raise ValueError('Invalid latest observation')
        lstm = None
        if candidates is not None and window is not None:
            model, scaler = candidates[step][target]
            past, future = CONFIG[step]
            x = scaler.transform(window[[target]].to_numpy()).astype('float32').reshape(1, past, 1)
            scaled = np.asarray(model.predict(x, verbose=0))
            if scaled.shape == (1, future):
                estimate = scaler.inverse_transform(scaled.reshape(-1, 1)).ravel()
                if np.isfinite(estimate).all() and ((estimate >= (-40 if target == 'temperature' else 0)) & (estimate <= (80 if target == 'temperature' else 100))).all():
                    lstm = estimate
            if lstm is None:
                notes.append(f'{target}: rejected invalid LSTM output')
        preferred = choose_model(selection, target, step, lstm_ready=True)
        chosen = choose_model(selection, target, step, lstm_ready=lstm is not None)
        if chosen != preferred:
            notes.append(f'{target}: persistence fallback; compatible LSTM not ready')
        selected[target] = chosen
        for h in HORIZONS:
            target_ms = ms(origin) + h * 1000
            value = last if chosen == 'Persistence' else float(lstm[h // step - 1])
            rows.append(dict(origin_ms=ms(origin), target_ms=target_ms, horizon=h, target=target,
                             model='Selected policy', selected_model=chosen, prediction=value))
            rows.append(dict(origin_ms=ms(origin), target_ms=target_ms, horizon=h, target=target,
                             model='Persistence', selected_model='Persistence', prediction=last))
            if lstm is not None:
                rows.append(dict(origin_ms=ms(origin), target_ms=target_ms, horizon=h, target=target,
                                 model=f'LSTM {step}s', selected_model=f'LSTM {step}s', prediction=float(lstm[h // step - 1])))
    if step is None:
        notes.append('Cadence mixed or unknown: persistence only, no sampling recommendation')
    return dict(status='Forecast ready', origin_ms=ms(origin), observed_interval_seconds=step,
                recommended_interval_seconds=recommendation, selected_models=selected, notes=notes), rows


def update_ledger(path, grid, rows, issued_ms):
    """Score only observed closed buckets; retain first issued prediction per origin."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as conn, conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS forecasts (
            origin_ms INTEGER, target_ms INTEGER, horizon INTEGER, target TEXT,
            model TEXT, selected_model TEXT, prediction REAL, issued_ms INTEGER, actual REAL,
            PRIMARY KEY(origin_ms, target_ms, target, model))''')
        conn.execute('CREATE INDEX IF NOT EXISTS target_index ON forecasts(target_ms, target)')
        conn.executemany('''INSERT OR IGNORE INTO forecasts
            (origin_ms,target_ms,horizon,target,model,selected_model,prediction,issued_ms)
            VALUES (:origin_ms,:target_ms,:horizon,:target,:model,:selected_model,:prediction,:issued_ms)''',
            [dict(r, issued_ms=issued_ms) for r in rows if r['target_ms'] > issued_ms])
        actuals = [(float(row[t]), ms(stamp), t) for stamp, row in grid.loc[grid.observed].iterrows() for t in TARGETS]
        conn.executemany('''UPDATE forecasts SET actual=? WHERE target_ms=? AND target=?
            AND actual IS NULL AND issued_ms < target_ms''', actuals)
        result = pd.read_sql_query('''SELECT target, model, horizon AS seconds_ahead,
            COUNT(*) AS matched, AVG(ABS(prediction-actual)) AS MAE,
            AVG((prediction-actual)*(prediction-actual)) AS MSE
            FROM forecasts WHERE actual IS NOT NULL GROUP BY target,model,horizon
            ORDER BY target,model,horizon''', conn)
    result['RMSE'] = np.sqrt(result.pop('MSE'))
    return result


def save_snapshot(payload, directory=OUT):
    """Write one atomic forecast snapshot so dashboard readers never see partial JSON."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'latest_forecast.json'
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding='utf-8')
    temp.replace(path)


def run_once(selection, sampling, candidates=None, cache=None, directory=OUT):
    """Generate, evaluate and save one bounded shadow-forecast cycle."""
    # Bounded incremental reads, preserving the working bridge and its rules.
    since = None if cache is None or cache.empty else pd.to_numeric(cache.timestamp, errors='coerce').max()
    recent = fetch_recent(limit=180, since_ms=None if pd.isna(since) else since)
    raw = recent if cache is None else pd.concat([cache, recent], ignore_index=True)
    raw = raw.drop_duplicates('record_id', keep='last').sort_values('timestamp').tail(180)
    clean = clean_records(raw)
    now = pd.Timestamp.now(tz='UTC')
    # Bound resampling even if old offline records arrive after a long outage.
    clean = clean.loc[(clean.timestamp >= now - pd.Timedelta(minutes=30)) & (clean.timestamp <= now)]
    grid = regularize(clean, now=now)
    try:
        info, rows = forecast(grid, clean, now, selection, sampling, candidates)
    except ValueError as exc:
        info, rows = dict(status=str(exc), origin_ms=None, observed_interval_seconds=None,
                          recommended_interval_seconds=None, selected_models={}, notes=[]), []
    issued_ms = ms(pd.Timestamp.now(tz='UTC'))
    rows = [r for r in rows if r['target_ms'] > issued_ms]
    if info['status'] == 'Forecast ready' and not rows:
        info['status'] = 'No future forecast horizons remain'
    metrics = update_ledger(directory / 'forecasts.sqlite3', grid, rows, issued_ms)
    metrics.to_csv(directory / 'live_metrics.csv', index=False)
    history = [dict(timestamp_ms=ms(t), temperature=float(r.temperature), humidity=float(r.humidity))
               for t, r in grid.loc[grid.observed].tail(180).iterrows()]
    save_snapshot(dict(info, mode='shadow', firebase_writes=False, updated_ms=issued_ms,
                       actual=history, forecast=rows, metrics=metrics.to_dict('records')), directory)
    print(info['status'], '| observed:', info['observed_interval_seconds'], '| recommended:',
          info['recommended_interval_seconds'], '| selected:', info['selected_models'], flush=True)
    return raw


def main():
    """Run one shadow cycle or repeat it until the process is interrupted."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--once', action='store_true')
    p.add_argument('--poll', type=float, default=5)
    p.add_argument('--compare-lstm', action='store_true', help='Also score the compatible LSTM in shadow mode')
    args = p.parse_args()
    if not np.isfinite(args.poll) or args.poll <= 0:
        p.error('--poll must be positive and finite')
    selection, sampling = load_policies()
    needs_lstm = args.compare_lstm or any(r['selected_model'] != 'Persistence' for r in selection['rules'])
    candidates = load_candidates(ROOT) if needs_lstm else None
    cache = None
    while True:
        try:
            cache = run_once(selection, sampling, candidates, cache)
        except Exception as exc:
            # Do not leave an old snapshot marked ready after a failed request.
            save_snapshot(dict(status=f'Shadow cycle failed: {type(exc).__name__}', mode='shadow',
                               firebase_writes=False, updated_ms=ms(pd.Timestamp.now(tz='UTC')),
                               selected_models={}, actual=[], forecast=[], metrics=[]))
            if args.once:
                raise
            print('Shadow cycle failed:', type(exc).__name__, flush=True)
        if args.once:
            return
        time.sleep(args.poll)


if __name__ == '__main__':
    main()
