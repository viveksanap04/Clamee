# Clamee V2 Improvement Audit

Audit date: 2026-12-20  
Current branch: `develop/v2.0`  
Scope: read-only repository, environment, data, firmware, ML, dashboard, and release audit. No implementation recommendations were applied.

## Executive Summary

Clamee is an unusually complete V1 portfolio prototype: it has real sensor ingestion, bounded caching, shadow forecasting, an SQLite archive, anomaly and alert logic, candidate retraining, a Django dashboard, firmware lease logic, tests, and release documentation. The core strength is that experimental and deployment boundaries are explicit in several places.

The highest-risk findings are:

1. **The active Python 3.15 environment is not a complete Clamee runtime.** Unit tests pass, but Django and TensorFlow are unavailable, model loading fails, and the Django dashboard cannot start. This is a P0 environment/reproducibility issue.
2. **Live health is currently stale and the dashboard is stopped.** The cache and forecast snapshots have aged beyond their freshness limits, the forecasting snapshot is a recorded `RuntimeError`, and no dashboard HTTP endpoint is reachable.
3. **The physical adaptive-control and 24/7 operation claims are unverified.** The Q-table is an offline proxy, and there is no measured battery or network-overhead result.
4. **Security and operational evidence is incomplete.** Local credentials are ignored, the basic index scan passes, and Firebase read access works. However, read rules, service-account privilege, full Git history, backup recovery, and untrusted model/artifact handling have not been fully proven.
5. **Persistence and Ridge remain stronger than the historical LSTM/Ridge candidates on the available evidence.** Persistence is selected for all three cadences and both targets in the frozen validation policy.

## 1. Verification Status

| Check | Status | Evidence |
|---|---|---|
| Git branch | PASS | `develop/v2.0` |
| Git working tree | PASS: known modifications | 18 existing modified files; no evidence of audit changes to source |
| Python version | WARNING | Active interpreter: Python 3.15.1 |
| Dependency consistency | PASS | `python -m pip check`: no broken requirements |
| Complete Python unit suite | PASS | 81 tests, 15.953 s, `OK` |
| `compileall` | PASS | All Python files compiled without syntax output |
| Notebook parsing | PASS | 6 notebooks parsed successfully |
| `run_clamee.py --dry-run` | PASS | Six child services and all command definitions resolved |
| Firebase read-only sample | PASS | 10 bounded records read; `Read 10 records; no writes were made.` |
| Firebase control writes | NOT TESTED | No write calls made |
| Forecasted live artifact | FAIL | Cache stale; snapshot reports `Shadow cycle failed: RuntimeError` |
| Trained model loading | FAIL | TensorFlow unavailable in active interpreter |
| Django check | FAIL | Django unavailable in active interpreter |
| Dashboard HTTP | FAIL | Local endpoint unavailable |
| SQLite integrity | PASS | Archive, live forecast, adaptive forecast and alerts databases report `ok` |
| Archive overlap check | PASS / LIMITED | 176 of 180 latest cache IDs matched; 107,960 archive rows |
| Historical archive backup completeness | NOT TESTED | No complete Firebase-minus-archive comparison |
| Restore test | PASS | Previous restore test passed 1 record, but did not prove complete Firebase recovery |
| Release index credential scan | PASS / LIMITED | Basic tracked-path scan passed; full history not scanned |
| Hardware, battery and Wi-Fi trials | NOT TESTED | No hardware upload or runtime trial performed |

The test suite passing is not sufficient evidence of a complete environment because several tests use mocked or optional dependencies.

## 2. Complete Repository Inventory

> “Generated” includes ignored outputs, caches, private datasets and credential files. It does not mean safe for publication.

### Root Python and operations

| Path | Responsibility | Implementation | Dependencies | Problems / opportunities |
|---|---|---|---|---|
| `run_clamee.py` | Supervise local workers | Launcher lock, Popen, restart backoff, Ctrl+C cleanup | stdlib, python-dotenv | Good safe default; restart does not validate worker readiness; signal handling differs on Windows |
| `run_cached_worker.py` | Adapt existing workers to cache | Dynamically imports workers and replaces Firebase fetch | stdlib, src.live_cache | Narrow adapter; useful now, can later become generic worker runner |
| `firebase_ingestion.py` | Poll Firebase and write local cache | Incremental timestamp cursor plus periodic full refresh | Firebase, pandas | Cache-only; no worker liveness signal except log/cache snapshot |
| `adaptive_forecasting.py` | Shadow forecast and ledger | Reads cache, 2-second grid, model selection, ledger, snapshot | pandas, NumPy, TensorFlow optional | Duplicate forecast and ledger responsibilities; fallback behavior currently needs TensorFlow/Django environment |
| `forecasting.py` | Legacy/classical forecast workflow | Offline forecast implementation | pandas, NumPy | Potentially duplicated with `adaptive_forecasting.py`; confirm usage |
| `data_bridge.py` | Firebase connect/read/write guards | Bounded reads and explicit write functions | firebase-admin | Read-only bridge also owns write methods; separate module boundaries would improve safety |
| `data_archiver.py` | Archive Firebase history | Bounded push-ID pages, cursor, SQLite transaction | Firebase, src.storage | Strong no-delete design; no backup scheduling/verification automation |
| `history_cleanup.py` | Explicit history deletion/retention | CLI cleanup | Firebase | High-risk function, strong opt-in requirement; keep disabled until rules and backup gates exist |
| `data_analytics.py` | Offline analytics helper | pandas analysis | pandas | Usage unclear; risk of unused/legacy surface |
| `iot_forecasting_training.py` | Legacy training entry point | Single training workflow | TensorFlow | Duplicate with notebooks and archive retraining; consolidate or document as demo |
| `auto_retrain.py` | Candidate retraining supervisor | Repeated archive-only candidate runs | src.archive_retraining | No automatic promotion; useful now |
| `sampling_controller.py` | Q-policy recommendations and opt-in lease writes | 15-second loop, explicit environment gates | Firebase, pandas | Simulated policy only; 60-second lease; no hardware measurement |
| `sensor_anomaly.py` | Anomaly detection service | Reads cache and writes snapshot | src.anomaly_detection | Verify scheduling and stale-data handling |
| `alert_monitor.py` | Alert generation worker | Loop, cache/SQLite integration | src.alert_center | Good separation; no external notification route |
| `system_health.py` | Read-only integrated health | Cache, forecast, ledger, archive, dashboard checks | stdlib | Useful but it reads no Firebase; `--watch` can prove only local progress |
| `release_checks.py` | Environment, restore, release and Git checks | pip inventory, SQLite restore, tracked-index scan | stdlib | Limited scan is not a full secret/history audit |

