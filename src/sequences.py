"""Leakage-safe scaling and multi-step sequence creation."""
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from sklearn.preprocessing import MinMaxScaler
from .settings import TARGETS, PAST_WINDOW, FORECAST_WINDOW, TRAIN_STRIDE, EVAL_STRIDE

def fit_scaler(train, target):
    # Fit only observed training readings, not validation or test.
    values = train.loc[train.observed, [target]].to_numpy()
    return MinMaxScaler().fit(values)

def make_sequences(grid, target, scaler, stride):
    values = scaler.transform(grid[[target]].to_numpy()).ravel()
    width = PAST_WINDOW + FORECAST_WINDOW
    if len(values) < width:
        raise ValueError("Not enough grid readings for input + forecast windows.")
    # View, not an enormous copied array. Only copy eligible windows.
    windows = sliding_window_view(values, width)
    observed = sliding_window_view(grid.observed.to_numpy(dtype=bool), width)
    # Short input gaps can be filled; targets must all be actual readings.
    # Require each window to end its history at an observed bucket too.
    valid = np.isfinite(windows).all(axis=1) & observed[:, PAST_WINDOW-1:].all(axis=1)
    positions = np.flatnonzero(valid)
    # Greedy thinning preserves temporal ordering, even after long gaps.
    selected = []
    last = -stride
    for pos in positions:
        if pos-last >= stride:
            selected.append(pos)
            last = pos
    positions = np.asarray(selected, dtype=int)
    if not len(positions):
        raise ValueError(f"No eligible {target} windows: check interval/gaps.")
    x = windows[positions, :PAST_WINDOW].astype("float32")[..., None]
    y = windows[positions, PAST_WINDOW:].astype("float32")
    return x, y, grid.index[positions + PAST_WINDOW-1]

def prepare_target(splits, target):
    scaler = fit_scaler(splits["train"], target)
    sequences = {}
    for name, grid in splits.items():
        stride = TRAIN_STRIDE if name == "train" else EVAL_STRIDE
        sequences[name] = make_sequences(grid, target, scaler, stride)
    return scaler, sequences

def inverse_scale(scaler, values):
    array = np.asarray(values)
    return scaler.inverse_transform(array.reshape(-1, 1)).reshape(array.shape)
