"""Local alert history from Clamee's anomaly snapshot; no Firebase writes."""
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import time

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT/'outputs/alerts/alerts.sqlite3'
SNAPSHOT = ROOT/'outputs/anomaly/latest_anomalies.json'
FRESH_MS = 25_000
KINDS = {
    'UNUSUAL_CHANGE': 'warning', 'READING_GAP': 'warning',
    'DUPLICATE_TIMESTAMP': 'warning', 'FUTURE_TIMESTAMP': 'warning',
    'INVALID_TIMESTAMP': 'warning', 'SENSOR_STATUS_FAILED': 'critical',
    'INVALID_MEASUREMENT': 'critical',
}


def finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def assess(path, now_ms):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(data, dict) or not finite(data.get('updated_ms')):
            raise ValueError('Invalid snapshot')
    except (OSError, ValueError, TypeError):
        return 'MONITOR_UNAVAILABLE', [], None, 0
    age = now_ms - data['updated_ms']
    if not 0 <= age <= FRESH_MS:
        return 'MONITOR_STALE', [], data['updated_ms'], 0
    raw_flags = data.get('flags', [])
    if not isinstance(raw_flags, list):
        return 'MONITOR_UNAVAILABLE', [], data['updated_ms'], 0
    flags = [f for f in raw_flags if isinstance(f, dict) and f.get('kind') in KINDS]
    status = data.get('status')
    latest = data.get('latest_ms')
    if status == 'No fresh valid sensor reading' or (status in ('Review flags','No flags in recent window')
            and (not finite(latest) or not 0 <= now_ms-latest <= 20000)):
        state = 'SENSOR_UNAVAILABLE'
    elif status in ('Review flags','No flags in recent window'):
        state = 'MONITORING'
    else:
        state = 'MONITOR_UNAVAILABLE'
    return state, flags, data['updated_ms'], len(flags)


def init(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS alerts(
      event_id TEXT PRIMARY KEY, detected_ms INTEGER NOT NULL,
      sensor_ms INTEGER, severity TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS alerts_time ON alerts(detected_ms);
    CREATE TABLE IF NOT EXISTS monitor(
      id INTEGER PRIMARY KEY CHECK(id=1), state TEXT NOT NULL,
      updated_ms INTEGER NOT NULL, anomaly_ms INTEGER, active_flags INTEGER NOT NULL);
    """)


def add(conn, event_id, now, sensor_ms, severity, kind, detail):
    cur = conn.execute('INSERT OR IGNORE INTO alerts VALUES (?,?,?,?,?,?)',
                       (event_id, now, sensor_ms, severity, kind, json.dumps(detail, allow_nan=False)))
    return cur.rowcount


def cycle(path=DB, snapshot=SNAPSHOT, now_ms=None):
    now = int(time.time()*1000) if now_ms is None else now_ms
    state, flags, stamp, active = assess(snapshot, now)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5)) as conn:
        init(conn)
        with conn:
            before = conn.execute('SELECT state,updated_ms FROM monitor WHERE id=1').fetchone()
            new = 0
            if before is None or before[0] != state:
                old = before[0] if before else None
                if state != 'MONITORING' or old is not None:
                    kind = 'MONITOR_RECOVERED' if state == 'MONITORING' else state
                    new += add(conn, f'transition:{now}:{state}', now, None,
                               'info' if state == 'MONITORING' else 'critical',
                               kind, {'previous_state':old,'state':state})
            for f in flags:
                # Stable identity per timestamp, kind and target, across repeated windows.
                ts = f.get('timestamp_ms')
                if not finite(ts):
                    ts = None
                target = f.get('target') if f.get('target') in ('temperature','humidity') else None
                kind = f['kind']
                key = hashlib.sha256(json.dumps([ts, kind, target]).encode()).hexdigest()
                detail = {k:f[k] for k in ('change','threshold','interval_seconds','gap_seconds')
                          if finite(f.get(k))}
                if target:
                    detail['target'] = target
                new += add(conn, key, now, ts, KINDS[kind], kind, detail)
            conn.execute('INSERT OR REPLACE INTO monitor VALUES(1,?,?,?,?)',
                         (state, now, stamp, active))
    return {'state':state, 'new_alerts':new, 'active_flags':active,
            'updated_ms':now}


def read_dashboard(path=DB, now_ms=None):
    now = int(time.time()*1000) if now_ms is None else now_ms
    cutoff = now - 86_400_000
    empty = dict(state='ALERT_WORKER_UNAVAILABLE', updated_ms=None, anomaly_ms=None,
                 active_flags=None, counts_24h={}, recent=[], now_ms=now)
    path = Path(path)
    if not path.is_file():
        return empty
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=2)) as conn:
            monitor = conn.execute('SELECT state,updated_ms,anomaly_ms,active_flags FROM monitor WHERE id=1').fetchone()
            if monitor is None:
                return empty
            counts = dict(conn.execute('SELECT severity,COUNT(*) FROM alerts WHERE detected_ms>=? AND detected_ms<=? GROUP BY severity',(cutoff,now)))
            recent = [dict(detected_ms=r[0], sensor_ms=r[1], severity=r[2], kind=r[3], detail=json.loads(r[4]))
                      for r in conn.execute('SELECT detected_ms,sensor_ms,severity,kind,detail FROM alerts ORDER BY detected_ms DESC,event_id LIMIT 100')]
        state, updated, anomaly, active = monitor
        if not 0 <= now-updated <= 25_000:
            state, active = 'ALERT_WORKER_STALE', None
        elif state == 'MONITORING' and (not finite(anomaly) or not 0 <= now-anomaly <= FRESH_MS):
            state, active = 'MONITOR_STALE', None
        return dict(state=state, updated_ms=updated, anomaly_ms=anomaly,
                    active_flags=active if state=='MONITORING' else None,
                    counts_24h=counts, recent=recent, now_ms=now)
    except (OSError, sqlite3.Error, ValueError):
        return empty
