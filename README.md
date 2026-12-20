# Clamee

**Intelligent IoT temperature and humidity forecasting with adaptive sampling**

Clamee is a local-first IoT and machine learning system for monitoring and predicting conditions at an ESP32/DHT22 sensor. It combines real-time Firebase ingestion, short-horizon forecasting, adaptive sampling recommendations, historical archiving, candidate retraining, anomaly detection and a Django dashboard. All models and experiments use the owner's own sensor data, not external weather forecasts.

**Release:** V1 local prototype — release verification in progress. Cloud hosting is deferred.

## Architecture

```mermaid
flowchart TD
    S[ESP32 + DHT22] --> F[(Firebase RTDB)]
    F --> I[Bounded ingestion and cache]
    F --> A[(SQLite raw archive)]
    I --> P[Adaptive forecasting]
    I --> N[Anomaly detection]
    P --> L[(Forecast evaluation ledger)]
    N --> H[Alert center]
    A --> R[Offline candidate retraining]
    R --> M[Versioned candidate artifacts]
    P --> D[Django dashboard]
    H --> D
    A --> D
    P --> C[Sampling recommendation]
    C -. Explicit opt-in lease .-> F
    F -. Device reads lease .-> S
```

| Layer | Technology |
|---|---|
| Embedded | ESP32, DHT22, Arduino C++ |
| Data transport | Firebase Realtime Database |
| Data science | Python, NumPy, pandas, Jupyter |
| Forecasting | Persistence, Ridge experiments, TensorFlow/Keras LSTM |
| Sampling | Offline Q-learning; optional time-limited control |
| Storage | SQLite, CSV, JSON, local model artifacts |
| Application | Django, HTML, CSS, JavaScript |
| Operations | Process launcher, alerts, health checks, unittest |

## Historical forecasting results

Held-out 60-second prediction errors from the original sensor experiments:

| Target | Model | MAE | RMSE |
|---|---|---:|---:|
| Temperature (°C) | Persistence | 0.033164 | 0.060544 |
| Temperature (°C) | LSTM | 0.061816 | 0.077615 |
| Humidity (%RH percentage points) | Persistence | 0.241225 | 0.371514 |
| Humidity (%RH percentage points) | LSTM | 1.198461 | 1.503352 |

Persistence outperformed the LSTM on both targets. Model selection is evidence-driven; deep learning is not automatically selected. These are historical sensor-specific errors, not city-level weather accuracy or prospective guarantees. See [Modeling and evaluation](docs/MODELING.md) for methodology and limitations.

## Getting started

Use Windows PowerShell with Anaconda or an equivalent Python 3.11 environment. Commands are run from the repository root.

### 1. Environment

Existing users:

```powershell
conda activate ai_env
python -m pip check
python -m unittest discover -s tests -v
```

New installations: first verify that the release includes the validated `Requirements-V1.txt`. The historical `requirements.txt` contains older constraints that may not reproduce the existing environment.

```powershell
conda create -n clamee_v1 python=3.11 -y
conda activate clamee_v1
python -m pip install -r Requirements-V1.txt
python -m pip check
python -m unittest discover -s tests -v
```

If the pinned file is not yet available/verified, the maintainer should complete the environment procedure in [Release checklist](docs/RELEASE.md) first.

### 2. Data and local artifacts

Place the three authorized CSV exports in `dataset/` using the filenames in [Dataset specification](dataset/README.md). Raw datasets, private credentials, trained artifacts and generated outputs are excluded from the public source release by default.

Run the master `Weather_Forecasting.ipynb` or the training CLI (not both unnecessarily). Follow the exact experiment order in [Modeling and evaluation](docs/MODELING.md) to regenerate the sampling and model-selection policies required at runtime. A fresh clone without datasets and policies cannot immediately perform the live pipeline.

### 3. Firebase and hardware

Create a local `.env` from `.env.example` if no existing file is present. Set the actual RTDB URL and authorized service-account file. Keep sampling control and forecast writes off initially.

Set up the ESP32 with the local `secrets.h` and sketch in `esp32_weather_station/Clamee_Adaptive/`. Follow [Operations guide](docs/OPERATIONS.md) for secure configuration and hardware setup. Never commit credentials or publish private data.

### 4. Run Clamee

Stop previously launched copies of workers. Verify the connection, then start the launcher:

```powershell
python data_bridge.py
python run_clamee.py --dry-run
python run_clamee.py
```

After calibration and route registration, start alerts in another activated terminal:

```powershell
python alert_monitor.py --loop --detect
```

| Local page | URL |
|---|---|
| Adaptive dashboard | http://127.0.0.1:8000/adaptive/ |
| Alert center | http://127.0.0.1:8000/alerts/ |
| Legacy dashboard | http://127.0.0.1:8000/ |

Check integrated health in a third terminal:

```powershell
python system_health.py --watch 75
```

The launcher is local-only; Ctrl+C stops its workers. Adaptive hardware writes and history deletion are not enabled by default. For troubleshooting, backups, retrieval and control, use the operations guide.

## Repository structure

```text
Clamee/
├── dataset/                  # data specification; private CSVs/archive
├── docs/                     # operations, modeling, release
├── esp32_weather_station/    # firmware and lease logic
├── notebooks/                # sampling and forecasting experiments
├── reinforcement_learning/  # Q-learning
├── src/                      # reusable processing and model modules
├── tests/                    # unit and firmware host tests
├── weather_station_gui/      # Django application
├── models/                   # generated locally
├── outputs/                  # generated locally
├── Weather_Forecasting.ipynb
├── run_clamee.py
├── data_bridge.py
├── adaptive_forecasting.py
├── data_archiver.py
├── history_cleanup.py
├── auto_retrain.py
├── sensor_anomaly.py
├── alert_monitor.py
├── sampling_controller.py
├── system_health.py
├── release_checks.py
├── requirements.txt
├── .env.example
└── README.md
```

## Documentation

- [Operations guide](docs/OPERATIONS.md) — configuration, live workers, hardware control, archives and alerts.
- [Modeling and evaluation](docs/MODELING.md) — training, experiment design, results, anomaly calibration and candidate retraining.
- [Release checklist](docs/RELEASE.md) — local verification, dependency reproducibility, GitHub security and versioning.
- [Dataset specification](dataset/README.md) — schema and required input filenames.

## Limitations and attribution

A previous local 75-second health check passed ingestion, forecasting, ledger, archive and dashboard checks. Physical adaptive cadence, backup completeness/recovery, fresh environment installation and publication remain separate verification gates. No production uptime or battery saving is claimed. The firmware uses a legacy Firebase client; the supported-client/scoped-auth migration is planned for V2.

The project builds on the Energy-efficient Weather Station reference project by Andrea Policarpi and Nicola Amoriello, adapted with the owner's own data and independently developed extensions. Verify the original license and attribution requirements before public publication; the reference archive and its trained artifacts are not distributed here.