### Shared `src/` modules

| Path | Responsibility | Implementation | Problems / opportunities |
|---|---|---|---|
| `src/data.py` | Cleaning and regularization | UTC parse, bounds, status, de-duplication, 2-second grid | Core shared logic; `clean_records` enforces exact record IDs but can detect conflicts only after dropping duplicate rows |
| `src/sequences.py` | Sequence construction | Sliding-window helper | Keep; verify no window crosses splits |
| `src/model.py` | Keras model loading/building | Load `.keras` and scalers | TensorFlow optional import; model loading is trusted-file pickle/joblib adjacent |
| `src/model_selector.py` | Validation-only model selection | Matched origins, persistence/LSTM, frozen policy | Strong experiment discipline; add confidence intervals and prospective replay |
| `src/residual_forecasting.py` | Ridge/persistence/recent mean candidates | Ridge residual features | Stronger practical candidate; fixed alpha, no hyperparameter search |
| `src/adaptive_sampling.py` | Cadence detection and policy recommendation | 5-gap cadence validation and Q lookup | 0.5 s tolerance may classify sparse polling; fallback is conservative |
| `src/archive_retraining.py` | Candidate retraining from SQLite archive | Ridge retraining and run folders | No promotion; add data quality gate and baseline model hash |
| `src/live_cache.py` | Atomic cache merge/write/read | 180-record snapshot | Good cache fallback; stale snapshot handling depends on worker |
| `src/storage.py` | SQLite archive primitives | Source binding, UPSERT, transaction verification | Good integrity and no-delete behavior; add size and backup test |
| `src/anomaly_detection.py` | Statistical anomaly flags | Rolling/bounds logic | Verify thresholds and overlapping-window deduplication |
| `src/alert_center.py` | Alert ledger and summaries | SQLite state/history | No external delivery; appropriate for local V1 |
| `src/settings.py` | Shared constants | Paths and targets | Minimal and understandable |

### Forecasting and sampling notebooks

| Path | Responsibility | Findings |
|---|---|---|
| `Weather_Forecasting.ipynb` | Master forecasting notebook | 55 code cells; detailed EDA and cleaning structure. It is 1.03 MB and contains notebook outputs. Kernel is `ai_env`, not a documented committed environment. |
| `notebooks/Forecasting_Accuracy_Optimization.ipynb` | Ridge/recent mean/persistence optimization | Chronological split and validation-only policy; fixed Ridge alpha; explicit 1% improvement threshold. |
| `notebooks/Intelligent_Model_Selection.ipynb` | LSTM versus persistence selection | Matched origins and horizons; frozen policy. Good experimental discipline but only historical test evidence. |
| `notebooks/Sampling_4sec` / `Sampling_Interval_Experiment.ipynb` | 4-second sampling experiment | 35 code cells, aligned grids and Keras/LSTM candidates. |
| `notebooks/Sampling_8sec_Experiment.ipynb` | 8-second sampling experiment | 35 code cells, matching 8-second sample grid. |
| `reinforcement_learning/IOT_RL.ipynb` | Offline Q-learning demonstration | 5 code cells, test/fixed comparison and deployment caveat. |

All six notebooks are syntactically valid. Execution in the active 3.15 environment is not proven.

### Firmware

| Path | Responsibility | Findings |
|---|---|---|
| `esp32_weather_station/Clamee_Adaptive/Clamee_Adaptive.ino` | Main DHT22/Wi-Fi/Firebase firmware | Sensor validation, NTP, reconnect, offline queue, live/history writes, control lease |
| `esp32_weather_station/Clamee_Adaptive/sampling_lease.h` | Pure lease logic | Strong 2/4/8-second allowlist and expiry |
| `esp32_weather_station/sampling_control.h` | Legacy/simple lease helper | Duplicate lease logic; may be obsolete |
| `esp32_weather_station/Clamee_Adaptive/secrets.example.h` | Credential template | Keep; never commit populated values |
| `esp32_weather_station/Clamee_Adaptive/secrets.h` | Populated local credentials | Ignored, not tracked by the basic scan |

The firmware has `ENABLE_ADAPTIVE_CONTROL = true` in the source despite safe local launcher defaults. This is behaviorally inconsistent with the README’s “start false.” It must be reviewed before hardware work.

### Django and frontend

| Path | Responsibility | Findings |
|---|---|---|
| `weather_station_gui/manage.py` | Django entry point | Standard |
| `weather_station_gui/settings.py` | Legacy settings | Minimal; likely alternate/development |
| `weather_station_gui/enhanced_settings.py` | Active dashboard settings | Imports wildcard settings and uses `enhanced_urls` |
| `weather_station_gui/urls.py` | Classic routes | Dashboard and alerts |
| `weather_station_gui/enhanced_urls.py` | Unified routes | `/adaptive/`, `/api/adaptive/`, and alert patterns |
| `weather_station_gui/webapp/enhanced_views.py` | Adaptive HTML/API | Safe GET, JSON cache-control |
| `weather_station_gui/webapp/dashboard_data.py` | Dashboard snapshot and archive stats | Read-only; caches archive count for 30 seconds |
| `weather_station_gui/webapp/templates/adaptive_dashboard.html` | Unified dashboard | Responsive plain HTML/CSS/Canvas, navigation, alerts panel |
| `weather_station_gui/webapp/templates/alerts_dashboard.html` | Standalone alerts page | Keep only if route needed; potential duplicate UI |
| `weather_station_gui/webapp/templates/dashboard.html` | Legacy dashboard | Consolidation candidate |

### Tests

| Path group | Responsibility | Result |
|---|---|---|
| `tests/test_*.py` | Core Python behavior | 81 tests pass under active environment |
| `tests/test_sampling_lease.cpp` | Firmware lease host test | Not executed; no C++ compiler evidence |

The suite should gain startup integration tests, forecast failure snapshots, Django API tests under a real environment, archive backup recovery, and Firebase read-only mocks.

### Documentation and configuration

