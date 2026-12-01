"""Score step: turn per-pitch predictions into pitcher scores."""

import pandas as pd
from pitchlab.config import MIN_PITCH_TYPE_PITCHES, MIN_STARTER_PITCHES

def center_by_season(scored: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of scored whose pred column averages zero in every season."""

    df = scored.copy()
    df["pred"] = df["pred"].astype("float64")

    # Actual run value averages about zero each season, but predictions drift upward in later ones
    df["pred"] = df["pred"] - df.groupby("season")["pred"].transform("mean")

    return df

def pitcher_scores(scored: pd.DataFrame) -> pd.DataFrame:
    """Return one row per (pitcher, season) with totals, rates, and the starter rank."""

    df = scored.astype({
        "pred": "float64",
        "run_value": "float64"
    })
    keys = ["pitcher_id", "season"]

    scores = (
        df.groupby(keys).agg(
            player_name = ("player_name", "first"),
            p_throws = ("p_throws", "first"),
            pitches = ("pred", "size"),
            pitching_runs = ("pred", "sum"),
            actual_runs = ("run_value", "sum")
        ).reset_index()
    )

    scores["pitching_per100"] = scores["pitching_runs"] / scores["pitches"] * 100
    scores["actual_per100"] = scores["actual_runs"] / scores["pitches"] * 100
    scores["gap"] = scores["actual_runs"] - scores["pitching_runs"]

    per_type = df.groupby(keys + ["pitch_type"], observed = True).size()
    n_types = (per_type >= MIN_PITCH_TYPE_PITCHES).groupby(level = keys).sum().rename("n_pitch_types").reset_index()
    scores = scores.merge(n_types, on = keys)

    scores["is_starter"] = scores["pitches"] >= MIN_STARTER_PITCHES

    # Only starters are in these groups, so everyone else is left empty when the ranks are assigned
    starters = scores[scores["is_starter"]].groupby("season")["pitching_runs"]
    scores["rank"] = starters.rank(ascending = False, method = "min").astype("Int64")
    scores["percentile"] = (starters.rank(pct = True) * 100).round().astype("Int64")

    return scores