"""Calibrate and monitor Clamee sensor anomalies; read-only for Firebase."""
import argparse
import json
from pathlib import Path
import time
from src.anomaly_detection import calibrate, inspect_cache

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs/anomaly'
POLICY = OUT / 'thresholds.json'
CACHE = ROOT / 'outputs/ingestion/recent.json'


def write_json(path, data):
    """Write a JSON snapshot atomically so readers never observe a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, indent=2, allow_nan=False), encoding='utf-8')
    temp.replace(path)


def train():
    """Fit anomaly thresholds from valid historical intervals and save local JSON."""
    import pandas as pd
    from src.data import load_data, clean_records, regularize, split_grid
    print('Calibrating on your CSV training split. No live writes.', flush=True)
    clean = clean_records(pd.concat(load_data().values(), ignore_index=True))
    splits = split_grid(regularize(clean))
    result = calibrate(splits)
    result['valid_unique_records'] = len(clean)
    write_json(POLICY, result)
    print(json.dumps(result, indent=2))
    print('Saved:', POLICY.relative_to(ROOT))


def monitor():
    """Check the shared sensor cache once and save the current anomaly snapshot."""
    policy = json.loads(POLICY.read_text(encoding='utf-8'))
    if policy.get('version') != 1:
        raise ValueError('Incompatible anomaly policy; train again')
    now = int(time.time()*1000)
    try:
        data = json.loads(CACHE.read_text(encoding='utf-8'))
        result = inspect_cache(data, policy, now)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result = dict(status='Cache or policy unavailable: '+type(exc).__name__, flags=[], checked=0, latest_ms=None)
    result.update(updated_ms=now, firebase_writes=False, window_seconds=60)
    write_json(OUT/'latest_anomalies.json', result)
    print(result['status'], '| checked:', result['checked'], '| flags:', len(result['flags']), flush=True)
    for event in result['flags'][-10:]:
        print(json.dumps(event), flush=True)
    return result


def main():
    """Train anomaly thresholds or run the read-only sensor monitor."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['train','once','monitor'])
    p.add_argument('--poll', type=int, default=10)
    args = p.parse_args()
    if args.poll < 5:
        p.error('Use poll >= 5 seconds')
    if args.mode == 'train':
        train()
        return
    try:
        while True:
            monitor()
            if args.mode == 'once':
                break
            time.sleep(args.poll)
    except KeyboardInterrupt:
        print('Monitor stopped.')

if __name__ == '__main__':
    main()
