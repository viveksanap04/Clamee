"""Validation-only selection of a compatible LSTM or persistence.
Offline experiment helpers; this module does not read or write Firebase.
"""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

TARGETS = ("temperature", "humidity")
CONFIG = {2: (60, 30), 4: (30, 15), 8: (15, 8)}
HORIZONS = (8, 16, 24, 32, 40, 48, 56)


def matched_windows(part2):
    """Same eligibility as the 8s experiment; no windows cross split boundaries."""
    parts = {2: part2}
    for step in (4, 8):
        part = part2.loc[part2.index == part2.index.floor(f"{step}s")].copy()
        part.loc[~part.observed, list(TARGETS)] = np.nan
        parts[step] = part
    eligible = {}
    for step, part in parts.items():
        past, future = CONFIG[step]
        width = past + future
        if len(part) < width:
            raise ValueError(f"Insufficient {step}s rows in this split")
        if not part.index.to_series().diff().dropna().eq(pd.Timedelta(seconds=step)).all():
            raise ValueError("Expected a regular UTC grid")
        finite = np.isfinite(part[list(TARGETS)]).all(axis=1).to_numpy()
        observed = part.observed.to_numpy(dtype=bool)
        if step == 2:
            eligible[step] = sliding_window_view(finite, width).all(axis=1)
            eligible[step] &= sliding_window_view(observed, width)[:, past-1:].all(axis=1)
        else:
            eligible[step] = sliding_window_view(finite & observed, width).all(axis=1)
    starts8 = np.flatnonzero(eligible[8])
    origins = parts[8].index[starts8 + CONFIG[8][0] - 1]
    keep = np.ones(len(origins), dtype=bool)
    for step in (2, 4):
        loc = parts[step].index.get_indexer(origins)
        starts = loc - CONFIG[step][0] + 1
        good = (loc >= 0) & (starts >= 0) & (starts < len(eligible[step]))
        good[good] = eligible[step][starts[good]]
        keep &= good
    selected = []
    last = -8
    for pos in starts8[keep]:
        if pos - last >= 8:  # same 64-second thinning as previous experiment
            selected.append(pos)
            last = pos
    if not selected:
        raise ValueError("No common forecast origins")
    origins = parts[8].index[np.asarray(selected) + CONFIG[8][0] - 1]
    starts = {step: part.index.get_indexer(origins) - CONFIG[step][0] + 1
              for step, part in parts.items()}
    return parts, starts, origins


def load_candidates(root):
    """Load existing trained models; never fit scalers or train models here."""
    import tensorflow as tf
    import joblib
    from .model import load_models
    models = {2: load_models()}
    for step in (4, 8):
        folder = Path(root) / "models" / f"sampling_{step}sec"
        meta = json.loads((folder / "metadata.json").read_text())
        past, future = CONFIG[step]
        assert (meta["step_seconds"], meta["past_window"], meta["forecast_window"]) == (step, past, future)
        assert meta["sampling_phase"] == f"UTC epoch multiple of {step}s"
        models[step] = {target: (tf.keras.models.load_model(folder / f"model_{target}.keras", compile=False),
                                 joblib.load(folder / f"scaler_{target}.joblib")) for target in TARGETS}
    for step, candidates in models.items():
        for model, scaler in candidates.values():
            assert tuple(model.input_shape[-2:]) == (CONFIG[step][0], 1)
            assert model.output_shape[-1] == CONFIG[step][1]
            assert scaler.n_features_in_ == 1
    return models