| Path | Responsibility | Findings |
|---|---|---|
| `README.md` | Project overview | Accurate about prototype and shadow mode |
| `docs/MODELING.md` | Evaluation methodology | Good limitations and split documentation |
| `docs/OPERATIONS.md` | Setup/operations | Include credential handling and worker recovery |
| `docs/RELEASE.md` | Release procedure | Good local-first verification model |
| `Requirements-V1.txt` | Pinned direct dependencies | Active Python 3.15 is incompatible with planned TensorFlow/Django runtime evidence |
| `requirements.txt` | Older/alternate requirements | 232 bytes, 232 bytes according to file listing; could cause confusion; determine if obsolete |
| `.gitignore` | Private/generated exclusion | Good broad exclusions; does not prove prior Git history |
| `.env.example` | Configuration template | Keep |
| `.env` | Local configuration | Present and ignored; values not printed |

### Data, models and generated artifacts

| Path | Responsibility | Findings |
|---|---|---|
| `dataset/1_day_dataset.csv` | 45,357 rows | 87 missing temperature/humidity, 14 duplicate timestamps |
| `dataset/7_days_dataset.csv` | 359,124 rows | 669 missing values, 66 duplicate timestamps |
| `dataset/20-25_days_dataset.csv` | 1,021,948 rows | 3,670 missing values, 162 duplicate timestamps |
| `dataset/archive/sensor_history.sqlite3` | Raw archive | 19.795968 MB, integrity `ok`, 107,960 records |
| `dataset/archive/sensor_history.csv` | CSV export | 4.195 MB; duplicate backup representation |
| `models/*.keras`, `*.joblib` | Keras and scaler artifacts | Loading in active environment failed due missing TensorFlow |
| `models/accuracy_optimization/*.joblib` | Ridge candidate artifacts | Small, practical candidates |
| `outputs/adaptive/forecasts.sqlite3` | Live forecast ledger | 23.998 MB, integrity `ok` |
| `outputs/live_forecasts.sqlite3` | Legacy ledger | 2.834 MB, integrity `ok` |
| `outputs/alerts/alerts.sqlite3` | Alert ledger | 20.48 KB, integrity `ok` |
| `outputs/launcher_logs/*` | Worker logs | Useful but unstructured text |
| `outputs/retraining/runs/*` | Timestamped candidate runs | Candidate isolation is good; no promotion |

Generated caches and `__pycache__` directories are redundant or disposable. They should not be committed.

### Missing, unused or obsolete candidates

- `run_all.py` requested in the prompt is missing.
- `reference/` is absent despite README attribution; licensing cannot be verified.
- `outputs/`, `models/`, and private datasets are intentionally absent from source release but are present locally.
- `sampling_control.h` and `sampling_lease.h` duplicate lease logic.
- `forecasting.py`, `Weather_Forecasting.ipynb`, notebook outputs and archive retraining overlap.
- `models/` includes both live and experiment-specific artifacts; ownership and promotion state are not encoded consistently.
- There are no committed GitHub Actions workflows, Docker files or Compose files.

## 3. Current Architecture and Data Flow

```mermaid
flowchart LR
    ESP[ESP32 + DHT22] -->|Firebase live/history JSON| RTDB[(Firebase RTDB)]
    RTDB --> ING[firebase_ingestion bounded polling]
    RTDB --> ARC[data_archiver push-ID cursor]
    ING --> CACHE[outputs/ingestion/recent.json]
    CACHE --> FORE[adaptive_forecasting]
    CACHE --> ANOM[sensor_anomaly]
    FORE --> LEDGER[(forecast ledger SQLite)]
    FORE --> SNAP[adaptive/latest_forecast.json]
    ANOM --> ALERTS[alert_center SQLite]
    ARC --> RAW[(sensor_history SQLite)]
    RAW --> RETRAIN[archive_retraining]
    RETRAIN --> CAND[Timestamped candidate artifacts]
    FORE --> SAMQ[Q-table recommendation]
    SAMQ -. explicit opt-in 60 s lease .-> RTDB
    RTDB -. device reads .-> ESP
    SNAP --> DJ[Django dashboard]
    ALERTS --> DJ
    RAW --> DJ
```

### Communication boundaries

- ESP32 pushes live state and history records.
- Ingestion fetches bounded timestamp-ordered history and atomically replaces a cache.
- Forecast and anomaly workers use the cache instead of direct Firebase polling.
- The archiver fetches history by push-ID cursor and stores raw JSON in SQLite.
- Retraining reads the local archive and produces isolated candidates only.
- The controller can publish a separate control node but does not affect history or live sensor nodes.
- Django reads only local JSON/SQLite and exposes local HTTP pages.

### Weaknesses

- `adaptive_forecasting.py` fetches Firebase directly through `fetch_recent` even though `run_cached_worker.py` replaces it for launcher use. The cache adapter narrows duplication but still permits two read patterns.
- Cache freshness is snapshot-based, while workers have no shared supervision/ready endpoint.
- Model selection, live forecast ledger, snapshot, and service orchestration are coupled in one large cycle.
- SQLite ledger growth and retention are not defined/verified.
- The dashboard presents live and historical evidence without always distinguishing stale snapshots.
- Firmware adaptive control is enabled by source constant, while the Python and README controls stress explicit opt-in.

## 4. Terminal Evidence

```text
git status --short
# 18 existing modified files, including README, notebooks and selected source files

git branch --show-current
# develop/v2.0

python --version
# Python 3.15.1

python -m pip check
# No broken requirements found.

python -m unittest discover -s tests -v
# Ran 81 tests in 15.953s
# OK

python run_clamee.py --dry-run
# ingestion, forecasting, controller, dashboard, archiver, retraining
```

Additional evidence:

- `python -m compileall -q .`: PASS.
- All 6 notebooks parsed.
- Read-only Firebase retrieval returned 10 records.
- Django check: FAIL (`ModuleNotFoundError: django`).
- Keras model load: FAIL (`ModuleNotFoundError: tensorflow`).
- SQLite integrity: PASS for all 4 databases.
- Read-only integrated health: FAIL because cache/forecast are stale and dashboard is stopped.
- Release Git scan: PASS basic, limited full-history result not proven.

## 5. Existing Strengths

- Chronological splitting and matched forecast origins.
- Persistence/LSTM comparison with separate validation and test evidence.
- Explicit “offline only” and “shadow mode” boundaries.
- Separate control and history Firebase paths.
- Local 60-second control lease and firmware fallback.
- No automatic model promotion.
- Bounded Firebase reads and local cache.
- Atomic JSON cache and snapshot writes.
- SQLite source binding and payload verification.
- 81 passing unit tests.
- Good operational/modeling documentation.
- Unified dashboard with alerts navigation.

## 6. Machine Learning Audit

### Verified historical results

The frozen Ridge candidate policy selects Persistence for:

