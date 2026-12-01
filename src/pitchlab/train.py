"""Train the models on every season, store the pitcher scores, and print the error next to the baseline's."""

import logging
import pandas as pd
import torch
from pitchlab.config import DB_PATH, SEASONS, DATA_DIR
from pitchlab.db import read_pitches, write_table
from pitchlab.features import add_arm_side_break, add_location
from pitchlab.model import PITCH, baseline_average, fit_ensemble, predict_ensemble, weighted_rmse
from pitchlab.score import center_by_season, pitcher_scores

MODELS_DIR = DATA_DIR / "models"

def load_pitches() -> pd.DataFrame:
    """Read every stored pitch from every season and add the arm-side break, location, and count columns."""

    frames = [read_pitches(DB_PATH, season) for season in SEASONS]
    pitches = pd.concat(frames, ignore_index = True)

    return add_location(add_arm_side_break(pitches))

def main() -> None:
    """Train on every season, score those same pitches, store the pitcher scores, and print both errors. Saved models are reused."""

    logging.basicConfig(level = logging.INFO)
    # The batches are small, so a few threads train faster than all of them
    torch.set_num_threads(4)

    pitches = load_pitches()

    models = fit_ensemble(pitches, MODELS_DIR / "final")

    scored = pitches.assign(pred = predict_ensemble(models, pitches))
    write_table(pitcher_scores(center_by_season(scored)), "pitcher_scores", DB_PATH)

    baseline = baseline_average(pitches, pitches, ["pitch_type", "count"])
    print(f"Model RMSE: {weighted_rmse(scored['pred'], scored, PITCH):.4f}")
    print(f"Baseline RMSE: {weighted_rmse(baseline, pitches, PITCH):.4f}")

if __name__ == "__main__":
    main()