"""Local prospective forecast ledger and measured live error."""
import sqlite3
from contextlib import contextmanager
import pandas as pd
from src.settings import OUTPUTS

DB = OUTPUTS / "live_forecasts.sqlite3"
@contextmanager
def connection():
    OUTPUTS.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB, timeout=30)

    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS forecasts (
                    origin_ms INTEGER,
                    target_ms INTEGER,
                    temperature REAL,
                    humidity REAL,
                    actual_temperature REAL,
                    actual_humidity REAL,
                    PRIMARY KEY (origin_ms, target_ms)
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS pending_targets
                ON forecasts(target_ms)
            """)

            yield conn

    finally:
        conn.close()

def record_forecast(origin_ms, predictions):
    with connection() as conn:
        conn.executemany("""INSERT OR IGNORE INTO forecasts
          (origin_ms,target_ms,temperature,humidity) VALUES(?,?,?,?)""",
          [(origin_ms, p["timestamp_ms"], p["temperature"], p["humidity"]) for p in predictions])

def match_actuals(grid):
    # Only actual closed buckets; no filled values count as ground truth.
    actual = grid.loc[grid.observed]
    if actual.empty:
        return
    updates = [(float(row.temperature), float(row.humidity), int(t.timestamp()*1000))
               for t, row in actual.iterrows()]
    with connection() as conn:
        conn.executemany("""UPDATE forecasts SET actual_temperature=?, actual_humidity=?
          WHERE target_ms=? AND actual_temperature IS NULL""", updates)

def live_metrics():
    with connection() as conn:
        result = pd.read_sql_query("""SELECT COUNT(*) AS matched,
        AVG(ABS(temperature-actual_temperature)) AS temperature_mae,
        AVG(ABS(humidity-actual_humidity)) AS humidity_mae
        FROM forecasts WHERE actual_temperature IS NOT NULL""", conn)
    return result.astype(object).where(result.notna(), None).to_dict("records")[0]