- Temperature and humidity
- 2-second, 4-second and 8-second cadences
- All 8, 16, 24, 32, 40, 48 and 56-second horizons

Validation MAE:

- Temperature: `0.02163837915701135`
- Humidity: `0.2063693868603996`

The README reports an older 60-second held-out comparison where Persistence also outperformed LSTM. The latest optimized policy also documents Ridge and recent mean candidates. Use `outputs/accuracy_optimization/` as the newest repository evidence; do not report the old 60-second number as fresh validation.

### Why persistence outperforms

The evidence supports a short-memory process:

- Very short horizons.
- Measurements are highly autocorrelated.
- Added model complexity is not recoverable from the current data coverage.
- LSTMs may not have enough diversity or context.
- Scaling and split artifacts or insufficient training windows can amplify errors.
- Historical test values may be strongly dominated by slowly changing indoor readings.

This is a hypothesis supported by persistence and candidate policies, not proof of all underlying causes.

### Data quality findings

- 1-day: 45,357 rows, 87 missing temperature/humidity, 14 duplicate timestamps.
- 7-day: 359,124 rows, 669 missing values, 66 duplicate timestamps.
- 20–25-day: 1,021,948 rows, 3,670 missing values, 162 duplicate timestamps.
- No row duplicates by `record_id` in the inspected files.
- Timestamp order and export overlap require careful chronological reprocessing.
- Status, range and record-ID handling are implemented in `src/data.py`.

### Experimental plan

Pursue only a justified, identical-origin plan:

1. Freeze one chronological train/validation/test partition by wall-clock time.
2. Generate common 2-second forecast origins; thin consistently.
3. Compare Persistence, moving mean, exponential smoothing, Ridge, and optionally XGBoost/LightGBM.
4. Start with horizons 8, 16, 24, 32, 40, 48 and 56 seconds.
5. Add only new 5-minute and 15-minute horizons if sensor use cases justify them.
6. Add season/day-of-week features only if the data has sufficient repeated coverage.
7. Run Ridge and LightGBM/XGBoost baselines before any DLinear or TCN experiment.
8. Evaluate MAE, RMSE, bias, worst-segment error and uncertainty.
9. Promote no model without prospective live evidence.

Do not add external weather data or pretrained external models.

## 7. Adaptive Sampling and Reinforcement Learning Audit

### What is verified

- 2, 4 and 8-second actions are allowlisted.
- Q-learning is trained offline on the historical chronological grid.
- The reward is:
  `[-1, 1.5, 1][quality] * interval_index`
- Test adaptive:
  - reward `216644.5`
  - 74.51% avoided-sample proxy
  - 61,664 decisions
  - held temperature MAE `0.010315`
  - held humidity MAE `0.053045`
- Fixed 2-second test:
  - reward `253737`
  - 238,703 decisions
  - held temperature MAE `0.009012`
  - held humidity MAE `0.030747`

### Problems

- The reward makes interval length a benefit; it does not measure energy, accuracy cost or Firebase/network cost.
- The quality threshold is a fixed 0.2 sum-of-absolute-change value.
- States only encode combined change and selected interval.
- Equal-duration comparison is not clearly demonstrated in the Q-learning output.
- `samples_avoided_proxy_pct` is not battery savings.
- 74.51% avoided samples is in simulated covered-grid units and may not correspond to ESP32 physical sampling.
- The firmware and network overhead are not modeled.

### Recommendation

Start with a threshold-based or statistical policy; compare it to fixed 2-second and Q-learning policies in equal-duration physical trials. Q-learning is not necessary until a threshold policy demonstrates a repeatable deficit and enough environmental diversity exists.

## 8. IoT and Firmware Audit

### Existing positive implementation

- NTP epoch synchronization.
- Wi-Fi reconnection flag.
- DHT22 range and NaN validation.
- 100-record offline queue.
- Queue removal only after successful upload.
- 2/4/8-second lease allowlist.
- Lease expiry and tick-duration fallback.
- Separate live, history and control paths.

### Weaknesses and missing evidence

- `ENABLE_ADAPTIVE_CONTROL = true` conflicts with a conservative launch/README default.
- Firmware uses legacy Firebase client credentials and legacy database secret.
- Offline queue is FIFO RAM-only and lost on reboot/power failure.
- Live value can be disconnected and invalid status handling should be tested.
- DHT22 no-read and repeated-read behavior should use a minimum success window.
- Millisecond timestamp is based on second-level NTP and no clock drift statistics.
- No Wi-Fi RSSI, network RTT or Firebase failure counters.
- No measured sensor-to-NTP timestamp accuracy.
- No brownout or watchdog behavior is documented.
- No flash wear/partition analysis.
- No measured ESP32 power and DHT22 duty cycle.
- No duplicate push-ID protection at the firmware level, although push IDs are unique.

Existing hardware can validate thresholds, Wi-Fi recovery, offline queue, lease fallback and measured wall-clock readings. Battery measurement requires a current logger or purpose-built current measurement.

## 9. Data Engineering Audit

### Storage

Verified SQLite:

| Database | Bytes | Integrity |
|---|---:|---|
| `dataset/archive/sensor_history.sqlite3` | 19,795,968 | `ok` |
| `outputs/adaptive/forecasts.sqlite3` | 23,998,464 | `ok` |
| `outputs/live_forecasts.sqlite3` | 2,834,432 | `ok` |
| `outputs/alerts/alerts.sqlite3` | 20,480 | `ok` |

The archive has 107,960 records. Extrapolation at 2-second cadence:

| Period | Readings | Extrapolated raw archive size |
|---|---:|---:|
| 1 day | 43,200 | ~7.92 MB |
| 1 month (30 days) | 1,296,000 | ~237.62 MB |
| 1 year (365 days) | 15,768,000 | ~2.89 GB |

This estimate uses 19.795968 MB / 107,960 = ~183.7 bytes per archived record in the current SQLite. It excludes indexes, payload changes, deduplicated gaps and forecast ledgers.

### Practical choices

- **CSV:** keep as export/debug, not primary database.
- **Parquet:** useful only after a data lake or long-term columnar analytics need appears.
- **Pandas:** keep for this scale; Polars is not justified unless processing becomes a measured bottleneck.
- **SQLite:** keep primary storage for one local node.
- **PostgreSQL:** defer until multiple devices/concurrent writers require it.
- **DuckDB:** useful for ad hoc archive analytics, not a runtime database.
- **MQTT:** justify only for multiple devices or unreliable transport; Firebase is already adequate for one device.

### Gaps

