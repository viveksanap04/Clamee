"""Offline short-horizon candidates. No Firebase or deployment side effects."""
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge
from .model_selector import CONFIG, TARGETS, HORIZONS, score_predictions

CANDIDATES = ('Persistence', 'Recent mean', 'Ridge residual')


def features(history, step):
    """Only observations up to and including the forecast origin."""
    h = np.asarray(history, dtype=float)
    if step not in CONFIG or h.ndim != 2 or h.shape[1] != CONFIG[step][0] or not np.isfinite(h).all():
        raise ValueError('Expected finite compatible history')
    last = h[:, -1]
    cols = [last]
    for seconds in (8, 24, 56):
        n = seconds // step
        window = h[:, -n-1:]
        cols.extend([last - h[:, -n-1], window.mean(axis=1)-last, window.std(axis=1)])
    return np.column_stack(cols)


def examples(matched, target, step):
    parts, starts, origins = matched
    past, future = CONFIG[step]
    w = sliding_window_view(parts[step][target].to_numpy(dtype=float), past+future)[starts[step]]
    return w[:, :past], w[:, past:][:, np.asarray(HORIZONS)//step-1], origins


def fit_models(train):
    models = {}
    for step in CONFIG:
        for target in TARGETS:
            h, y, _ = examples(train, target, step)
            model = make_pipeline(StandardScaler(), Ridge(alpha=10.0))
            model.fit(features(h, step), y-h[:, -1:])
            models[(step, target)] = model
    return models


def predict_all(history, step, model):
    h = np.asarray(history, dtype=float)
    x = features(h, step)
    last = h[:, -1:]
    mean = h[:, -(16//step+1):].mean(axis=1, keepdims=True)
    return {CANDIDATES[0]: np.repeat(last, len(HORIZONS), axis=1),
            CANDIDATES[1]: np.repeat(mean, len(HORIZONS), axis=1),
            CANDIDATES[2]: last + model.predict(x)}


def predictions(matched, models):
    frames = []
    for step in CONFIG:
        for target in TARGETS:
            h, actual, origins = examples(matched, target, step)
            for name, pred in predict_all(h, step, models[(step,target)]).items():
                # Same physical bounds for all candidates; persistence is already valid.
                pred = np.clip(pred, *({'temperature':(-40,80),'humidity':(0,100)}[target]))
                if pred.shape != actual.shape or not np.isfinite(pred).all():
                    raise ValueError('Invalid predictions')
                frames.append(pd.DataFrame(dict(origin=origins.repeat(len(HORIZONS)), target=target,
                    step_seconds=step, seconds_ahead=np.tile(HORIZONS,len(origins)), model=name,
                    actual=actual.ravel(), prediction=pred.ravel())))
    return pd.concat(frames,ignore_index=True)


def select_policy(validation_metrics, min_gain=0.01):
    if not 0 <= min_gain < 1:
        raise ValueError('Invalid gain threshold')
    rules=[]
    for step in CONFIG:
        for target in TARGETS:
            sub=validation_metrics.query('step_seconds == @step and target == @target')
            scores={}
            for name in CANDIDATES:
                rows=sub[sub.model==name]
                if sorted(rows.seconds_ahead.tolist())!=list(HORIZONS) or not np.isfinite(rows.MAE).all():
                    raise ValueError('Missing validation metrics')
                scores[name]=float(rows.MAE.mean())
            baseline=scores['Persistence']
            best=min(CANDIDATES,key=lambda n:(scores[n],CANDIDATES.index(n)))
            if baseline<=0 or scores[best] >= baseline*(1-min_gain):
                best='Persistence'
            rules.append(dict(target=target,step_seconds=step,selected_model=best,
                validation_mae=scores[best],persistence_validation_mae=baseline))
    return dict(schema_version=1,selection_split='validation',minimum_relative_gain=min_gain,
                horizons_seconds=list(HORIZONS),deployment_status='offline_only',rules=rules)


def selected_predictions(pred, policy):
    frames=[]
    for rule in policy['rules']:
        mask=(pred.target==rule['target']) & (pred.step_seconds==rule['step_seconds']) & (pred.model==rule['selected_model'])
        rows=pred.loc[mask].copy()
        if rows.empty: raise ValueError('Missing selected predictions')
        rows['selected_model']=rows.model
        rows['model']='Selected policy'
        frames.append(rows)
    return pd.concat(frames,ignore_index=True)
