"""Reference-style Q-learning: (quality, interval) state; faster/same/slower actions.
Offline training and test on your CSVs, followed by an optional live recommendation.
"""
import argparse
import json
import numpy as np
import pandas as pd
from src.data import load_data, clean_records, regularize, split_grid
from src.settings import OUTPUTS, STEP_SECONDS, SEED

INTERVALS = np.array([1, 2, 4])  # 2, 4, 8 seconds; not reference's sub-second rates
ACTIONS = ["faster", "same", "slower"]
THRESHOLD = .2  # reference-style combined change threshold; review in real trials

def quality(previous, current):
    """Map the absolute change between readings to a poor, acceptable or slow-change state."""
    error = float(np.abs(current-previous).sum())
    return 0 if error > THRESHOLD else 1 if error >= THRESHOLD/2 else 2

def next_interval(interval_index, action):
    """Move one step along the configured faster, same or slower action range."""
    return int(np.clip(interval_index + action - 1, 0, len(INTERVALS)-1))

def reward(quality_state, interval_index):
    """Combine state quality with the simulated interval length for offline Q-learning."""
    # Reference: penalty for poor quality; reward longer intervals at acceptable quality.
    return [-1, 1.5, 1][quality_state] * int(INTERVALS[interval_index])

def simulate(values, q, training, rng, fixed=False):
    """Run a chronological offline simulation and return reward and held-error metrics."""
    total, samples, loss_t, loss_h, points = 0., 0, 0., 0., 0
    i, interval = 1, 0
    previous = values[0]
    while i+int(INTERVALS[-1]) < len(values):
        if not np.isfinite(values[i-1:i+int(INTERVALS[-1])+1]).all():
            i += 1
            previous = values[i-1]
            interval = 0
            continue
        current = values[i]
        state = quality(previous, current)
        action = 1 if fixed else (int(rng.integers(3)) if training and rng.random()<.2 else int(q[state, interval].argmax()))
        new_interval = next_interval(interval, action)
        step = int(INTERVALS[new_interval])
        future = values[i+step]  # available only AFTER selecting action
        next_quality = quality(current, future)
        r = reward(next_quality, new_interval)
        if training:
            q[state, interval, action] += .9*(r+.3*q[next_quality, new_interval].max()-q[state, interval, action])
        error = abs(values[i+1:i+step+1]-current)
        total += r
        samples += 1
        loss_t += error[:, 0].sum()
        loss_h += error[:, 1].sum()
        points += step
        previous, interval = current, new_interval
        i += step
    return {"reward": total, "sample_decisions": samples, "covered_grid_steps": points,
            "samples_avoided_proxy_pct": (100*(1-samples/points) if points else None),
            "held_temperature_mae": float(loss_t/points) if points else None,
            "held_humidity_mae": float(loss_h/points) if points else None}

def train_policy():
    """Train the Q-table on the local chronological training split and evaluate it offline."""
    datasets = load_data()
    clean = clean_records(pd.concat(datasets.values(), ignore_index=True))
    splits = split_grid(regularize(clean))
    train = splits["train"][["temperature", "humidity"]].where(splits["train"].observed, np.nan).to_numpy()
    test = splits["test"][["temperature", "humidity"]].where(splits["test"].observed, np.nan).to_numpy()
    rng = np.random.default_rng(SEED)
    q = np.zeros((3,3,3))
    for _ in range(3):
        simulate(train[-150000:], q, True, rng)
    result = {"q_table": q.tolist(), "quality_states": ["poor","acceptable","more frequent than needed"],
              "actions": ACTIONS, "intervals_seconds": (INTERVALS*STEP_SECONDS).tolist(),
              "test_adaptive": simulate(test, q.copy(), False, rng),
              "test_fixed_2_seconds": simulate(test, q.copy(), False, rng, fixed=True),
              "note": "Offline simulation; sample reduction is an energy proxy, not battery measurement."}
    OUTPUTS.mkdir(exist_ok=True)
    (OUTPUTS / "sampling_policy.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    return result

def recommend(publish=False):
    """Recommend an interval from the latest valid readings, optionally publishing a lease."""
    from data_bridge import fetch_recent, publish_control
    from time import time
    policy = json.loads((OUTPUTS / "sampling_policy.json").read_text())
    recent = clean_records(fetch_recent(30))
    if len(recent) < 2:
        raise ValueError("Not enough valid sensor readings.")
    if (pd.Timestamp.now(tz="UTC")-recent.timestamp.iloc[-1]).total_seconds()>20:
        raise ValueError("Sensor readings are stale.")
    last = recent[["temperature", "humidity"]].tail(2).to_numpy()
    gap = recent.timestamp.diff().dt.total_seconds().iloc[-1]
    interval_index = int(np.argmin(abs(INTERVALS*STEP_SECONDS-gap)))
    state = quality(last[0], last[1])
    action = int(np.argmax(policy["q_table"][state][interval_index]))
    seconds = policy["intervals_seconds"][next_interval(interval_index,action)]
    print("Recommended interval:", seconds, "seconds")
    if publish:
        publish_control(seconds, int(time()*1000)+60_000)
        print("Temporary 60-second command published to dedicated control node.")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["train","recommend"])
    p.add_argument("--publish", action="store_true")
    args = p.parse_args()
    if args.action == "train":
        if args.publish: p.error("--publish is only for recommend")
        train_policy()
    else:
        recommend(args.publish)
