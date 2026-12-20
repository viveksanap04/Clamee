"""Poll Firebase once for both live consumers. No database writes."""
import argparse
import time
from src.live_cache import merge_recent, write_cache, LIMIT


def cycle(fetch, previous=None, full=False):
    since = None if full or previous is None or previous.empty else int(previous.timestamp.max())
    fresh = fetch(limit=LIMIT, since_ms=since)
    # An authoritative full refresh replaces the cached window, including empty results.
    return merge_recent(None if since is None else previous, fresh)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--poll', type=float, default=5)
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    if not 1 <= args.poll <= 10:
        parser.error('Use poll interval 1–10 seconds')
    from data_bridge import fetch_recent
    previous = None
    last_full = float('-inf')
    try:
        while True:
            try:
                full = time.monotonic() - last_full >= 300
                previous = cycle(fetch_recent, previous, full)
                write_cache(previous)
                if full:
                    last_full = time.monotonic()
                print(f'Ingestion ready | cached records: {len(previous)}', flush=True)
            except Exception as exc:
                # Leave previous snapshot untouched; readers refuse it when expired.
                print(f'Ingestion failed ({type(exc).__name__})', flush=True)
                if args.once:
                    return 1
            if args.once:
                return 0
            time.sleep(args.poll)
    except KeyboardInterrupt:
        return 0

if __name__ == '__main__':
    raise SystemExit(main())
