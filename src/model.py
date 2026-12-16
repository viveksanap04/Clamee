"""The reference project's separate 64/32/32 LSTM architecture."""
import json
import joblib
import numpy as np
import pandas as pd
from .settings import MODELS, OUTPUTS, TARGETS, PAST_WINDOW, FORECAST_WINDOW, STEP_SECONDS, FILL_LIMIT, EPOCHS, BATCH_SIZE, SEED
from .sequences import inverse_scale

def build_model():
    import tensorflow as tf
    tf.keras.utils.set_random_seed(SEED)
    model = tf.keras.Sequential([
        tf.keras.Input(shape=(PAST_WINDOW, 1)),
        tf.keras.layers.LSTM(64, return_sequences=True),
        tf.keras.layers.Dropout(0.2),
        tf.keras.layers.LSTM(32, return_sequences=True),
        tf.keras.layers.Dropout(0.2),
        tf.keras.layers.LSTM(32),
        tf.keras.layers.Dropout(0.2),
        tf.keras.layers.Dense(FORECAST_WINDOW),
    ])
    model.compile(optimizer="adam", loss="mse")
    return model

def train_target(target, scaler, sequences, epochs=EPOCHS):
    import tensorflow as tf
    MODELS.mkdir(exist_ok=True)
    OUTPUTS.mkdir(exist_ok=True)
    x_train, y_train, _ = sequences["train"]
    x_val, y_val, _ = sequences["validation"]
    model = build_model()
    callbacks = [
        tf.keras.callbacks.EarlyStopping(monitor="val_loss", patience=2, restore_best_weights=True),
        tf.keras.callbacks.ReduceLROnPlateau(monitor="val_loss", patience=3, factor=.1, min_lr=1e-10),
    ]
    history = model.fit(x_train, y_train, validation_data=(x_val, y_val),
                        epochs=epochs, batch_size=BATCH_SIZE, shuffle=False, callbacks=callbacks)
    model.save(MODELS / f"model_{target}.keras")
    joblib.dump(scaler, MODELS / f"scaler_{target}.joblib")
    pd.DataFrame(history.history).to_csv(OUTPUTS / f"loss_{target}.csv", index=False)
    return model, history

def evaluate_target(target, model, scaler, sequences):
    x, y, origins = sequences["test"]
    actual = inverse_scale(scaler, y)
    predicted = inverse_scale(scaler, model.predict(x, verbose=0))
    baseline = inverse_scale(scaler, np.repeat(x[:, -1, 0:1], FORECAST_WINDOW, axis=1))
    rows = []
    for name, estimate in [("LSTM", predicted), ("Persistence", baseline)]:
        for step in range(FORECAST_WINDOW):
            error = estimate[:, step] - actual[:, step]
            rows.append({"target": target, "model": name, "step": step+1,
                         "seconds_ahead": (step+1)*STEP_SECONDS, "MAE": float(np.mean(abs(error))),
                         "RMSE": float(np.sqrt(np.mean(error**2)))})
    result = pd.DataFrame(rows)
    result.to_csv(OUTPUTS / f"metrics_{target}.csv", index=False)
    pd.DataFrame({"origin": origins, "actual": actual[:, -1], "lstm": predicted[:, -1],
                  "persistence": baseline[:, -1]}).to_csv(OUTPUTS / f"predictions_{target}.csv", index=False)
    return result

def save_metadata():
    metadata = {"targets": TARGETS, "step_seconds": STEP_SECONDS, "past_window": PAST_WINDOW,
                "forecast_window": FORECAST_WINDOW, "fill_limit": FILL_LIMIT}
    (MODELS / "metadata.json").write_text(json.dumps(metadata, indent=2))

def load_models():
    import tensorflow as tf
    expected = {"targets": TARGETS, "step_seconds": STEP_SECONDS, "past_window": PAST_WINDOW,
                "forecast_window": FORECAST_WINDOW, "fill_limit": FILL_LIMIT}
    if not (MODELS / "metadata.json").exists():
        raise FileNotFoundError("Train both models first (iot_forecasting_training.py).")
    if json.loads((MODELS / "metadata.json").read_text()) != expected:
        raise ValueError("Model metadata does not match preprocessing. Retrain.")
    return {t: (tf.keras.models.load_model(MODELS / f"model_{t}.keras", compile=False),
                joblib.load(MODELS / f"scaler_{t}.joblib")) for t in TARGETS}
