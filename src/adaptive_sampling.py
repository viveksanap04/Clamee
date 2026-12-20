"""Read-only sampling recommendation and forecasting input checks."""
import numpy as np
import pandas as pd
from reinforcement_learning.RL import quality, next_interval
from src.model_selector import CONFIG, TARGETS


def observed_interval(clean):
    """Require the last five valid timestamp gaps to agree (within 0.5 s)."""
    gaps = clean.timestamp.drop_duplicates().sort_values().diff().dt.total_seconds().dropna().tail(5)
    if len(gaps) != 5:
        return None
    for step in CONFIG:
        if (abs(gaps - step) <= 0.5).all():
            return step
    return None


def recommend_interval(clean, step, policy):
    """Use the existing Q-table; never publish a control command."""
    if step not in CONFIG or len(clean) < 2:
        return None
    if policy['intervals_seconds'] != [2, 4, 8] or policy['actions'] != ['faster', 'same', 'slower']:
        raise ValueError('Unexpected sampling policy configuration')
    q = np.asarray(policy['q_table'], dtype=float)
    if q.shape != (3, 3, 3) or not np.isfinite(q).all():
        raise ValueError('Invalid Q-table')
    last = clean.drop_duplicates('timestamp', keep='last').loc[:, list(TARGETS)].tail(2).to_numpy()
    if len(last) < 2:
        return None
    index = policy['intervals_seconds'].index(step)
    action = int(q[quality(last[0], last[1]), index].argmax())
    return policy['intervals_seconds'][next_interval(index, action)]


def eligible_window(grid, step):
    """Match training grid phase; do not manufacture slow-rate observations."""
    if step not in CONFIG or grid.empty:
        return None
    past, _ = CONFIG[step]
    sampled = grid.loc[grid.index == grid.index.floor(f'{step}s')].tail(past)
    if len(sampled) != past or sampled.index[-1] != grid.index[-1]:
        return None
    if not sampled.index.to_series().diff().dropna().eq(pd.Timedelta(seconds=step)).all():
        return None
    if not np.isfinite(sampled[list(TARGETS)]).all().all() or not sampled.observed.iloc[-1]:
        return None
    if step != 2 and not sampled.observed.all():
        return None
    return sampled
