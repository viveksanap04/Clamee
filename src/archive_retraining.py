"""Train offline candidates on new archived observations; never deploy automatically."""
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from datetime import datetime, timezone
import uuid

import joblib
import numpy as np
import pandas as pd
from .data import COLUMNS, clean_records, regularize
from .model_selector import CONFIG, TARGETS, matched_windows, score_predictions
from .residual_forecasting import fit_models, predictions, select_policy, selected_predictions

# Maximum raw timestamp across the three original Clamee CSV exports.
HISTORICAL_END = pd.Timestamp('2026-12-16T17:06:32Z')
MIN_ORIGINS = {'train': 200, 'validation': 50, 'test': 50}


class NotReady(Exception):
    """More archived data is needed; this is not a training failure."""


def read_fresh_archive(path, now, lookback_days=30):
    """Read a consistent SQLite snapshot without creating or changing the archive."""
    path = Path(path).resolve()
    if not path.is_file():
        raise NotReady('Archive missing; run data_archiver.py first.')
    now = pd.Timestamp(now)
    if now.tzinfo is None or not 1 <= lookback_days <= 30:
        raise ValueError('Use timezone-aware now and a lookback of 1–30 days.')
    lower = max(HISTORICAL_END.floor('2s') + pd.Timedelta(seconds=2),
                (now - pd.Timedelta(days=lookback_days)).ceil('2s'))
    upper = now.floor('2s')  # only completed buckets
    rows = []
    counts = dict(scanned=0, outside_window=0, invalid_payload=0)
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=30)) as conn:
        conn.execute('BEGIN')
        row = conn.execute("SELECT value FROM metadata WHERE name='source'").fetchone()
        if not row or not row[0].endswith('/02_history'):
            raise ValueError('Archive source missing or incompatible.')
        source = row[0]
        for key, payload in conn.execute('SELECT record_id,payload FROM records'):
            counts['scanned'] += 1
            try:
                obj = json.loads(payload)
                if not isinstance(obj, dict) or isinstance(obj.get('timestamp'), bool):
                    raise ValueError()
                stamp = float(obj['timestamp'])
                if not np.isfinite(stamp) or not stamp.is_integer():
                    raise ValueError()
            except (TypeError, ValueError, KeyError, OverflowError):
                counts['invalid_payload'] += 1
                continue
            if not lower.timestamp()*1000 <= stamp < upper.timestamp()*1000:
                counts['outside_window'] += 1
                continue
            rows.append(dict(record_id=key, timestamp=int(stamp), temperature=obj.get('temperature'),
                             humidity=obj.get('humidity'), status=obj.get('status')))
    if not rows:
        raise NotReady('No fresh archived records in the requested time window.')
    clean = clean_records(pd.DataFrame(rows, columns=COLUMNS))
    counts.update(in_window=len(rows), valid=len(clean), rejected_by_cleaning=len(rows)-len(clean))
    if clean.empty:
        raise NotReady('No valid fresh sensor records.')
    return clean, source, counts


def prepare(clean, previous_end=None, minimum=None):
    """Chronological windows with test buckets strictly after prior successful runs."""
    minimum = MIN_ORIGINS if minimum is None else minimum
    grid = regularize(clean)
    n = len(grid)
    a, b = int(n*.70), int(n*.85)
    if previous_end is not None:
        b = max(b, int(grid.index.searchsorted(pd.Timestamp(previous_end), side='right')))
    # If the reserved fresh test gets too small, don't reuse previously evaluated observations.
    if b >= n or a < 1 or b <= a:
        raise NotReady('No new disjoint test interval; collect more data.')
    splits = dict(train=grid.iloc[:a].copy(), validation=grid.iloc[a:b].copy(), test=grid.iloc[b:].copy())
    matches, ranges, coverage = {}, {}, {}
    for name, part in splits.items():
        if not bool(part.observed.iloc[0]):
            part.loc[part.index[0], list(TARGETS)] = np.nan
        coverage[name] = dict(rows=len(part), observed=int(part.observed.sum()))
        try:
            matched = matched_windows(part)
        except ValueError as exc:
            raise NotReady(f'{name}: {exc}; more consistent 2-second observations needed.') from exc
        count = len(matched[2])
        if count < minimum[name]:
            raise NotReady(f'{name}: {count} common origins; need at least {minimum[name]}.')
        matches[name] = matched
        ranges[name] = dict(start_utc=part.index[0].isoformat(), end_utc=part.index[-1].isoformat(), origins=count)
    return matches, ranges, coverage


def previous_evaluation(root, source):
    """Only completed run directories reserve test time; fail closed on corrupt reports."""
    ends = []
    for p in Path(root).glob('run_*/report.json'):
        report = json.loads(p.read_text(encoding='utf-8'))
        if report['archive_source'] != source:
            raise ValueError('Retraining runs belong to a different archive source.')
        ends.append(pd.Timestamp(report['evaluated_through_utc']))
    return max(ends) if ends else None


def run_training(archive, out, now=None, lookback_days=30, minimum=None):
    now = pd.Timestamp(datetime.now(timezone.utc) if now is None else now)
    clean, source, counts = read_fresh_archive(archive, now, lookback_days)
    out = Path(out)
    previous = previous_evaluation(out, source)
    matches, ranges, coverage = prepare(clean, previous, minimum)
    models = fit_models(matches['train'])
    val = score_predictions(predictions(matches['validation'], models))
    policy = select_policy(val, min_gain=.01)  # freeze before looking at test metrics
    test_predictions = predictions(matches['test'], models)
    selected = selected_predictions(test_predictions, policy)
    all_metrics = score_predictions(pd.concat([test_predictions, selected], ignore_index=True))
    report = dict(schema_version=1, created_utc=now.isoformat(), archive_source=source,
                  historical_cutoff_utc=HISTORICAL_END.isoformat(), counts=counts,
                  splits=ranges, coverage=coverage, evaluated_through_utc=ranges['test']['end_utc'],
                  prior_evaluated_through_utc=previous.isoformat() if previous is not None else None,
                  deployment_status='offline_only', selection_metric='mean validation MAE, 1% minimum gain',
                  sampling_assumption='fixed 2s input; 4s and 8s are epoch-aligned simulations')
    out.mkdir(parents=True, exist_ok=True)
    name = 'run_' + now.strftime('%Y%m%dT%H%M%SZ') + '_' + uuid.uuid4().hex[:8]
    # Commit complete artifacts as one directory. Incomplete staging is never a completed run.
    with tempfile.TemporaryDirectory(prefix='.staging_', dir=out) as tmp:
        staging = Path(tmp) / name
        staging.mkdir()
        for (step, target), model in models.items():
            joblib.dump(model, staging / f'ridge_{target}_{step}s.joblib')
        for filename, data in [('candidate_policy.json', policy), ('report.json', report)]:
            (staging / filename).write_text(json.dumps(data, indent=2, allow_nan=False), encoding='utf-8')
        val.to_csv(staging / 'validation_metrics.csv', index=False)
        all_metrics.to_csv(staging / 'test_metrics.csv', index=False)
        all_metrics[all_metrics.seconds_ahead == 56].to_csv(staging / 'comparison_56_seconds.csv', index=False)
        selected.to_csv(staging / 'selected_test_predictions.csv', index=False)
        staging.rename(out / name)
    return out / name, report, policy
