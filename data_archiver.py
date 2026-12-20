"""Read-only Firebase history backup. No Firebase write or delete operations."""
import argparse
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

from src.storage import open_archive, bind_source, get_meta, save_batch, count_records, export_csv

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / 'dataset' / 'archive' / 'sensor_history.sqlite3'
HISTORY = '/02_history'


def fetch_page(ref, cursor, batch_size):
    query = ref.order_by_key()
    if cursor is not None:
        query = query.start_at(cursor)
    # start_at is inclusive, so allow one extra child for the saved cursor.
    payload = query.limit_to_first(batch_size + (cursor is not None)).get()
    if payload is None:
        return []
    if not isinstance(payload, dict):
        raise ValueError('Expected history to be a mapping of Firebase push IDs')
    # Our sensor uses nonnumeric push IDs. Refuse incompatible key schemas.
    if any(not isinstance(k, str) or not k.startswith('-') or len(k) != 20
           for k in payload if k != '_placeholder'):
        raise ValueError('Unexpected history key format; inspect before archiving')
    return [(k, payload[k]) for k in sorted(payload) if k != cursor and k != '_placeholder'][:batch_size]


def archive_cycle(ref, conn, batch_size=1000, max_batches=20, rescan=False):
    cursor = None if rescan else get_meta(conn, 'cursor')
    # Reset checkpoint only if explicitly rescanning; no archived rows are removed.
    if rescan:
        with conn:
            conn.execute("DELETE FROM metadata WHERE name='cursor'")
    total = 0
    for _ in range(max_batches):
        items = fetch_page(ref, cursor, batch_size)
        if not items:
            break
        save_batch(conn, items)
        cursor = items[-1][0]
        total += len(items)
        if len(items) < batch_size:
            break
    return total


def firebase_source():
    # Reuse the existing working .env and service-account connection.
    from data_bridge import connect
    from firebase_admin import db, get_app
    if '/' + os.getenv('FIREBASE_HISTORY_PATH', HISTORY).strip('/') != HISTORY:
        raise ValueError('Expected FIREBASE_HISTORY_PATH=/02_history')
    connect()
    url = get_app().options.get('databaseURL')
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.path not in ('', '/') or parsed.query or parsed.fragment:
        raise ValueError('Expected a Realtime Database root HTTPS URL')
    return db.reference(HISTORY), parsed.hostname.lower() + HISTORY


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--loop', action='store_true')
    parser.add_argument('--poll', type=int, default=60, help='Seconds between archive cycles')
    parser.add_argument('--batch-size', type=int, default=1000)
    parser.add_argument('--max-batches', type=int, default=20, help='Maximum pages per cycle')
    parser.add_argument('--rescan', action='store_true', help='Restart key scan to catch late inserts')
    parser.add_argument('--status', action='store_true', help='Inspect local archive only')
    parser.add_argument('--export', action='store_true', help='Export local archive only')
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 1000 or args.max_batches < 1 or args.poll < 1:
        parser.error('Use batch size 1–1000 and positive poll/max-batches')
    if args.status or args.export:
        if not ARCHIVE.is_file():
            parser.error('No archive yet. Run a backup cycle first.')
        with open_archive(ARCHIVE) as conn:
            if args.export:
                destination = ARCHIVE.parent / 'sensor_history.csv'
                export_csv(conn, destination)
                print('CSV exported:', destination)
            print('Local archived records:', count_records(conn))
            print('SQLite quick_check:', conn.execute('PRAGMA quick_check').fetchone()[0])
        return
    try:
        ref, source = firebase_source()
        with open_archive(ARCHIVE) as conn:
            bind_source(conn, source)
            rescan = args.rescan
            while True:
                try:
                    scanned = archive_cycle(ref, conn, args.batch_size, args.max_batches, rescan)
                    rescan = False
                    print(f'Backed up/rechecked {scanned:,} records | Local unique records: {count_records(conn):,} | Firebase deletions: 0', flush=True)
                except Exception as exc:
                    # Avoid logging URLs, credentials or raw SDK request details.
                    print(f'Backup cycle failed ({type(exc).__name__}); committed records retained.', flush=True)
                    if not args.loop:
                        raise SystemExit(1)
                    rescan = False
                if not args.loop:
                    break
                time.sleep(args.poll)
    except KeyboardInterrupt:
        print('Archive stopped; committed batches and checkpoint retained.')


if __name__ == '__main__':
    main()
