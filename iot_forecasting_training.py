"""CLI alternative to notebook Phases 2–7; run from project root."""
import argparse
import pandas as pd
from src.data import load_data, raw_summary, clean_records, regularize, split_grid
from src.sequences import prepare_target
from src.model import train_target, evaluate_target, save_metadata
from src.settings import OUTPUTS, MODELS, TARGETS, EPOCHS

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=EPOCHS)
    args = parser.parse_args()
    OUTPUTS.mkdir(exist_ok=True)
    MODELS.mkdir(exist_ok=True)
    (MODELS / "metadata.json").unlink(missing_ok=True)  # incomplete training must not deploy
    datasets = load_data()
    print(raw_summary(datasets).to_string(index=False))
    clean = clean_records(pd.concat(datasets.values(), ignore_index=True))
    grid = regularize(clean)
    splits = split_grid(grid)
    for target in TARGETS:
        scaler, sequences = prepare_target(splits, target)
        print(target, {name: len(seq[0]) for name, seq in sequences.items()})
        model, _ = train_target(target, scaler, sequences, args.epochs)
        print(evaluate_target(target, model, scaler, sequences).tail())
    save_metadata()
    print("Both models and scalers saved to models/")

if __name__ == "__main__":
    main()
