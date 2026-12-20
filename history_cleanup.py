"""Guarded retention for /02_history only. Default: preview, never delete."""
import argparse
from collections import Counter
from contextlib import closing, contextmanager, ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from data_archiver import ARCHIVE, HISTORY, firebase_source
from src.storage import get_meta

MIN_TIMESTAMP = 946684800000  # 2000-01-01 UTC; exclude invalid/seconds timestamps
PUSH_ID = re.compile(r'-[A-Za-z0-9_-]{19}\Z')


@contextmanager
def read_archive(path):
    path = Path(path).resolve(strict=True)
    if not path.is_file():
        raise ValueError('Archive must be an existing SQLite file')
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=30)) as conn:
        conn.execute('PRAGMA query_only=ON')
        if conn.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise RuntimeError('SQLite integrity check failed')
        if not get_meta(conn, 'source'):
            raise ValueError('Archive has no Firebase source binding')
        yield conn


def snapshot(primary, destination):
    """Create a new SQLite-consistent backup; never overwrite a previous copy."""
    destination = Path(destination).resolve()
    if not destination.parent.is_dir():
        raise ValueError('Create the backup directory on your second storage device first')
    if destination == Path(primary).resolve():
        raise ValueError('Backup must be separate from primary')
    with read_archive(primary) as source:
        # Exclusive creation prevents accidental replacement of an older backup.
        with destination.open('xb'):
            pass
        try:
            with closing(sqlite3.connect(destination)) as target:
                target.execute('PRAGMA synchronous=FULL')
                source.backup(target)
                if target.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                    raise RuntimeError('Snapshot integrity check failed')
                if get_meta(target, 'source') != get_meta(source, 'source'):
                    raise RuntimeError('Snapshot source mismatch')
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
    return destination


def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def eligible(key, value, cutoff):
    if not isinstance(key, str) or not PUSH_ID.fullmatch(key) or not isinstance(value, dict):
        return False
    ts = value.get('timestamp')
    return type(ts) in (int, float) and MIN_TIMESTAMP <= ts <= cutoff and int(ts) == ts


def matches(conn, key, payload):
    row = conn.execute('SELECT payload FROM records WHERE record_id=?', (key,)).fetchone()
    return row is not None and row[0] == payload


def candidates(ref, cutoff, batch_size):
    rows = (ref.order_by_child('timestamp').start_at(MIN_TIMESTAMP)
            .end_at(cutoff).limit_to_first(batch_size).get())
    if rows is None:
        return []
    if not isinstance(rows, dict) or len(rows) > batch_size:
        raise ValueError('Unexpected bounded Firebase response')
    return list(rows.items())


class ConditionalDelete:
    """REST ETag deletion. The Admin SDK set_if_unchanged rejects None."""
    def __init__(self, session, source):
        host, sep, path = source.partition('/')
        if not sep or '/' + path != HISTORY or not re.fullmatch(
            r'[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:firebaseio\.com|firebasedatabase\.app)', host
        ):
            raise ValueError('Unexpected Firebase source URL')
        self.session = session
        self.base = 'https://' + host + HISTORY + '/'

    def __call__(self, key, expected, cutoff):
        if not PUSH_ID.fullmatch(key):
            raise ValueError('Unsafe record ID')
        url = self.base + key + '.json'
        response = self.session.get(url, headers={'X-Firebase-ETag': 'true'},
                                    timeout=30, allow_redirects=False)
        if response.status_code != 200:
            raise RuntimeError(f'Conditional read HTTP {response.status_code}')
        value = response.json()
        if not eligible(key, value, cutoff) or canonical(value) != expected:
            return False
        etag = response.headers.get('ETag')
        if not etag or etag == '*':
            raise RuntimeError('Missing/invalid Firebase ETag')
        response = self.session.delete(url, headers={'if-match': etag},
                                       timeout=30, allow_redirects=False)
        if response.status_code == 412:
            return False  # Changed since our verification; leave it alone.
        if response.status_code != 200 or response.json() is not None:
            raise RuntimeError(f'Unconfirmed delete HTTP {response.status_code}; recheck Firebase')
        return True


