"""Shared bounded sensor cache; readers never contact Firebase."""
import json
import os
from pathlib import Path
import time
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / 'outputs' / 'ingestion' / 'recent.json'
COLUMNS = ['record_id', 'humidity', 'status', 'temperature', 'timestamp']
LIMIT = 180


def merge_recent(previous, recent):
    frames = []
    for frame in (previous, recent):
        if frame is None or frame.empty:
            continue
        if not set(COLUMNS).issubset(frame.columns):
            raise ValueError('Unexpected sensor data schema')
        frames.append(frame[COLUMNS].copy())
    if not frames:
        return pd.DataFrame(columns=COLUMNS)
    data = pd.concat(frames, ignore_index=True)
    data['timestamp'] = pd.to_numeric(data['timestamp'], errors='coerce')
    data = data.dropna(subset=['timestamp', 'record_id'])
    return (data.drop_duplicates('record_id', keep='last')
            .sort_values(['timestamp', 'record_id']).tail(LIMIT).reset_index(drop=True))


def write_cache(frame, path=CACHE, now=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {'version': 1, 'fetched_ms': int((time.time() if now is None else now)*1000),
               'records': json.loads(frame.to_json(orient='records'))}
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(payload, allow_nan=False), encoding='utf-8')
    os.replace(temp, path)


def read_recent(limit=180, since_ms=None, *, path=CACHE, now=None, max_age=15):
    """Return the latest bounded window even on incremental calls (local I/O only).

    Consumers already deduplicate cached rows. Returning the window also repairs
    their cache after ingestion restarts. Consumers validate observation age separately.
    """
    if not 1 <= limit <= LIMIT:
        raise ValueError('Invalid cache limit')
    payload = json.loads(Path(path).read_text(encoding='utf-8'))
    age = (time.time() if now is None else now) - payload['fetched_ms']/1000
    if payload['version'] != 1 or not 0 <= age <= max_age:
        raise RuntimeError('Ingestion cache expired')
    return merge_recent(None, pd.DataFrame(payload['records'], columns=COLUMNS)).tail(limit).reset_index(drop=True)
