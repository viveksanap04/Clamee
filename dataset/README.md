# Dataset specification

Clamee uses only local ESP32/DHT22 measurements. Obtain authorized historical CSV exports and place them here:

| Filename | Contents |
|---|---|
| `1_day_dataset.csv` | One-day historical export |
| `7_days_dataset.csv` | Seven-day historical export |
| `20-25_days_dataset.csv` | Larger historical export |

Required columns (CSV header):

```text
record_id,humidity,status,temperature,timestamp
```

- `record_id`: Firebase reading identifier.
- `humidity`: relative humidity in percent.
- `status`: boolean indicating successful sensor measurement.
- `temperature`: degrees Celsius.
- `timestamp`: Unix epoch milliseconds (UTC).

Keep raw files unchanged. The original seven-day export is contained in the larger export, so concatenating files without deduplication would double-count observations. The preprocessing pipeline validates readings, removes overlapping IDs, preserves chronological order and uses past-only handling of short gaps. See [modeling](../docs/MODELING.md).

The live SQLite archive is generated under `dataset/archive/`. It preserves raw payloads and is separate from the cleaned training data. Do not publish private exports or archives; store an independent backup. Public reproducibility requires the reader to supply authorized equivalent inputs.