- Incremental ingestion is bounded, but full-refresh and cursor behavior need replay tests.
- Firebase rules, quotas and deletion behavior are unverified.
- Late inserts may be missed unless `--rescan` is used.
- Ledger growth and archive backup cadence are not clearly enforced.
- No tested automated backup outside the SQLite file.
- No restore procedure is tested for full archive content.

## 10. Backend Engineering Audit

### Django

Django is appropriate for this local portfolio and the current data scale. It provides routes, templates and JSON APIs with modest complexity. Do not migrate to FastAPI or Flask now; no concrete benefit is demonstrated.

Problems:

- Active environment lacks Django.
- Settings split between `settings.py` and `enhanced_settings.py`.
- Classic and enhanced URL/routes overlap.
- Three dashboard templates overlap in responsibility.
- Dashboard API uses direct file reads and caches archive counts.

### Process management

The launcher is understandable and has a lock, backoff and stop-all behavior. Improvements should focus on readiness, structured logs and per-worker health:

- Add health endpoints or status files for each worker.
- Avoid restart loops that do not increment or report a full restart date.
- Keep Windows process-group behavior tested.
- Use one process supervisor only; do not add Docker Compose merely for current local single-host operation.

## 11. Frontend and Dashboard Audit

### Strengths

- Clear visual hierarchy.
- Responsive 2-column/1-column breakpoints.
- Unified dashboard and Sensor Alerts navigation.
- Canvas-based actual/forecast charts.
- 5-second refresh.
- Alert severity distribution and history.
- Explicit unmeasured-energy and forecast limitations.

### Weaknesses

- Canvas chart lacks robust axes, empty-state legend and accessibility text beyond aria labels.
- No loading skeleton or API timeout distinction for a stopped server.
- Stale sensor and forecast values are handled but the chart may retain previous `data`.
- Mobile tables overflow but have a scroll wrapper.
- Alert API and dashboard API have separate refresh loops.
- Plain JavaScript is appropriate; React/TypeScript is not justified yet.

### Missing operational information

- Worker process state.
- Last ingestion/archiver/retraining success.
- Forecast ledger match lag.
- Firebase control lease state.
- ESP32 Wi-Fi RSSI and offline queue depth.
- Sensor timestamp and clock drift.
- Alert acknowledgement.
- Backup status and last restore test.
- Data-quality counts and late-reading count.

## 12. MLOps Audit

### Keep lightweight

- Timestamped retraining folders.
- Frozen policy JSON.
- Candidate artifacts isolated from live artifacts.
- No automatic promotion.
- MAE/RMSE report CSV.

### Implement now

- Manifest for model/candidate hashes.
- Data quality gate and minimum origin count.
- Exact dataset/code/seed capture.
- Human-approved promotion record.
- Prospective live model ledger.
- Rollback copy of last approved policy/artifacts.
- Drift threshold only after enough live samples.

### Defer

- MLflow is optional until experiments are frequent and team-based.
- DVC is optional until models/datasets grow beyond current Gitignore and local workflow.
- Optuna is deferred until Ridge/hyperparameter baselines and horizons are established.
- Evidently or another maintained drift tool is deferred until the live ledger has sufficient history.

## 13. Security and Reliability Audit

### P0 verified or likely critical

- `ENABLE_ADAPTIVE_CONTROL = true` in the firmware: review and set a safe false default before any hardware upload.
- Active environment missing Django/TensorFlow means deployment is not reproducible.
- No full Git-history secret scan.
- No service-account privilege or Firebase rules verification.
- `.keras` and `.joblib` artifacts are loaded without a cryptographic manifest/signature.
- Legacy Firebase database secret is an acknowledged credential model.
- History deletion code exists and should remain isolated and disabled.

### P1 high reliability

- Add archive backup/restore verification.
- Add worker readiness and restart metrics.
- Monitor stale cache and forecast.
- Add index and transaction validation for all SQLite ledgers.
- Bound log growth and avoid credentials in exceptions.

### P1 security

- Use Firebase IAM/scoped credentials if supported by the chosen client.
- Remove legacy database secret and migrate to documented token-based access.
- Verify RTDB rules allow sensor writes, server read-only history access and no public control/delete access.
- Add artifact hashes and reject unknown model types.
- Confirm private files have never been committed.

### NOT TESTED

- Full Git history.
- Firebase security rules.
- Service-account identity/role.
- End-to-end backup recovery.
- Firmware credential compromise response.
- Dependency vulnerability scan.

## 14. Technology Modernization Matrix

| Technology | Current installed | PyPI/upstream stable queried | Purpose | Issue | Proposed change | Benefit | Risk |
|---|---:|---:|---|---|---|---|---|
| Python | 3.15.1 | 3.15 family exists | Runtime | TensorFlow/Django unavailable | Use Python 3.11/3.12 reproducible environment until TensorFlow support verified | Reproducible runtime | Package downgrade in local environment |
| NumPy | 2.5.4 | 2.5.5 | Arrays | Patch behind latest | KEEP/OPTIMIZE | Stable | No need to chase patch versions |
| pandas | 3.1.1 | 3.1.2 | Data/series | Patch behind latest | KEEP | Stability | pandas 3 API compatibility should be tested |
| scikit-learn | 1.9.1 | 1.10.0 | Ridge/preprocessing | Patch/minor behind | KEEP for now | Stable Ridge behavior | Pin and test before upgrade |
| TensorFlow/Keras | not installed | 2.22.0 / 3.16.0 | LSTM training and loading | `.keras` runtime unavailable | UPGRADE only after Python compatibility test | Restores deep-learning experiments | Heavy dependency; Python support risk |
| Firebase Admin | 7.8.0 | 7.8.0 | Firebase server SDK | Legacy credential model | KEEP short term; UPGRADE auth architecture later | Stable read | Migration required for security |
| Django | not installed | 6.1.4 | Dashboard | Dashboard cannot start | UPGRADE/RESTORE 5.2 or 6.1 only after test matrix | Restores dashboard | Django 6 may require Python 3.12+ |
| python-dotenv | 1.2.4 | 1.2.4 | Environment config | Current | KEEP | Simple | Validate no secret logging |
| joblib | 1.6.0 | 1.6.0 | Ridge/scaler storage | Current | KEEP | Compatible | Avoid untrusted file loading |
| Jupyter/ipykernel | 1.1.1 / 7.4.0 | 1.1.1 / upstream stable queried via PyPI not isolated | Notebooks | Separate kernel not committed | OPTIMIZE environment | Reproducible notebooks | Kernel mismatch |
| Matplotlib | 3.11.2 | 3.11.2 | Notebook charts | Current | KEEP | No benefit from change | Upgrade only with suite |
| requests | 2.34.2 | 2.34.2 | HTTP utility | Current | KEEP | Stable | Low usage |
| XGBoost/LightGBM | installed not used in runtime | 3.4.1 / 4.7.0 | Candidate baselines | Not part of current workflow | OPTIONAL | Potential simple baselines | Do not add until evaluation justifies |
| Firebase ESP library | Legacy in source | Verify official supported library | Firmware transport | README identifies legacy client | UPGRADE | Security/support | Firmware upload and hardware testing |
| DHT library | Legacy class | Verify board core/library versions | Sensor | Deprecated risk unknown | OPTIMIZE | Reliability | API and compiler compatibility |