def predict_candidates(matched, models):
    """Return long-form predictions in physical units at common origins/horizons."""
    parts, starts, origins = matched
    frames = []
    for target in TARGETS:
        actual_ref = None
        for step, part in parts.items():
            past, future = CONFIG[step]
            windows = sliding_window_view(part[target].to_numpy(), past + future)[starts[step]]
            cols = np.asarray(HORIZONS) // step - 1
            actual = windows[:, past:][:, cols]
            if actual_ref is None:
                actual_ref = actual
            elif not np.allclose(actual, actual_ref, atol=1e-6):
                raise ValueError("Actual observations do not align")
            model, scaler = models[step][target]
            x = scaler.transform(windows[:, :past].reshape(-1, 1)).reshape(-1, past, 1).astype("float32")
            scaled = np.asarray(model.predict(x, verbose=0))
            if scaled.shape != (len(origins), future) or not np.isfinite(scaled).all():
                raise ValueError("Unexpected model predictions")
            predicted = scaler.inverse_transform(scaled.reshape(-1, 1)).reshape(scaled.shape)[:, cols]
            baseline = np.repeat(windows[:, past-1:past], len(HORIZONS), axis=1)
            for name, estimate in [(f"LSTM {step}s", predicted), ("Persistence", baseline)]:
                frames.append(pd.DataFrame({"origin": origins.repeat(len(HORIZONS)), "target": target,
                    "step_seconds": step, "seconds_ahead": np.tile(HORIZONS, len(origins)),
                    "model": name, "actual": actual.ravel(), "prediction": estimate.ravel()}))
    return pd.concat(frames, ignore_index=True)


def score_predictions(predictions):
    data = predictions.copy()
    error = data.prediction - data.actual
    data["abs_error"] = error.abs()
    data["sq_error"] = error.pow(2)
    metrics = data.groupby(["target", "step_seconds", "model", "seconds_ahead"], as_index=False).agg(
        MAE=("abs_error", "mean"), MSE=("sq_error", "mean"), matched_origins=("origin", "size"))
    metrics["RMSE"] = np.sqrt(metrics.pop("MSE"))
    return metrics


def fit_policy(validation_metrics):
    """Pick one model per target and actual interval by mean validation MAE.
    Each common horizon has equal weight; ties favor persistence.
    Never pass test metrics to this function.
    """
    rules = []
    for target in TARGETS:
        for step in CONFIG:
            subset = validation_metrics.loc[(validation_metrics.target == target) &
                                            (validation_metrics.step_seconds == step)]
            names = ["Persistence", f"LSTM {step}s"]
            for name in names:
                rows = subset.loc[subset.model == name]
                if sorted(rows.seconds_ahead.tolist()) != list(HORIZONS) or not np.isfinite(rows.MAE).all():
                    raise ValueError("Missing or invalid validation scores")
            scores = subset.groupby("model").MAE.mean()
            chosen = min(names, key=lambda name: (float(scores[name]), names.index(name)))
            rules.append({"target": target, "step_seconds": step, "selected_model": chosen,
                          "validation_mae": float(scores[chosen]),
                          "persistence_validation_mae": float(scores["Persistence"])})
    return {"schema_version": 1, "selection_split": "validation", "horizons_seconds": list(HORIZONS),
            "selection_metric": "mean MAE across common horizons", "rules": rules,
            "deployment_status": "experimental_only"}


def choose_model(policy, target, step_seconds, lstm_ready=True):
    """Choose only a compatible model. Persistence needs a valid latest observation.
    Caller must separately check freshness, cadence and input window eligibility.
    """
    if target not in TARGETS:
        raise ValueError("Unknown target")
    for rule in policy["rules"]:
        if rule["target"] == target and rule["step_seconds"] == step_seconds:
            name = rule["selected_model"]
            if lstm_ready and name == f"LSTM {step_seconds}s" and step_seconds in CONFIG:
                return name
    return "Persistence"


def apply_policy(predictions, policy):
    """Evaluate the already frozen policy, without fitting on this split."""
    frames = []
    for target in TARGETS:
        for step in CONFIG:
            chosen = choose_model(policy, target, step)
            rows = predictions.loc[(predictions.target == target) & (predictions.step_seconds == step) &
                                   (predictions.model == chosen)].copy()
            if rows.empty:
                raise ValueError("Missing selected model predictions")
            rows["selected_model"] = chosen
            rows["model"] = "Selected policy"
            frames.append(rows)
    return pd.concat(frames, ignore_index=True)
