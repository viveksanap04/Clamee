"""Periodic local candidate retraining. No Firebase calls or automatic promotion."""
import argparse
from pathlib import Path
import time
from src.archive_retraining import run_training, NotReady

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / 'dataset' / 'archive' / 'sensor_history.sqlite3'
OUT = ROOT / 'outputs' / 'retraining' / 'runs'


def main():
    """Run one candidate-training cycle or keep checking for enough fresh archive data."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--loop', action='store_true', help='Keep checking for fresh data')
    parser.add_argument('--poll', type=int, default=3600, help='Seconds between checks (default 3600)')
    parser.add_argument('--lookback-days', type=int, default=30)
    args = parser.parse_args()
    if args.poll < 60 or not 1 <= args.lookback_days <= 30:
        parser.error('Poll must be at least 60 seconds; lookback must be 1–30 days.')
    try:
        while True:
            try:
                folder, report, policy = run_training(ARCHIVE, OUT, lookback_days=args.lookback_days)
                print('Candidate run saved:', folder, flush=True)
                print('Common origins:', {k:v['origins'] for k,v in report['splits'].items()}, flush=True)
                for rule in policy['rules']:
                    print(rule['target'], rule['step_seconds'], rule['selected_model'], flush=True)
                print('Deployment unchanged. Review test_metrics.csv before any manual integration.', flush=True)
            except NotReady as exc:
                print('SKIPPED:', exc, flush=True)
            if not args.loop:
                return
            time.sleep(args.poll)
    except KeyboardInterrupt:
        print('Retraining stopped.')


if __name__ == '__main__':
    main()