Current/official status was queried from PyPI on 2026-12-20. Django and TensorFlow compatibility must be tested in a fresh virtual environment before manifest changes.

## 15. Improvement Recommendations

### P0 — Critical

| Improvement | Existing implementation | Files/functions | Problem | Proposed implementation | Alternatives | Benefit | Effort | Testing | Rollback |
|---|---|---|---|---|---|---|---|---|---|
| Restore a pinned, runnable environment | Requirements pins a 3.11/ML stack, active runtime is 3.15 | `Requirements-V1.txt`, `README.md` | Django/TensorFlow unavailable | Create Python 3.11/3.12 `.venv`, document activation, pin compatible TensorFlow/Django/Jupyter | Conda env | Restores full app | 1–2 h | install, pip check, Django, model load, unit suite | Use existing environment snapshot |
| Firmware adaptive-control safety review | `ENABLE_ADAPTIVE_CONTROL = true` | `Clamee_Adaptive.ino` | Contradicts safe defaults | Set false or make hardware compile-time opt-in | Remote read-only trial | Prevent accidental writes | 0.5 h | compile, lease host test, staged hardware trial | Previous binary/source |
| Reproduce and repair live health | Cache/forecast stale | `firebase_ingestion.py`, `adaptive_forecasting.py`, `system_health.py` | Full live stack not running | Diagnose runtime missing TensorFlow/Django first | Run only cache/forecast if no model | Recovers end-to-end status | 2–6 h | watch health, ledger, dashboard | Restore previous snapshot |

### P1 — High impact

| Improvement | Existing implementation | Files/functions | Problem | Proposed implementation | Alternatives | Benefit | Effort | Testing | Rollback |
|---|---|---|---|---|---|---|---|---|---|
| Prospective forecast replay | Ledger exists | `adaptive_forecasting.update_ledger` | Historical test may be stale | Read-only rolling origin evaluation; release gates | Notebook-only backtesting | Real forecast evidence | 1–3 days | matched-origin and drift tests | Disable promotion |
| Archive backup/recovery automation | SQLite + manual restore | `release_checks.restore`, `data_archiver.py` | Recovery unverified | Scheduled backup, restore sample, content digest | Cloud backup if available | Data reliability | 1 day | restore complete test database | Keep previous backup |
| Firebase rules and privileges | Legacy secret/client | `data_bridge.py`, firmware | Public or excessive access unknown | Least-privilege read/write rules | MQTT/auth service | Security | 0.5–2 days | denied-path tests | Ruleset rollback |
| Worker readiness/structured status | Logs and lock | `run_clamee.py`, `system_health.py` | Worker failure can look ready | Shared status endpoint/files with start/heartbeat/error | Supervisor-only status | Reliable operations | 1 day | kill/restart tests | Revert launcher |
| Physical adaptive sampling trial | Offline Q-table | `sampling_controller.py`, firmware | No battery/network evidence | Equal-duration fixed/threshold/Q trials | Threshold only | Justified sampling policy | 3–7 days | current logger, DHT data, ledger | Restore fixed 2-second |

### P2 — Architecture and maintainability

- Consolidate settings/routes/templates.
- Remove or clearly archive `forecasting.py`, `iot_forecasting_training.py` and duplicate lease header.
- Add model artifact manifest and source policy.
- Add SQLite indexes/ledger retention and regular archive tests.
- Replace text logs with structured JSON for one worker process.
- Separate read/write service modules in `data_bridge.py`.
- Add dashboard states for worker and backup health.
- Add API tests and C++ host test execution.

### P3 — AI and professional features

- Ridge/XGBoost/LightGBM same-origin baseline.
- Prospective uncertainty bands.
- Alert prioritization and acknowledgement.
- Multivariate forecasting only after baselines.
- Long-horizon experiments only if measured use cases.

### P4 — Optional

- MLflow.
- DVC.
- Optuna.
- Evidently.
- DuckDB analytics.
- Docker/Compose.

## 16. Architecture Options

### Architecture A — Minimal improvement

**Stack:** existing Python, Django, SQLite, Firebase, ESP32, HTML/Canvas, static Keras optional.

**Data flow:** keep current cache/forecast/archiver/alerts flow, add worker status and backup checks.

**Infrastructure:** one Windows or Linux host, 2 CPU cores, 2–4 GB RAM, 10–20 GB SSD, local Wi-Fi.

**Cost:** no cloud requirement; Firebase free-tier risk must be verified by usage.

**Complexity:** low.

**Advantages:** fastest, preserves all features.

**Disadvantages:** still local-first, 24/7 host and backup reliability remain self-managed.

**Migration:** pin environment, add readiness, test model load, tighten Firebase rules, add restore test.

### Architecture B — Recommended architecture

**Stack:** same implementation, with one supervised service manager, atomic SQLite ledgers, frozen policy manifests, Django read-only dashboard, optional Ridge retraining, and staged physical trials.

**Data flow:** ESP32 → Firebase → bounded ingestion → cache → independent forecast/anomaly/archiver workers; archive/retraining produces candidate artifacts; human approval updates active policy.

**Infrastructure:** one local host, 2–4 CPU cores, 4–8 GB RAM, 20–50 GB SSD. Optional UPS and tested backup.

**Cost:** low; Firebase usage should remain free/local-first unless volumes require paid tier.

**Complexity:** moderate.

**Advantages:** evidence-driven, portfolio-polished, minimal migration, measured reliability.

**Disadvantages:** not horizontally scalable and requires local uptime.

**Migration:** implement P0/P1 improvements; avoid framework migration or container orchestration until clear need.

### Architecture C — Future scalable architecture

