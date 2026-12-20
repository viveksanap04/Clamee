# Operations guide

[Back to README](../README.md)

## Configuration

Use PowerShell from the root, with `ai_env` (or the validated release environment) activated. Use the actual Firebase RTDB endpoint, not the web-console URL. Example local `.env`:

```dotenv
FIREBASE_DATABASE_URL=https://YOUR_DATABASE_HOST
FIREBASE_CREDENTIALS=secrets/serviceAccountKey.json
FIREBASE_HISTORY_PATH=/02_history
FIREBASE_FORECAST_PATH=/03_forecasts
FIREBASE_CONTROL_PATH=/03_sampling_control
FIREBASE_WRITE_FORECASTS=false
FIREBASE_ENABLE_SAMPLING_CONTROL=false
```

Use authorized credentials and rules; preserve existing permissions and add a timestamp index at the history path if missing. Do not enable public read/write rules. Never embed the server service-account JSON in firmware. Rotate exposed credentials before publication or hardware trials; do not print secrets in logs.

For firmware, use the sketch `esp32_weather_station/Clamee_Adaptive/Clamee_Adaptive.ino` and its adjacent lease header. Create `secrets.h` from `secrets.example.h` only if missing, then populate authorized local values. The existing sketch uses DHT22 on GPIO 4, Arduino ESP32 core, DHT and legacy Firebase libraries. Verify your installed compatible versions and board/port. Initially set `ENABLE_ADAPTIVE_CONTROL = false`, compile/upload, monitor Serial at 115200 and verify live history timestamps. Keep a known-working rollback firmware and do not commit local secrets.

## Launch and health

```powershell
python data_bridge.py
python run_clamee.py --dry-run
python run_clamee.py
```

The launcher starts ingestion, adaptive forecasting, sampling recommendations, dashboard, archiver and candidate retraining. Stop manually launched instances first; the launcher lock does not protect against every independent worker.

| Option | Effect |
|---|---|
| `--compare-lstm` | Load compatible LSTMs for shadow comparison |
| `--no-archive` | Skip archiving worker |
| `--no-retrain` | Skip candidate retraining |
| `--port 8001` | Change localhost dashboard port |
| `--apply-sampling` | Explicit control writes; only after hardware verification and environment opt-in |

The live cache refreshes approximately every 5 seconds, performs a full refresh every 5 minutes and stores at most 180 readings in `outputs/ingestion/recent.json`. Readers reject a cache older than 15 seconds. The archiver separately reads historical pages. Actual bandwidth must be monitored. Startup logs are not health checks.

```powershell
python weather_station_gui/manage.py check --settings=enhanced_settings
python system_health.py --watch 75
```

PASS means the sampled check passed, WARN means incomplete evidence, FAIL means a failed check. This is a local read-only check of data progress, forecasting, archive and dashboard, not a comprehensive hardware/recovery test. It writes a local report under `outputs/health/`. An adaptive snapshot or origin over 20 seconds old must not be treated as current. The dashboard reads snapshots and local metrics; it does not directly control hardware or delete records. The legacy dashboard at `/` depends on its own forecasting output.

```powershell
Get-Content outputs/launcher_logs/forecasting.log -Tail 20
Get-Content outputs/launcher_logs/archiver.log -Tail 20
```

Stop workers using Ctrl+C. Logs append and require eventual rotation. The local development server must not be exposed publicly; no continuous online hosting is provided.

## Alerts and sensor monitoring

After calibration, ensure `weather_station_gui/enhanced_urls.py` registers alert routes once (if not already present):

```python
from webapp.alert_urls import urlpatterns as alert_patterns
urlpatterns += alert_patterns
```

Restart the launcher after modifying routes. With ingestion running:

```powershell
python alert_monitor.py --loop --detect
```

The alert worker runs separately from the launcher. Do not run another anomaly monitor concurrently when `--detect` is used. Alternatively use `python sensor_anomaly.py monitor --poll 10` and run the alert worker without `--detect`. The detector consumes the cached window and writes local JSON. Alerts are stored in `outputs/alerts/alerts.sqlite3`; the dashboard at `/alerts/` and API at `/api/alerts/` show recent events. Critical indicates operational unavailability/invalidity, warning indicates unusual changes/gaps/timestamps, information indicates recovery. They are not emergency notifications. The dashboard shows up to 100 recent archived alerts; event counts are not distinct readings or model accuracy. No external notifications or automatic control.

