"""Explicit opt-in controller. Dry run by default; writes ONLY /03_sampling_control."""
import argparse
import json
import os
import time

import pandas as pd
from data_bridge import fetch_recent, connect
from src.data import clean_records
from src.settings import OUTPUTS
from src.adaptive_sampling import observed_interval, recommend_interval

CONTROL_PATH = '/03_sampling_control'
TTL_SECONDS = 60


def recommendation(raw, policy, now):
    clean = clean_records(raw)
    if clean.empty:
        return None, None
    latest = clean.timestamp.iloc[-1]
    age = (now - latest).total_seconds()
    if not 0 <= age <= 20:
        return None, None
    # Do not renew a slow command if the most recent raw measurement is invalid.
    raw_ms = pd.to_numeric(raw.timestamp, errors='coerce').max()
    if pd.isna(raw_ms) or pd.Timestamp(raw_ms, unit='ms', tz='UTC') != latest:
        return None, None
    step = observed_interval(clean)
    return step, recommend_interval(clean, step, policy)


def command(seconds, now_ms):
    if type(seconds) is not int or seconds not in (2, 4, 8):
        raise ValueError('Only 2, 4, 8 seconds permitted')
    return {'interval_ms': seconds * 1000, 'expires_ms': int(now_ms) + TTL_SECONDS * 1000}


def publish(payload):
    from firebase_admin import db
    # Do not reuse a generic path setter that could accidentally target live data.
    if os.getenv('FIREBASE_CONTROL_PATH', CONTROL_PATH).strip('/') != CONTROL_PATH.strip('/'):
        raise ValueError('FIREBASE_CONTROL_PATH must be /03_sampling_control')
    history = '/' + os.getenv('FIREBASE_HISTORY_PATH', '/02_history').strip('/')
    if history != '/02_history':
        raise ValueError('Expected the existing /02_history sensor path')
    connect()
    db.reference(CONTROL_PATH).set(payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interval', type=int, choices=(2, 4, 8), help='Temporary manual test; one command')
    parser.add_argument('--apply', action='store_true', help='Explicitly enable writes to the control node')
    parser.add_argument('--loop', action='store_true', help='Refresh Q-Learning recommendations every 15 seconds')
    args = parser.parse_args()
    if args.loop and args.interval is not None:
        parser.error('Manual tests are single commands; omit --interval for Q-Learning loop')
    if args.apply and os.getenv('FIREBASE_ENABLE_SAMPLING_CONTROL', 'false').lower() != 'true':
        parser.error('Set FIREBASE_ENABLE_SAMPLING_CONTROL=true in .env before applying')
    if args.interval is not None:
        payload = command(args.interval, time.time_ns() // 1_000_000)
        if args.apply:
            publish(payload)
        print('Published' if args.apply else 'DRY RUN', payload)
        return
    policy = json.loads((OUTPUTS / 'sampling_policy.json').read_text(encoding='utf-8'))
    try:
        while True:
            try:
                step, recommended = recommendation(fetch_recent(30), policy, pd.Timestamp.now(tz='UTC'))
                print(f'Observed: {step} | Recommended: {recommended}', flush=True)
                if recommended is not None:
                    payload = command(recommended, time.time_ns() // 1_000_000)
                    if args.apply:
                        publish(payload)
                    print('Published' if args.apply else 'DRY RUN', payload, flush=True)
                else:
                    print('No stable fresh cadence; no renewal. Existing command expires.', flush=True)
            except Exception as exc:
                # Never print credentials, URLs or request headers from SDK exceptions.
                print(f'Controller cycle failed ({type(exc).__name__}); no renewal.', flush=True)
                if not args.loop:
                    raise SystemExit(1)
            if not args.loop:
                break
            time.sleep(15)
    except KeyboardInterrupt:
        print('Controller stopped. Last command expires automatically.')


if __name__ == '__main__':
    main()
