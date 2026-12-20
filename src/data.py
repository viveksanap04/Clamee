"""Shared historical and real-time preprocessing."""
import numpy as np
import pandas as pd
from .settings import DATASET, FILES, TARGETS, STEP_SECONDS, FILL_LIMIT

COLUMNS = ["record_id", "timestamp", "temperature", "humidity", "status"]

def load_data():
    return {name: pd.read_csv(DATASET / name) for name in FILES}

def clean_records(raw):
    """Preserve the input. Remove only confirmed invalid records and identical exports."""
    data = raw[COLUMNS].copy()
    data["timestamp"] = pd.to_datetime(pd.to_numeric(data["timestamp"], errors="coerce"),
                                      unit="ms", utc=True, errors="coerce")
    for col in TARGETS:
        data[col] = pd.to_numeric(data[col], errors="coerce")
    # Accept the bool values actually present in exported CSVs and Firebase.
    valid_status = data["status"].astype(str).str.lower().eq("true")
    valid = (valid_status & data["timestamp"].notna() & data["record_id"].notna()
             & np.isfinite(data[TARGETS]).all(axis=1)
             & data["humidity"].between(0, 100)
             & data["temperature"].between(-40, 80))
    data = data.loc[valid].drop_duplicates()
    # A record ID must refer to exactly one measurement. Do not choose blindly.
    if data["record_id"].duplicated().any():
        raise ValueError("Conflicting record IDs: inspect the original exports.")
    return data.sort_values(["timestamp", "record_id"]).reset_index(drop=True)

def regularize(clean, now=None):
    """Mean within each UTC 2-second bucket. Keep original observation mask.
    If now is supplied, exclude the still-open current bucket.
    Missing input buckets may be filled only from the previous point.
    """
    readings = clean.set_index("timestamp")[TARGETS].sort_index()
    if now is not None:
        cutoff = pd.Timestamp(now).floor(f"{STEP_SECONDS}s")
        readings = readings.loc[readings.index < cutoff]
    if readings.empty:
        return pd.DataFrame(columns=TARGETS + ["observed"], index=pd.DatetimeIndex([], tz="UTC", name="timestamp"))
    grid = readings.resample(f"{STEP_SECONDS}s", origin="epoch").mean()
    grid["observed"] = grid[TARGETS].notna().all(axis=1)
    grid[TARGETS] = grid[TARGETS].ffill(limit=FILL_LIMIT)
    return grid

def split_grid(grid):
    """Chronological 70/15/15 split by elapsed grid time; no cross-boundary windows."""
    a, b = int(len(grid)*.70), int(len(grid)*.85)
    return {"train": grid.iloc[:a], "validation": grid.iloc[a:b], "test": grid.iloc[b:]}

def raw_summary(datasets):
    rows = []
    for name, df in datasets.items():
        t = pd.to_datetime(df.timestamp, unit="ms", utc=True)
        rows.append({"file": name, "rows": len(df), "start_utc": str(t.min()),
                     "end_utc": str(t.max()), "failed_status": int((~df.status).sum()),
                     "missing_temperature": int(df.temperature.isna().sum()),
                     "missing_humidity": int(df.humidity.isna().sum()),
                     "duplicate_ids": int(df.record_id.duplicated().sum()),
                     "duplicate_timestamps": int(df.timestamp.duplicated().sum())})
    return pd.DataFrame(rows)