**Stack:** MQTT or multi-device ingestion, PostgreSQL/DuckDB, separate services, queue/broker, object storage, ML registry, remote supervisor.

**Data flow:** multiple ESP32 devices → MQTT broker/API gateway → durable ingestion → PostgreSQL/warehouse; independent model/anomaly/archiver/alert services; registry and human approval.

**Infrastructure:** broker, database, application host, backup/object storage, monitoring.

**CPU/RAM/storage:** at least 4 CPU cores, 8–16 GB RAM, database/SSD sized by records and backup; 1 device does not justify this.

**Cost:** often paid or self-hosted; no free 24/7 guarantee assumed.

**Advantages:** scale and independent deployment.

**Disadvantages:** much higher maintenance and security surface.

**Migration:** split data only after multiple devices or concurrent producers exist.

### Recommendation

**Architecture B** is the best practical balance. Architecture C should wait for multiple devices and measured throughput.

```mermaid
flowchart TD
    ESP[ESP32] --> FB[Firebase restricted rules]
    FB --> ING[Ingestion]
    FB --> ARC[Archive]
    ING --> CACHE[Cache]
    CACHE --> F[Forecast/replay]
    CACHE --> A[Anomaly/alerts]
    ARC --> R[Candidate retraining]
    R --> REVIEW[Human review]
    REVIEW --> POL[Approved policy/artifacts]
    POL --> F
    F --> LEDGER[(Forecast ledger)]
    LEDGER --> HEALTH[Health/backup status]
    LEDGER --> DASH[Django dashboard]
    HEALTH --> DASH
```

## 17. Project Readiness Scores

| Category | Current | Evidence | Weakness | Improvement | Target |
|---|---:|---|---|---|---:|
| Data Science | 7 | Detailed notebooks and cleaning | Live freshness and reproducibility uncertain | prospective replay and quality gates | 9 |
| Machine Learning | 7 | Persistence, Ridge, LSTM candidates | Deep models weaker and environment absent | Ridge baseline and live matched-origin evaluation | 8 |
| Deep Learning | 5 | LSTM artifacts/notebooks | Unavailable TensorFlow runtime; weak results | Keep optional, document expected underperformance | 6 |
| Reinforcement Learning | 5 | Q-table and simulation | Reward and physical validity unproven | Threshold baseline, equal-duration physical trial | 7 |
| IoT Engineering | 7 | DHT/NTP/Wi-Fi/lease/queue | Battery, RSSI and hardware recovery unmeasured | staged hardware validation | 8 |
| Data Engineering | 7 | Archive, cache, ledger | No automated backup/recovery proof | backup, retention and replay tests | 9 |
| Backend Engineering | 6 | Django + worker modules | Active environment lacks Django | restore environment and worker readiness | 8 |
| Frontend Engineering | 7 | responsive dashboard, charts, alert panel | stale/loading/worker states incomplete | operational cards and API fallback | 8 |
| MLOps | 6 | isolated retraining, policies | no manifest, registry or prospective gate | manifest, hashes, rollback, approval | 8 |
| DevOps | 4 | launcher, health, logs | no CI, Docker or 24/7 service manager | CI and local service supervisor | 7 |
| Security | 5 | ignored credentials, write gates | legacy secret, rules and history unverified | scoped auth/rules/secret scan | 8 |
| Scalability | 4 | SQLite and single host | not multi-device | PostgreSQL/MQTT deferred | 6 |
| Reliability | 6 | unit tests, lock, lease, integrity | live stack stale and no recovery proof | readiness, backup and restart tests | 8 |
| Code Quality | 7 | modular shared source | duplicate and legacy surfaces | consolidation and clearer entry points | 8 |
| Documentation | 8 | README, modeling, operations, release | environment and live status drift | generate evidence links and status report | 9 |
| Portfolio Quality | 8 | complete professional prototype | missing CI and live verified run | present verified evidence and honest limitations | 9 |

## 18. Ranked Top 20 Improvements

| Rank | Improvement | Current problem | Expected impact | Effort | Risk | Priority |
|---:|---|---|---|---|---|---|
| 1 | Restore Python/Django/TensorFlow runtime | Active environment cannot load core services | Critical | 1–2 h | Low | P0 |
| 2 | Fix stale live forecast/cache stack | Health check fails | High | 2–6 h | Medium | P0 |
| 3 | Firmware adaptive-control safety default | Control constant is true | High | 0.5 h | Medium | P0 |
| 4 | Prospective forecast evaluation | LSTM/persistence results are mainly historical | High | 1–3 days | Medium | P1 |
| 5 | Archive backup and full restore verification | Recovery unverified | High | 1 day | Low | P1 |
| 6 | Worker readiness and restart health | Popen may restart before readiness | High | 1 day | Medium | P1 |
| 7 | Firebase rules and credential migration | Legacy secret and privilege unknown | High | 0.5–2 days | Medium | P1 |
| 8 | Equal-duration physical sampling trial | Q-learning evidence is simulated | High | 3–7 days | Medium | P1 |
| 9 | Threshold-based sampling baseline | Q-table may be unnecessary | High | 1 day | Low | P1 |
| 10 | Model and policy artifact manifests | Promotion state and hashes are weak | Medium | 0.5 day | Low | P1 |
| 11 | Ridge/LightGBM/XGBoost identical-origin baseline | Ridge experiment exists but more baselines are absent | Medium | 1–3 days | Medium | P2 |
| 12 | Consolidate settings, routes and dashboard templates | Duplicate paths and legacy UI | Medium | 1 day | Low | P2 |
| 13 | Remove or archive duplicate lease/forecast utilities | Duplicate surfaces and ambiguity | Medium | 0.5 day | Low | P2 |
| 14 | Add structured logs and service status | Text logs and no readiness | Medium | 1 day | Low | P2 |
| 15 | Add ledger/retention/index tests | Ledger growth unbounded | Medium | 0.5–1 day | Low | P2 |
| 16 | Add CI | No GitHub Actions workflow | Medium | 1 day | Low | P2 |
| 17 | Improve dashboard operational cards | Missing workers, backup and control state | Medium | 1 day | Low | P2 |
| 18 | Add uncertainty and prospective calibration | Point forecasts only | Medium | 2–5 days | Medium | P3 |
| 19 | Add ESP32 Wi-Fi/RSSI/offline queue diagnostics | No hardware failure evidence | Medium | 1–2 days | Medium | P3 |
| 20 | Add Docker only after local reliability | Current local-first no need yet | Low | 1–2 days | Medium | P4 |

## 19. Separate Lists

