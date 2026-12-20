"""Local raw sensor archive. No Firebase operations in this module."""
import csv
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path


@contextmanager
def open_archive(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as conn:
        conn.execute('PRAGMA synchronous=FULL')
        with conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS records (
                record_id TEXT PRIMARY KEY, payload TEXT NOT NULL,
                archived_utc TEXT NOT NULL)''')
            conn.execute('''CREATE TABLE IF NOT EXISTS metadata (
                name TEXT PRIMARY KEY, value TEXT NOT NULL)''')
        yield conn


def get_meta(conn, name):
    row = conn.execute('SELECT value FROM metadata WHERE name=?', (name,)).fetchone()
    return row[0] if row else None


def bind_source(conn, source):
    with conn:
        conn.execute('INSERT OR IGNORE INTO metadata VALUES (?,?)', ('source', source))
        if get_meta(conn, 'source') != source:
            raise ValueError('Archive belongs to another Firebase source')


def save_batch(conn, items):
    """Save raw payload and cursor in one durable transaction; verify exact payloads."""
    if not items:
        return
    stamp = datetime.now(timezone.utc).isoformat()
    rows = [(key, json.dumps(value, sort_keys=True, allow_nan=False), stamp)
            for key, value in items]
    with conn:
        conn.executemany('''INSERT INTO records VALUES (?,?,?)
            ON CONFLICT(record_id) DO UPDATE SET payload=excluded.payload,
            archived_utc=excluded.archived_utc WHERE records.payload != excluded.payload''', rows)
        for key, payload, _ in rows:
            saved = conn.execute('SELECT payload FROM records WHERE record_id=?', (key,)).fetchone()
            if saved != (payload,):
                raise RuntimeError('Archive verification failed')
        conn.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)', ('cursor', rows[-1][0]))


def count_records(conn):
    return conn.execute('SELECT COUNT(*) FROM records').fetchone()[0]


def export_csv(conn, destination):
    """Preserve the original five sensor columns and include complete raw JSON."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_suffix(destination.suffix + '.tmp')
    with temp.open('w', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerow(['record_id', 'humidity', 'status', 'temperature', 'timestamp', 'raw_json'])
        for key, payload in conn.execute('SELECT record_id,payload FROM records ORDER BY record_id'):
            value = json.loads(payload)
            fields = value if isinstance(value, dict) else {}
            writer.writerow([key, fields.get('humidity'), fields.get('status'),
                             fields.get('temperature'), fields.get('timestamp'), payload])
    temp.replace(destination)
