"""Sensor-only, threshold-based anomaly detection. Flags never delete observations."""
import math
import numpy as np
import pandas as pd

TARGETS = ('temperature', 'humidity')
INTERVALS = (2, 4, 8)
QUANTILE = 0.999
MIN_PAIRS = 100


def change_samples(grid, step):
    """Simulate cadence on contiguous observed 2s buckets (no imputation)."""
    lag = step // 2
    observed = grid['observed'].astype(int)
    valid = observed.rolling(lag + 1).sum().eq(lag + 1)
    return grid[list(TARGETS)].diff(lag).abs().loc[valid].dropna()


def calibrate(splits):
    """Learn only from chronological training; evaluate existing holdouts separately."""
    rules, evaluation = {}, {}
    for step in INTERVALS:
        train = change_samples(splits['train'], step)
        if len(train) < MIN_PAIRS:
            raise ValueError(f'Not enough training pairs for {step}s')
        # 0.1 is a minimum threshold for 0.1-unit DHT22 reporting granularity.
        limits = {t: round(max(0.1, float(train[t].quantile(QUANTILE))), 6) for t in TARGETS}
        rules[str(step)] = dict(training_pairs=len(train), thresholds=limits)
        evaluation[str(step)] = {}
        for split in ('validation', 'test'):
            data = change_samples(splits[split], step)
            flags = data.gt(pd.Series(limits) + 1e-8)
            evaluation[str(step)][split] = dict(
                pairs=len(data),
                flagged_pairs=int(flags.any(axis=1).sum()),
                flagged_pct=round(float(flags.any(axis=1).mean()*100), 4) if len(data) else None,
                target_flags={t:int(flags[t].sum()) for t in TARGETS})
    return dict(version=1, quantile=QUANTILE, calibration='training only; 2s observed grid, 4/8s simulated',
                rules=rules, evaluation=evaluation)


def finite(value):
    return isinstance(value, (int,float)) and not isinstance(value,bool) and math.isfinite(value)


def inspect_cache(payload, policy, now_ms):
    """Check last 60s of cached readings, keeping earlier points for comparison."""
    stamp = payload.get('fetched_ms')
    if payload.get('version') != 1 or not finite(stamp) or not 0 <= now_ms-stamp <= 15000:
        return dict(status='Cache stale or invalid', flags=[], checked=0, latest_ms=None)
    rows = payload.get('records', [])
    if not isinstance(rows, list):
        raise ValueError('Invalid cached record list')
    # Cache format may already have discarded malformed IDs/timestamps.
    rows = [r for r in rows if isinstance(r, dict)]
    events = []
    def flag(r, kind, **details):
        events.append(dict(timestamp_ms=r.get('timestamp') if finite(r.get('timestamp')) else None,
                           kind=kind, **details))
    pairs = []
    for r in rows:
        ts = r.get('timestamp')
        if not finite(ts):
            flag(r, 'INVALID_TIMESTAMP'); continue
        if ts > now_ms:
            flag(r, 'FUTURE_TIMESTAMP'); continue
        if ts < now_ms - 70000:
            continue
        pairs.append(r)
    # Sort by time; skip duplicate timestamp comparisons rather than imposing an order.
    pairs.sort(key=lambda r:r['timestamp'])
    prev = None; checked = 0; valid_latest = None
    used = set()
    for r in pairs:
        ts = r['timestamp']
        recent = ts >= now_ms - 60000
        ok = (r.get('status') is True and finite(r.get('temperature')) and finite(r.get('humidity'))
              and -40 <= r['temperature'] <= 80 and 0 <= r['humidity'] <= 100)
        if recent:
            checked += 1
            if not ok:
                flag(r, 'SENSOR_STATUS_FAILED' if r.get('status') is not True else 'INVALID_MEASUREMENT')
            if ts in used:
                flag(r, 'DUPLICATE_TIMESTAMP')
        used.add(ts)
        if ok:
            valid_latest = ts
        if recent and prev is not None:
            gap = (ts-prev['timestamp'])/1000
            if gap > 12:
                flag(r, 'READING_GAP', gap_seconds=gap)
            step = next((s for s in INTERVALS if abs(gap-s) <= .5), None)
            prev_ok = (prev.get('status') is True and finite(prev.get('temperature')) and finite(prev.get('humidity'))
                       and -40 <= prev['temperature'] <= 80 and 0 <= prev['humidity'] <= 100)
            if ok and prev_ok and step is not None:
                for t in TARGETS:
                    limit = policy['rules'][str(step)]['thresholds'][t]
                    change = abs(r[t]-prev[t])
                    if change > limit + 1e-8:
                        flag(r, 'UNUSUAL_CHANGE', target=t, interval_seconds=step,
                             change=round(change,6), threshold=limit)
        prev = r
    if valid_latest is None or now_ms-valid_latest > 20000:
        return dict(status='No fresh valid sensor reading', flags=events, checked=checked, latest_ms=valid_latest)
    return dict(status='Review flags' if events else 'No flags in recent window',
                flags=events, checked=checked, latest_ms=valid_latest)