## Controlled sampling verification

Keep other controllers stopped. Begin with a fresh stable 2-second interval. Verify the controller in shadow mode first:

```powershell
python adaptive_forecasting.py --once
python sampling_controller.py
python release_checks.py cadence --interval 2
```

For the physical trial, use rotated authorized credentials, set firmware `ENABLE_ADAPTIVE_CONTROL = true` and reflash. Ensure no previous active lease. Set `FIREBASE_ENABLE_SAMPLING_CONTROL=true` in the local .env while leaving forecast writes off. One control publisher only.

```powershell
python sampling_controller.py --interval 4 --apply
Start-Sleep -Seconds 35
python release_checks.py cadence --interval 4
Start-Sleep -Seconds 40
python release_checks.py cadence --interval 2
```

```powershell
python sampling_controller.py --interval 8 --apply
Start-Sleep -Seconds 49
python release_checks.py cadence --interval 8
Start-Sleep -Seconds 30
python release_checks.py cadence --interval 2
```

Expected Serial messages: 4000 or 8000, then fallback 2000 after expiry. Leases expire after 60 seconds; the sketch polls approximately every 10 seconds. Check actual timestamp intervals, freshness and expiry, not just the recommendation. Timing is approximate: repeat a supervised trial after expiry if an interval is missed; do not repeatedly renew commands to manufacture a pass. Network calls can introduce jitter. Confirm the 2-second fallback after disconnect/expired lease as well.

Only after all trials pass may the owner use `python run_clamee.py --apply-sampling` (or one standalone controller with `--loop --apply`, never both). Renewal is conditional on fresh valid readings and stable cadence. The policy can revert to 2 seconds during transitions. Do not rely on fixed-cadence candidate retraining while collecting mixed-cadence streams; use `--no-retrain` if appropriate.

Rollback: stop controller, wait for lease expiry or send an explicit 2-second command while still authorized, verify timestamps, disable the .env flag and reflash known-working firmware with adaptive control false if needed.

## Historical archive and backup

```powershell
python data_archiver.py --status
```

The launcher normally archives automatically. If running separately, stop the existing archive worker first:

```powershell
python data_archiver.py --loop --poll 60 --max-batches 20
```

Reads up to 20 bounded pages of 1,000 records per cycle. Push ID is the primary key; raw successful and failed readings are preserved. Records and cursor are committed together; late keys behind the cursor or changed records may require reconciliation. Stop the writer before a controlled rescan using `python data_archiver.py --rescan --loop`. Stop when caught up; monitor quota. An export is available with `python data_archiver.py --export`; the CSV is sorted by push ID, not necessarily measurement time. SQLite integrity does not establish full coverage.

For independent backup and restore, stop archive/retraining/launcher processes first. Replace E: with your trusted second physical drive:

```powershell
New-Item -ItemType Directory -Force E:\ClameeBackup
$stamp = Get-Date -Format yyyyMMdd_HHmmss
$backup = "E:\ClameeBackup\sensor_history_$stamp.sqlite3"
python history_cleanup.py --snapshot-to "$backup"
python release_checks.py restore --backup "$backup" --destination "E:\ClameeBackup\restore_test_$stamp.sqlite3"
```

Require a PASS, then preserve the backup and original database. Snapshot refuses overwrite. Restore compares record count and logical content digest; neither proves complete Firebase coverage. Keep original datasets, models, output ledgers and reports backed up securely too.

History retention is disabled by default. The guarded cleanup utility supports a bounded **read-only preview**:
```powershell
python history_cleanup.py --secondary "$backup" --batch-size 100
```
A preview does not delete records. The separate destructive mode is intentionally not part of normal operation or release verification. It requires explicit approval, verified independent copies, reconciliation, synchronized timestamps, source binding, candidate payload matching in both copies and conditional ETag deletion. It targets only eligible old history keys (24-hour minimum retention), skips changed records and does not remove the archive. On timeouts verify actual state before retrying. No automatic deletion is recommended for V1.
