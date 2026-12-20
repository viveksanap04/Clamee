"""Fetch recent Firebase readings, forecast, save locally, optionally publish."""
import argparse
import json
import time
import numpy as np
import pandas as pd
from data_bridge import fetch_recent, write_forecast
from data_analytics import record_forecast, match_actuals, live_metrics
from src.data import clean_records, regularize
from src.model import load_models
from src.sequences import inverse_scale
from src.settings import OUTPUTS, TARGETS, STEP_SECONDS, PAST_WINDOW, FORECAST_WINDOW

def make_forecast(grid, artifacts, now):
    """Build one short-horizon prediction for each trained target from a complete recent window."""
    if len(grid) < PAST_WINDOW:
        raise ValueError("Not enough recent readings.")
    history = grid.iloc[-PAST_WINDOW:]
    expected_origin = now.floor(f"{STEP_SECONDS}s") - pd.Timedelta(seconds=STEP_SECONDS)
    if (expected_origin - history.index[-1]).total_seconds() > STEP_SECONDS*2:
        raise ValueError("Latest data are stale; no forecast issued.")
    if not history.observed.iloc[-1] or not np.isfinite(history[TARGETS]).all().all():
        raise ValueError("Recent readings contain a gap; waiting for a complete input window.")
    origin = history.index[-1]
    output_times = pd.date_range(origin+pd.Timedelta(seconds=STEP_SECONDS),
                                 periods=FORECAST_WINDOW, freq=f"{STEP_SECONDS}s")
    predicted = {}
    for target, (model, scaler) in artifacts.items():
        x = scaler.transform(history[[target]].to_numpy()).astype("float32").reshape(1, PAST_WINDOW, 1)
        predicted[target] = inverse_scale(scaler, model.predict(x, verbose=0))[0]
    if not all(np.isfinite(values).all() for values in predicted.values()):
        raise ValueError("Nonfinite model output.")
    predictions = [{"timestamp_ms": int(t.timestamp()*1000),
                    "temperature": float(predicted["temperature"][i]),
                    "humidity": float(predicted["humidity"][i])}
                   for i, t in enumerate(output_times)]
    return int(origin.timestamp()*1000), predictions

def save_snapshot(payload):
    """Write the latest forecasting snapshot atomically for dashboard consumers."""
    OUTPUTS.mkdir(exist_ok=True)
    path = OUTPUTS / "latest_forecast.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(payload, indent=2, allow_nan=False))
    temp.replace(path)

def run_once(artifacts, last_origin, cache=None):
    """Fetch, regularize and evaluate one bounded live forecasting cycle."""
    # Initial bounded snapshot, then only new/repeated latest timestamps.
    # Keep recent records locally rather than downloading history every poll.
    since = None if cache is None or cache.empty else pd.to_numeric(cache.timestamp, errors="coerce").max()
    if pd.isna(since):
        since = None
    recent = fetch_recent(since_ms=since)
    raw = recent if cache is None else pd.concat([cache, recent], ignore_index=True)
    raw = raw.drop_duplicates("record_id", keep="last").sort_values("timestamp").tail(180)
    clean = clean_records(raw)
    now = pd.Timestamp.now(tz="UTC")
    grid = regularize(clean, now=now)
    match_actuals(grid)
    history = [{"timestamp_ms": int(t.timestamp()*1000), "temperature": float(r.temperature),
                "humidity": float(r.humidity)} for t, r in grid.loc[grid.observed].tail(300).iterrows()]
    try:
        origin, predictions = make_forecast(grid, artifacts, now)
        # Do not score buckets already started when inference finishes.
        issued_ms = int(pd.Timestamp.now(tz="UTC").timestamp()*1000)
        predictions = [p for p in predictions if p["timestamp_ms"] > issued_ms]
        if not predictions:
            raise ValueError("No future forecast buckets remain.")
        if origin != last_origin:
            record_forecast(origin, predictions)
            write_forecast(origin, predictions)
        status = "Forecast ready"
        last_origin = origin
    except ValueError as exc:
        origin, predictions, status = None, [], str(exc)
    save_snapshot({"status": status, "origin_ms": origin, "actual": history,
                   "forecast": predictions, "metrics": live_metrics(),
                   "updated_ms": int(now.timestamp()*1000)})
    return last_origin, raw

def main():
    """Run live forecasting once or poll periodically until interrupted."""
    p = argparse.ArgumentParser()
    p.add_argument("--once", action="store_true")
    p.add_argument("--poll", type=float, default=5)
    args = p.parse_args()
    if args.poll <= 0:
        p.error("--poll must be positive")
    artifacts = load_models()
    last_origin, cache = None, None
    while True:
        try:
            last_origin, cache = run_once(artifacts, last_origin, cache)
            print("Snapshot updated", pd.Timestamp.now(tz="UTC"), flush=True)
        except Exception as exc:
            print("Live forecasting:", exc, flush=True)
            save_snapshot({"status": str(exc), "actual": [], "forecast": [],
                           "metrics": {}, "updated_ms": int(time.time()*1000)})
            if args.once:
                raise
        if args.once:
            break
        time.sleep(args.poll)

if __name__ == "__main__":
    main()
