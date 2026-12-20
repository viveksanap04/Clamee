from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "dataset"
MODELS = ROOT / "models"
OUTPUTS = ROOT / "outputs"
FILES = ["1_day_dataset.csv", "7_days_dataset.csv", "20-25_days_dataset.csv"]
TARGETS = ["temperature", "humidity"]
TIMEZONE = "Asia/Kolkata"  # display only; timestamps are stored in UTC
STEP_SECONDS = 2
PAST_WINDOW = 60
FORECAST_WINDOW = 30
FILL_LIMIT = 1  # one missing 2-second input bucket, past-only
TRAIN_STRIDE = 30
EVAL_STRIDE = 30
EPOCHS = 10
BATCH_SIZE = 32
SEED = 42
