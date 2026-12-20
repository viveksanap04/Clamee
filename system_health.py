"""Read-only integrated Clamee health checks. No Firebase requests or control writes."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
TARGETS = {'temperature', 'humidity'}
HORIZONS = {8, 16, 24, 32, 40, 48, 56}


def load_json(path):
    result = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(result, dict):
        raise ValueError('Expected a JSON object')
    return result


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def age_ms(now, stamp):
    if not numeric(stamp):
        raise ValueError('Missing or invalid timestamp')
    return (now - stamp) / 1000


def reading_ok(row):
    return (isinstance(row, dict) and numeric(row.get('temperature'))
            and numeric(row.get('humidity'))
            and -40 <= row['temperature'] <= 80 and 0 <= row['humidity'] <= 100)


def cache_check(root, now):
    cache = load_json(root / 'outputs/ingestion/recent.json')
    records = cache.get('records')
    if cache.get('version') != 1 or not isinstance(records, list) or not 1 <= len(records) <= 180:
        raise ValueError('Invalid cache format or empty cache')
    ids = [r.get('record_id') for r in records if isinstance(r, dict)]
    if len(ids) != len(records) or any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError('Invalid or duplicate record IDs')
    valid = [r for r in records if reading_ok(r) and r.get('status') is True
             and numeric(r.get('timestamp')) and 0 <= age_ms(now, r['timestamp'])]
    if not valid:
        raise ValueError('No valid non-future sensor readings')
    newest = max(r['timestamp'] for r in valid)
    cache_age = age_ms(now, cache.get('fetched_ms'))
    sensor_age = age_ms(now, newest)
    status = 'PASS' if 0 <= cache_age <= 15 and 0 <= sensor_age <= 20 else 'FAIL'
    return status, {'cached_records': len(records), 'valid_records': len(valid),
                    'cache_age_seconds': round(cache_age, 2), 'sensor_age_seconds': round(sensor_age, 2),
                    'newest_ms': newest, 'fetched_ms': cache['fetched_ms']}, ids


def forecast_check(root, now):
    data = load_json(root / 'outputs/adaptive/latest_forecast.json')
    stamp = data.get('updated_ms')
    age = age_ms(now, stamp)
    origin = data.get('origin_ms')
    origin_age = age_ms(now, origin) if numeric(origin) else None
    predictions = data.get('forecast', [])
    valid_targets = set()
    invalid = 0
    for row in predictions:
        target, h = row.get('target'), row.get('horizon')
        value, target_ms = row.get('prediction'), row.get('target_ms')
        valid = (target in TARGETS and h in HORIZONS and numeric(value)
                 and numeric(target_ms) and numeric(origin)
                 and row.get('origin_ms') == origin and target_ms == origin + h * 1000
                 and target_ms > stamp
                 and (-40 <= value <= 80 if target == 'temperature' else 0 <= value <= 100))
        if not valid:
            invalid += 1
        elif target_ms > now and row.get('model') == 'Selected policy':
            valid_targets.add(target)
    ready = (data.get('status') == 'Forecast ready' and data.get('firebase_writes') is False
             and 0 <= age <= 20 and origin_age is not None and 0 <= origin_age <= 20
             and not invalid and valid_targets == TARGETS)
    cadence = data.get('observed_interval_seconds')
    recommendation = data.get('recommended_interval_seconds')
    if cadence not in (None, 2, 4, 8) or recommendation not in (None, 2, 4, 8):
        ready = False
    return ('PASS' if ready else 'FAIL'), {
        'engine_status': str(data.get('status', 'Unknown'))[:100],
        'updated_ms': stamp, 'snapshot_age_seconds': round(age, 2),
        'origin_age_seconds': round(origin_age, 2) if origin_age is not None else None,
        'future_targets': sorted(valid_targets), 'invalid_forecast_rows': invalid,
        'observed_interval_seconds': cadence, 'recommended_interval_seconds': recommendation,
        'selected_models': data.get('selected_models', {})}


def archive_check(root, ids):
    path = root / 'dataset/archive/sensor_history.sqlite3'
    if not path.is_file():
        return 'FAIL', {'reason': 'Archive file missing'}
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
        count, last = conn.execute('SELECT COUNT(*), MAX(archived_utc) FROM records').fetchone()
        cursor = conn.execute("SELECT value FROM metadata WHERE name='cursor'").fetchone()
        matched = conn.execute('SELECT COUNT(*) FROM records WHERE record_id IN (' +
                               ','.join('?' for _ in ids) + ')', ids).fetchone()[0] if ids else 0
    status = 'PASS' if count > 0 and cursor and matched > 0 else 'WARN' if count > 0 else 'FAIL'
    return status, {'archived_records': count, 'last_saved_utc': last,
                    'recent_cache_ids_archived': matched, 'recent_cache_ids_checked': len(ids),
                    'archive_bytes': path.stat().st_size, 'checkpoint_present': bool(cursor),
                    'note': 'Recent overlap can lag during initial history backfill; not a completeness audit.'}


def ledger_check(root):
    path = root / 'outputs/adaptive/forecasts.sqlite3'
    if not path.is_file():
        return 'FAIL', {'reason': 'Forecast ledger missing'}
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
        total, matched, invalid = conn.execute('''SELECT COUNT(*), COUNT(actual),
            COALESCE(SUM(CASE WHEN issued_ms >= target_ms THEN 1 ELSE 0 END), 0)
            FROM forecasts''').fetchone()
    status = 'FAIL' if invalid or not total else 'WARN' if not matched else 'PASS'
    return status, {'issued_predictions': total, 'matched_actuals': matched,
                    'predictions_issued_too_late': invalid}


def dashboard_check(port):
    with urlopen(f'http://127.0.0.1:{port}/api/adaptive/', timeout=5) as response:
        if response.status != 200:
            raise ValueError('Dashboard HTTP error')
        data = json.loads(response.read(2_000_000))
    with urlopen(f'http://127.0.0.1:{port}/adaptive/', timeout=5) as response:
        page_ok = response.status == 200 and 'text/html' in response.headers.get('Content-Type', '')
    status = 'PASS' if page_ok and data.get('sensor_fresh') is True and data.get('status') == 'Forecast ready' else 'FAIL'
    return status, {'http_page_ok': page_ok, 'api_status': str(data.get('status', 'Unknown'))[:100],
                    'sensor_fresh': data.get('sensor_fresh') is True,
                    'archive_status': data.get('archive', {}).get('status')}


def check_all(root=ROOT, port=8000, now=None, http=dashboard_check):
    now = int(time.time()*1000) if now is None else now
    results = {}
    ids = []
    try:
        status, info, ids = cache_check(root, now)
        results['ingestion'] = {'status': status, **info}
    except Exception as exc:
        results['ingestion'] = {'status': 'FAIL', 'error_type': type(exc).__name__}
    for name, func in [('forecasting', lambda: forecast_check(root, now)),
                       ('forecast_ledger', lambda: ledger_check(root)),
                       ('archive', lambda: archive_check(root, ids)),
                       ('dashboard', lambda: http(port))]:
        try:
            status, info = func()
            results[name] = {'status': status, **info}
        except Exception as exc:
            # Do not include exception texts (could contain private paths or payloads).
            results[name] = {'status': 'FAIL', 'error_type': type(exc).__name__}
    return results


def progress(first, last):
    result = {}
    for service, key in [('ingestion', 'newest_ms'), ('forecasting', 'updated_ms'),
                         ('archive', 'archived_records'), ('forecast_ledger', 'matched_actuals')]:
        a, b = first.get(service, {}).get(key), last.get(service, {}).get(key)
        status = 'WARN' if not numeric(a) or not numeric(b) else 'PASS' if b > a else 'WARN'
        if service == 'ingestion' and status != 'PASS':
            status = 'FAIL'
        if service == 'forecasting' and status != 'PASS':
            status = 'FAIL'
        result[service] = {'status': status, 'metric': key, 'before': a, 'after': b,
                           'note': 'No progress may mean archive caught up, no new matches, or a stopped worker.'}
    return result


def print_results(results):
    for name, detail in results.items():
        print(f"{detail['status']:4} | {name:16} | " +
              json.dumps({k:v for k,v in detail.items() if k not in ('status','note')}, ensure_ascii=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--watch', type=int, default=0, help='Check again after N seconds, e.g. 75')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or not 0 <= args.watch <= 3600:
        parser.error('Invalid port or watch duration')
    print('Clamee integrated health check | read-only; no Firebase requests')
    first = check_all(port=args.port)
    print_results(first)
    report = {'checked_utc': datetime.now(timezone.utc).isoformat(), 'initial': first}
    final = first
    growth = {}
    if args.watch:
        print(f'Waiting {args.watch} s for live pipeline progress...', flush=True)
        time.sleep(args.watch)
        final = check_all(port=args.port)
        print_results(final)
        growth = progress(first, final)
        print('\nProgress:'); print_results(growth)
        report.update(final=final, progress=growth)
    statuses = [r['status'] for r in [*final.values(), *growth.values()]]
    overall = 'FAIL' if 'FAIL' in statuses else 'WARN' if 'WARN' in statuses else 'PASS'
    report['overall'] = overall
    if args.watch:
        report['initial_failure_detected'] = any(r['status']=='FAIL' for r in first.values())
    path = ROOT/'outputs/health/system_health.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')
    temp.replace(path)
    print('\nOverall:', overall, '| Report:', path.relative_to(ROOT))
    print('Not tested: control writes, hardware interval changes, full archive completeness, retraining, recovery, cloud hosting.')
    return 1 if overall == 'FAIL' else 0


if __name__ == '__main__':
    raise SystemExit(main())
