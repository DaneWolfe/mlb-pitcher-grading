"""Train the held-out and final models, store the pitcher scores, and print each season's error."""

import logging
import pandas as pd
import torch
from pitchlab.config import DB_PATH, SEASONS, DATA_DIR
from pitchlab.db import read_pitches, write_table
from pitchlab.features import add_arm_side_break, add_location
from pitchlab.model import PITCH, fit_ensemble, score_held_out, weighted_rmse
from pitchlab.score import center_by_season, pitcher_scores

MODELS_DIR = DATA_DIR / "models"

def load_pitches() -> pd.DataFrame:
    """Read every stored pitch from every season and add the arm-side break, location, and count columns."""

    frames = [read_pitches(DB_PATH, season) for season in SEASONS]
    pitches = pd.concat(frames, ignore_index = True)

    return add_location(add_arm_side_break(pitches))

def main() -> None:
    """Score every season with models that did not train on it, store the pitcher scores, and train the final models. Saved models are reused."""

    logging.basicConfig(level = logging.INFO)
    # The batches are small, so a few threads train faster than all of them
    torch.set_num_threads(4)

    pitches = load_pitches()

    scored = score_held_out(pitches, MODELS_DIR)
    write_table(pitcher_scores(center_by_season(scored)), "pitcher_scores", DB_PATH)

    fit_ensemble(pitches, MODELS_DIR / "final")

    for season, rows in scored.groupby("season"):
        model_rmse = weighted_rmse(rows["pred"], rows, PITCH)
        baseline_rmse = weighted_rmse(rows["baseline"], rows, PITCH)
        print(f"{season}: model RMSE {model_rmse:.4f}, baseline RMSE {baseline_rmse:.4f}")

if __name__ == "__main__":
    main()