### Technologies we should not change

- Pandas and NumPy for current scale.
- SQLite for raw archive and local ledgers.
- Django for the current dashboard.
- Plain HTML/CSS/JavaScript for the current frontend.
- Firebase for a single-device first implementation.
- Persistence as a mandatory forecasting baseline.
- Ridge as the practical candidate before newer alternatives.
- Keras only if a future experiment justifies it.

### Features unnecessarily complex now

- PostgreSQL.
- Kafka/MQTT multi-device architecture.
- React/TypeScript.
- Kubernetes.
- A model registry.
- MLflow/DVC/Optuna/Evidently.
- Docker as the first deployment mechanism.
- Multi-horizon deep architectures before Ridge and LightGBM/XGBoost baselines.

### Components to remove or consolidate

- `forecasting.py` if notebook and adaptive worker are the only production paths.
- `iot_forecasting_training.py` if it does not add a unique CLI.
- `esp32_weather_station/sampling_control.h` if `sampling_lease.h` is the only used implementation.
- Legacy `weather_station_gui/webapp/templates/dashboard.html` if the unified dashboard fully replaces it.
- Legacy `outputs/live_forecasts.sqlite3` if no service consumes it.
- Duplicate notebook outputs when a canonical run folder exists.
- `.codeviz` and `.pyc` caches should remain ignored and not serve as documentation.

### Improvements to postpone

- Framework migration.
- External weather datasets.
- Large model registry.
- Multi-device database migration.
- Paid hosting.
- Automatic model promotion.
- Paid alerting/notification systems.
- Battery optimization claims without hardware measurement.

### Experiments worth pursuing

- Moving average and exponential smoothing.
- Ridge residuals with chronological walk-forward origin evaluation.
- LightGBM/XGBoost if Ridge and mean baselines do not improve.
- Threshold or statistical adaptive sampling.
- Prospective live uncertainty.
- Different fixed horizons matched to observed use cases.

### Physical hardware validation required

- 2-second fixed baseline.
- 4-second and 8-second fixed trials.
- Threshold adaptive sampling.
- Q-learning live trial.
- ESP32 current and Wi-Fi battery use.
- NTP drift and timestamp accuracy.
- Offline queue and reboot behavior.
- Lease expiry and fallback.
- DHT22 failed-reading frequency.

## 20. Proposed Future Folder Structure

```text
clamee/
  app/
    api/
    dashboard/
  src/
    ingest/
    forecasting/
    sampling/
    anomaly/
    archiving/
    retraining/
  firmware/
    clamee_weather_station/
  experiments/
    forecasting/
    sampling/
  data/
    raw/        # ignored
    archive/    # ignored
  models/
    approved/   # ignored until release
    candidates/ # ignored
  ops/
    logs/
    backups/
    health/
  tests/
    python/
    firmware/
  docs/
  scripts/
  pyproject.toml
  requirements.lock
```

Keep root scripts for V1 compatibility only; migrate behind the existing modules when stable.

## 21. V2 Implementation Roadmap

### Phase 0 — Environment and safety

1. Select Python 3.11 or 3.12 and establish a fresh virtual environment.
2. Install a pinned TensorFlow/Django-compatible set.
3. Set firmware adaptive control false until physical approval.
4. Run unit, Django, model-load and notebook smoke tests.

**Exit criterion:** clean fresh environment passes 81 tests, Django check, model load and dashboard API.

### Phase 1 — Reliability

1. Add worker readiness and heartbeat status.
2. Repair stale cache/forecast behavior.
3. Add archive backup and restore test automation.
4. Define SQLite retention only after backup verification.

**Exit criterion:** `system_health.py --watch 75` passes without duplicate workers.

### Phase 2 — Evidence

1. Add prospective live matched-origin forecast ledger.
2. Compare Persistence, moving mean, exponential smoothing and Ridge.
3. Compare threshold and fixed physical sampling policies.
4. Record equal-duration hardware trials.

**Exit criterion:** no model or battery claim without fresh evidence.

### Phase 3 — Architecture and professionalism

1. CI for tests, syntax, Django, notebook parse and release checks.
2. Artifact manifest and human approval record.
3. Worker and dashboard operational status.
4. Consolidate legacy modules and routes.

**Exit criterion:** reproducible V2 local run and rollback procedure.

### Phase 4 — Optional advanced experiments

1. XGBoost/LightGBM.
2. Uncertainty.
3. DLinear/TCN only if justified.
4. Multi-device scaling only after real demand.

## 22. Testing and Rollback Strategy

### Testing

- Unit suite.
- Fresh-environment install and `pip check`.
- Django `check` and API smoke tests.
- TensorFlow/Keras load test.
- Notebook execution smoke test.
- SQLite integrity and backup restore.
- Firebase read-only and denied-write tests.
- C++ lease host test.
- 75-second integrated health with no worker duplication.
- Physical fixed/threshold/Q sampling trials.
- Human model-policy approval test.

### Rollback

- Keep current source and model files unchanged until approval.
- Restore only the last approved policy and artifact bundle.
- Keep Firebase control and history write gates disabled.
- Restore Firebase rules from a versioned ruleset.
- Restore firmware to fixed 2-second known-good binary.
- Restore SQLite archive from verified backup.
- Never promote a candidate automatically.

## 23. Verification Status of User-Requested Items

| Requested verification | Status |
|---|---|
| Complete repository inspection | COMPLETE for meaningful files; private/reference/credential values not printed |
| Inventory | COMPLETE in this report |
| Architecture trace | COMPLETE |
| Git status/branch | COMPLETE |
| Python environment | COMPLETE with warning |
| Dependency conflicts | PASS for active environment |
| Unit suite | PASS |
| `run_clamee.py --dry-run` | PASS |
| Full integrated system | NOT COMPLETED safely; health snapshot was stale |
| Firebase read-only | PASS |
| Live cache/forecast | FAIL or stale |
| Django | FAIL due missing package |
| Dashboard endpoint | FAIL because server not running |
| Notebook validity | PASS parsing |
| Model loading | FAIL due missing TensorFlow |
| SQLite integrity | PASS |
| Hardware | NOT TESTED |
| External weather/paid hosting recommendations | NOT USED |

## Final Conclusion

The most valuable V2 work is to preserve Clamee’s simple local architecture while repairing environment reproducibility, live health, backup/recovery evidence and model/policy governance. The project should not migrate frameworks or add advanced infrastructure before persistence/Ridge baselines and fixed/threshold sampling have fresh live evidence.
