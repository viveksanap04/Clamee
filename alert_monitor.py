"""Store deduplicated local alerts; optional integrated anomaly detector."""
import argparse
import time
import sqlite3
from src.alert_center import cycle


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--loop', action='store_true')
    p.add_argument('--detect', action='store_true', help='Run anomaly detector before alert processing')
    p.add_argument('--poll', type=int, default=10)
    args = p.parse_args()
    if not 5 <= args.poll <= 15:
        p.error('Use 5–15 seconds so alert state stays fresh')
    if args.detect:
        from sensor_anomaly import monitor
    try:
        while True:
            if args.detect:
                try:
                    monitor()
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    print('Detector unavailable:', type(exc).__name__, flush=True)
                    # Existing snapshot expires; do not write over it.
            try:
                result = cycle()
                print('Alerts:', result, flush=True)
            except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
                print('Alert cycle failed:', type(exc).__name__, flush=True)
                if not args.loop:
                    return 1
            if not args.loop:
                return 0
            time.sleep(args.poll)
    except KeyboardInterrupt:
        print('Alert worker stopped.')
        return 0

if __name__ == '__main__':
    raise SystemExit(main())