def cleanup_page(ref, primary, secondary, cutoff, batch_size=100, delete=None):
    counts = Counter(scanned=0, eligible=0, deleted=0, skipped=0, changed=0)
    for key, value in candidates(ref, cutoff, batch_size):
        counts['scanned'] += 1
        if not eligible(key, value, cutoff):
            counts['skipped'] += 1
            continue
        payload = canonical(value)
        if not matches(primary, key, payload) or not matches(secondary, key, payload):
            counts['skipped'] += 1
            continue
        counts['eligible'] += 1
        if delete is not None:
            if delete(key, payload, cutoff):
                counts['deleted'] += 1
            else:
                counts['changed'] += 1
    return counts


def check_sources(primary, secondary, source):
    if get_meta(primary, 'source') != source or get_meta(secondary, 'source') != source:
        raise ValueError('Firebase source does not match both backups')


def run(args):
    if args.snapshot_to:
        print('Verified SQLite snapshot:', snapshot(ARCHIVE, args.snapshot_to))
        return
    if not args.secondary:
        raise ValueError('Provide --secondary pointing to a verified second SQLite copy')
    if Path(ARCHIVE).samefile(args.secondary):
        raise ValueError('Primary and secondary must be different files')
    ref, source = firebase_source()
    if ref.path != HISTORY:
        raise ValueError('Unexpected Firebase history path')
    if os.getenv('FIREBASE_DATABASE_EMULATOR_HOST'):
        raise ValueError('Emulator environment is not supported by this utility')
    with ExitStack() as stack:
        primary = stack.enter_context(read_archive(ARCHIVE))
        secondary = stack.enter_context(read_archive(args.secondary))
        check_sources(primary, secondary, source)
        delete = None
        if args.apply:
            from firebase_admin import get_app
            from google.auth.transport.requests import AuthorizedSession
            app = get_app()
            if app.options.get('databaseAuthVariableOverride') is not None:
                raise ValueError('Auth override is not supported by the REST cleanup utility')
            creds = app.credential.get_credential()
            session = stack.enter_context(closing(AuthorizedSession(creds)))
            delete = ConditionalDelete(session, source)
        while True:
            cutoff = int(time.time() * 1000) - args.retention_hours * 3600000
            print('Cutoff UTC:', datetime.fromtimestamp(cutoff / 1000, timezone.utc).isoformat(), flush=True)
            for _ in range(args.max_batches):
                counts = cleanup_page(ref, primary, secondary, cutoff, args.batch_size, delete)
                print(('APPLY' if args.apply else 'PREVIEW') + ' | ' + ' | '.join(
                    f'{k}: {v:,}' for k, v in counts.items()), flush=True)
                if not args.apply or counts['deleted'] == 0 or counts['scanned'] < args.batch_size:
                    break
            if not args.loop:
                break
            time.sleep(args.poll)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--snapshot-to', type=Path, help='Create a new second SQLite copy (offline operation)')
    p.add_argument('--secondary', type=Path, help='Existing verified second SQLite copy')
    p.add_argument('--apply', action='store_true', help='Explicitly permit Firebase deletions')
    p.add_argument('--retention-hours', type=int, default=24)
    p.add_argument('--batch-size', type=int, default=100)
    p.add_argument('--max-batches', type=int, default=1)
    p.add_argument('--loop', action='store_true')
    p.add_argument('--poll', type=int, default=600)
    args = p.parse_args()
    if args.retention_hours < 24 or not 1 <= args.batch_size <= 100 or not 1 <= args.max_batches <= 20 or args.poll < 60:
        p.error('Minimum retention 24h, batch size 1–100, max batches 1–20, poll >=60s')
    if args.snapshot_to and (args.secondary or args.apply or args.loop):
        p.error('Snapshot is a separate offline operation')
    if args.loop and not args.apply:
        p.error('Preview is a single page; use --loop only with --apply')
    try:
        run(args)
    except KeyboardInterrupt:
        print('Stopped. Confirmed earlier deletes remain archived; rerun preview before continuing.')
    except Exception as exc:
        # Never print raw SDK/HTTP exceptions: they can contain sensitive request data.
        print(f'Cleanup stopped ({type(exc).__name__}). Inspect archive paths/source/index/network; rerun preview. No unguarded deletes are attempted.')
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
