"""Firebase Realtime Database bridge: bounded reads, optional separate writes."""
import os
import pandas as pd
from dotenv import load_dotenv
from src.settings import ROOT
from src.data import COLUMNS

load_dotenv(ROOT / ".env")

def connect():
    import firebase_admin
    from firebase_admin import credentials
    url = os.environ["FIREBASE_DATABASE_URL"]
    credential_path = ROOT / os.environ["FIREBASE_CREDENTIALS"]
    if not credential_path.is_file():
        raise FileNotFoundError("Put your private service-account JSON at the configured local path.")
    try:
        firebase_admin.get_app()
    except ValueError:
        firebase_admin.initialize_app(credentials.Certificate(str(credential_path)), {"databaseURL": url})

def records_from_payload(payload):
    rows = []
    for record_id, values in (payload or {}).items():
        if isinstance(values, dict):
            row = {col: values.get(col) for col in COLUMNS if col != "record_id"}
            row["record_id"] = record_id
            rows.append(row)
    return pd.DataFrame(rows, columns=COLUMNS)

def fetch_recent(limit=180, since_ms=None):
    from firebase_admin import db
    connect()
    # Add a timestamp index to existing rules; never download the entire history.
    ref = db.reference(os.getenv("FIREBASE_HISTORY_PATH", "/02_history"))
    query = ref.order_by_child("timestamp")
    if since_ms is not None:
        query = query.start_at(int(since_ms))
    payload = query.limit_to_last(limit).get()
    return records_from_payload(payload)

def dedicated_path(env_name, default):
    path = "/" + os.getenv(env_name, default).strip("/")
    history = "/" + os.getenv("FIREBASE_HISTORY_PATH", "/02_history").strip("/")
    if path == "/" or history == "/" or path == history or path.startswith(history+"/") or history.startswith(path+"/"):
        raise ValueError("Output path must be separate from sensor history.")
    return path

def write_forecast(origin_ms, predictions):
    from firebase_admin import db
    if os.getenv("FIREBASE_WRITE_FORECASTS", "false").lower() != "true":
        return
    connect()
    ref = db.reference(dedicated_path("FIREBASE_FORECAST_PATH", "/03_forecasts"))
    ref.child(str(origin_ms)).set({"origin_ms": origin_ms, "predictions": predictions})

def publish_control(seconds, expires_ms):
    from firebase_admin import db
    connect()
    # Dedicated command node only; no history mutations.
    db.reference(dedicated_path("FIREBASE_CONTROL_PATH", "/03_sampling_control")).set({
        "interval_ms": int(seconds*1000), "expires_ms": int(expires_ms)
    })

if __name__ == "__main__":
    df = fetch_recent(10)
    print(df.to_string(index=False))
    print(f"Read {len(df)} records; no writes were made.")
