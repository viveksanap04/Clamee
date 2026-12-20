# Modeling and evaluation

[Back to README](../README.md)

## Workflow

All commands run from the repository root in the activated Conda environment. Original data lives in `dataset/`; raw files must not be overwritten.

| Order | Notebook or script | Purpose |
|---|---|---|
| 1 | `Weather_Forecasting.ipynb` or `iot_forecasting_training.py` | Data understanding, cleaning, EDA, chronological training, evaluation |
| 2 | `notebooks/Sampling_Interval_Experiment.ipynb` | 4-second experiment |
| 3 | `notebooks/Sampling_8sec_Experiment.ipynb` | 8-second experiment |
| 4 | `notebooks/Intelligent_Model_Selection.ipynb` | Select among compatible models using validation |
| 5 | `reinforcement_learning/IOT_RL.ipynb` or `python -m reinforcement_learning.RL train` | Train offline sampling policy |
| 6 | `notebooks/Forecasting_Accuracy_Optimization.ipynb` | Ridge residual challenger experiment |
| 7 | `python sensor_anomaly.py train` | Calibrate anomaly thresholds |

For a new installation, run the notebooks in order, selecting the correct Conda kernel. The baseline CLI alternative is:

```powershell
python iot_forecasting_training.py
python -m reinforcement_learning.RL train
python sensor_anomaly.py train
```

The CLI does not replace the interval/model-selection notebooks. Before starting live services, ensure `outputs/model_selection/selection_policy.json`, `outputs/sampling_policy.json` and (for alerts) `outputs/anomaly/thresholds.json` exist from a compatible run. Use only trusted local Keras/joblib artifacts generated from your own data.

## Forecasting methodology

The original analysis reported 1,063,548 valid unique readings after removing overlap and invalid observations. Separate stacked LSTMs use 60 historical buckets and 30 output buckets at 2 seconds, corresponding to 120 seconds of context and a 60-second forecast. Chronological 70/15/15 splitting, training-only scaling, observed target labels and causal short-gap handling reduce leakage. Long gaps are not treated as uninterrupted data.

Persistence is the mandatory baseline. Separate 2/4/8-second experiments and common 56-second comparisons distinguish cadence from forecast horizon. The 4/8-second historical datasets were simulated by downsampling, not evidence of a successful physical adaptive-control trial. The original held-out 60-second results are in the [master README](../README.md).

The residual optimization uses Ridge alpha 10 and a greater-than-1% average validation-MAE improvement gate over persistence. One documented offline run used 10,197 train, 2,281 validation and 4,959 test common origins. Persistence was selected for all six target/cadence combinations; no improvement at 56 seconds was established. The test set had been examined in earlier experiments, so obtain a fresh prospective holdout before claiming a gain.

Live evaluation uses a forecast ledger; compare identical targets, horizons and common issued origins. Matched counts indicate coverage, not accuracy. Do not use predictions issued after the target to score performance.

## Adaptive sampling

Q-learning evaluates quality states and actions (faster/same/slower) for 2, 4 and 8 seconds. The simulated sample-reduction proxy was approximately 74.51% in a previously reported experiment, with higher held-value errors than fixed-rate sampling. This is not a measured energy saving; compare equal-duration trials and measure current before making battery claims.

The output recommendation is not proof that firmware applied it. Confirm actual timestamps and lease expiry using the [operations guide](OPERATIONS.md). Do not serve a model trained at an incompatible interval.

## Candidate retraining

```powershell
python data_archiver.py --status
python auto_retrain.py
```

Use a read-only SQLite snapshot and records after the original CSV cutoff (documented as 2026-12-16 17:06:32 UTC, excluding its two-second bucket). The default lookback is up to 30 days; `--lookback-days` can shorten it. The pipeline preserves chronological train/validation/test windows and reserves subsequent test buckets after the previous run's test cutoff. It requires at least 200 train, 50 validation and 50 test common origins, using 64-second thinning. Unsuitable data skips training.

The six Ridge residual candidates are written to versioned directories under `outputs/retraining/runs/` with candidate policy, metrics and report. Keep run reports for future disjoint testing. The existing live engine supports persistence and LSTM, not automatic Ridge promotion. This process does not retrain LSTMs or alter deployed policy. Fixed 2-second acquisition assumptions must be revisited before relying on mixed-cadence data.

## Anomaly calibration

Train using valid historical training pairs only; 99.9th-percentile absolute changes with a 0.1-unit floor. Historical thresholds reported:

| Interval | Temperature (°C) | Humidity (percentage points) |
|---|---:|---:|
| 2 s | 0.1 | 0.3 |
| 4 s | 0.1 | 0.6 |
| 8 s | 0.1 | 1.1 |

The 4/8-second thresholds use simulated intervals; runtime uses raw cached readings. Jitter, legitimate environmental changes and unobserved conditions may cause flags. There are no labeled anomalies, so flag frequency is not classification accuracy. No automatic rejection, hardware control or deletion is based on flags.

## Reference and scope

The reference implementation provided the recurrent forecasting and Q-learning concepts. Clamee replaces the source data and weights with own-data training, replaces MQTT/InfluxDB transport with Firebase and a local archive, retains independent validation and train-only scaling, and adds local forecasting evaluation, adaptive cadence tests, alerts and candidate retraining. The original dashboard assets and pretrained weights are not needed. See the master README for credit; keep the original detailed reference map privately for provenance and confirm licensing before publication.
