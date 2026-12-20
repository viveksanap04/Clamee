"""Read-only dashboard data adapter. No Firebase, training or control writes."""
import csv
import json
import math
import sqlite3
import time
from pathlib import Path
from contextlib import closing
from functools import lru_cache

ROOT = Path(__file__).resolve().parents[2]
TARGETS = ('temperature', 'humidity')
MODELS = ('Persistence', 'Selected policy', 'LSTM 2s', 'LSTM 4s', 'LSTM 8s')


def number(x):
    try:
        if isinstance(x, bool):
            return None
        x = float(x)
        return x if math.isfinite(x) else None
    except (ValueError, TypeError, OverflowError):
        return None


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def records(data, key):
    value = data.get(key, [])
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def metric(row, offline=False):
    target, model = row.get('target'), row.get('model')
    h = number(row.get('seconds_ahead'))
    if target not in TARGETS or model not in MODELS or h not in (8,16,24,32,40,48,56):
        return None
    mae, rmse = number(row.get('MAE')), number(row.get('RMSE'))
    count = number(row.get('matched_origins' if offline else 'matched'))
    if any(x is None or x < 0 for x in (mae, rmse, count)) or count == 0:
        return None
    result = dict(target=target, model=model, seconds_ahead=h, MAE=mae, RMSE=rmse, matched=int(count))
    if offline:
        result['step_seconds'] = number(row.get('step_seconds'))
    return result


@lru_cache(maxsize=8)
def archive_stats(path, bucket):
    # Cache expensive full counts for 30 seconds. Read-only URI never creates DB.
    if not path.is_file():
        return {'status': 'Archive not created'}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=1)) as con:
            count, latest = con.execute('SELECT COUNT(*), MAX(archived_utc) FROM records').fetchone()
        size = sum(p.stat().st_size for p in (path, Path(str(path)+'-wal')) if p.exists())
        return dict(status='Archive readable', records=count, bytes=size, last_saved_utc=latest)
    except (OSError, sqlite3.Error):
        return {'status': 'Archive unavailable or busy'}


def build_snapshot(root=ROOT, now_ms=None):
    root = Path(root)
    now = int(time.time()*1000) if now_ms is None else now_ms
    out = root/'outputs'
    raw = read_json(out/'adaptive/latest_forecast.json')
    stamp = number(raw.get('updated_ms'))
    fresh = stamp is not None and 0 <= now-stamp <= 20000
    actual = []
    for r in records(raw, 'actual')[-300:]:
        t, temp, hum = (number(r.get(k)) for k in ('timestamp_ms','temperature','humidity'))
        if t is not None and 0 < t <= now and temp is not None and hum is not None:
            actual.append(dict(timestamp_ms=t, temperature=temp, humidity=hum))
    actual.sort(key=lambda r:r['timestamp_ms'])
    sensor_age = (now-actual[-1]['timestamp_ms'])/1000 if actual else None
    sensor_fresh = sensor_age is not None and sensor_age <= 20
    ready = fresh and sensor_fresh and raw.get('status') == 'Forecast ready'
    forecast = []
    if ready:
        for r in records(raw,'forecast'):
            t, v = number(r.get('target_ms')), number(r.get('prediction'))
            if t is not None and t > now and v is not None and r.get('target') in TARGETS and r.get('model') in MODELS:
                forecast.append(dict(target_ms=t, prediction=v, target=r['target'], model=r['model']))
    step = number(raw.get('observed_interval_seconds')) if fresh and sensor_fresh else None
    rec = number(raw.get('recommended_interval_seconds')) if ready else None
    step = int(step) if step in (2,4,8) else None
    rec = int(rec) if rec in (2,4,8) else None
    selected = raw.get('selected_models', {})
    if not isinstance(selected, dict): selected = {}
    selected = {k:v for k,v in selected.items() if k in TARGETS and v in MODELS} if ready else {}
    metrics = [m for r in records(raw,'metrics') if (m:=metric(r)) is not None]
    # Failure snapshots have empty metrics; use last saved cumulative CSV as fallback.
    if not metrics:
        try:
            with (out/'adaptive/live_metrics.csv').open(encoding='utf-8',newline='') as f:
                metrics = [m for r in csv.DictReader(f) if (m:=metric(r)) is not None]
        except (OSError, csv.Error, UnicodeError): pass
    offline = []
    try:
        with (out/'model_selection/comparison_56_seconds.csv').open(encoding='utf-8',newline='') as f:
            offline = [m for r in csv.DictReader(f) if (m:=metric(r, True)) is not None]
    except (OSError,csv.Error,UnicodeError): pass
    policy = read_json(out/'model_selection/selection_policy.json')
    rules = [dict(target=r['target'], step_seconds=number(r.get('step_seconds')), selected_model=r['selected_model'], validation_mae=number(r.get('validation_mae'))) for r in records(policy,'rules') if r.get('target') in TARGETS and r.get('selected_model') in MODELS and number(r.get('step_seconds')) in (2,4,8)]
    status = ('Forecast ready' if forecast else 'Fresh observations; waiting for forecast') if ready else ('No adaptive snapshot' if not raw else 'Snapshot stale' if not fresh else 'Waiting for fresh sensor data' if not sensor_fresh else 'Engine waiting or cycle failed')
    return dict(status=status, updated_ms=stamp, sensor_age_seconds=sensor_age, sensor_fresh=bool(fresh and sensor_fresh), actual=actual, forecast=forecast, observed_interval_seconds=step, recommended_interval_seconds=rec, selected_models=selected, live_metrics=metrics, offline_metrics=offline, selection_rules=rules, archive=archive_stats(root/'dataset/archive/sensor_history.sqlite3',now//30000), retention_hours=24, firebase_count=None, cleanup_status='Not instrumented', control_status='Recommendation only; hardware application unverified', now_ms=now)
