import pandas as pd
import pytest
from pitchlab.config import MIN_PITCH_TYPE_PITCHES, MIN_STARTER_PITCHES
from pitchlab.db import write_table
from pitchlab.score import center_by_season, pitcher_scores

def pitches(pitcher_id: int, n: int, pred: float, run_value: float = 0.0, season: int = 2025, pitch_type: str = "FF") -> pd.DataFrame:
    """n identical scored pitches by one pitcher."""

    return pd.DataFrame({
        "pitcher_id": [pitcher_id] * n,
        "season": season,
        "player_name": f"Pitcher {pitcher_id}",
        "p_throws": "R",
        "pitch_type": pitch_type,
        "pred": pred,
        "run_value": run_value,
    })

def one_row(scores: pd.DataFrame, pitcher_id: int, season: int = 2025) -> pd.Series:
    rows = scores[(scores["pitcher_id"] == pitcher_id) & (scores["season"] == season)]
    assert len(rows) == 1
    return rows.iloc[0]

def test_centering_makes_every_season_average_zero():
    scored = pd.DataFrame({"season": [2024, 2024, 2025, 2025, 2025], "pred": [1.0, 3.0, 10.0, 11.0, 15.0]})
    assert center_by_season(scored)["pred"].tolist() == pytest.approx([-1.0, 1.0, -2.0, -1.0, 3.0])

# predict() returns float32, and the caller's frame must stay as it was
def test_centering_returns_a_float64_copy():
    scored = pd.DataFrame({"season": [2025, 2025], "pred": pd.Series([1.0, 3.0], dtype = "float32")})
    result = center_by_season(scored)
    assert result["pred"].dtype == "float64"
    assert scored["pred"].tolist() == [1.0, 3.0]

def test_centering_keeps_rows_and_index():
    scored = pd.DataFrame({"season": [2025, 2024], "pred": [1.0, 2.0], "pitcher_id": [8, 9]}, index = [40, 7])
    result = center_by_season(scored)
    assert result.index.tolist() == [40, 7]
    assert result["pitcher_id"].tolist() == [8, 9]

def test_scores_sum_each_pitcher_season_separately():
    scored = pd.concat([
        pitches(1, 4, pred = 0.5, run_value = 0.25),
        pitches(1, 2, pred = -1.0, season = 2024),
        pitches(2, 5, pred = 0.1),
    ])
    scores = pitcher_scores(scored)
    assert len(scores) == 3

    row = one_row(scores, 1)
    assert row["player_name"] == "Pitcher 1"
    assert row["p_throws"] == "R"
    assert row["pitches"] == 4
    assert row["pitching_runs"] == pytest.approx(2.0)
    assert row["actual_runs"] == pytest.approx(1.0)
    assert row["pitching_per100"] == pytest.approx(50.0)
    assert row["actual_per100"] == pytest.approx(25.0)
    # Positive gap = the results beat the pitches
    assert row["gap"] == pytest.approx(-1.0)

def test_pitch_types_below_the_cutoff_are_not_counted():
    scored = pd.concat([
        pitches(1, MIN_PITCH_TYPE_PITCHES, pred = 0.0, pitch_type = "FF"),
        pitches(1, MIN_PITCH_TYPE_PITCHES - 1, pred = 0.0, pitch_type = "SL"),
        pitches(2, 1, pred = 0.0),
    ])
    scores = pitcher_scores(scored)
    assert one_row(scores, 1)["n_pitch_types"] == 1
    assert one_row(scores, 2)["n_pitch_types"] == 0
    # The rare type's pitches still count toward the pitcher's total
    assert one_row(scores, 1)["pitches"] == 2 * MIN_PITCH_TYPE_PITCHES - 1

def test_only_starters_are_ranked_and_each_season_on_its_own():
    scored = pd.concat([
        pitches(1, MIN_STARTER_PITCHES, pred = 0.01),
        pitches(2, MIN_STARTER_PITCHES, pred = 0.02),
        # The best total of all, but one pitch short of a starter
        pitches(3, MIN_STARTER_PITCHES - 1, pred = 0.5),
        pitches(1, MIN_STARTER_PITCHES, pred = 0.03, season = 2024),
    ])
    scores = pitcher_scores(scored)

    assert one_row(scores, 2)["rank"] == 1
    assert one_row(scores, 1)["rank"] == 2
    assert one_row(scores, 1, 2024)["rank"] == 1
    assert one_row(scores, 2)["percentile"] == 100
    assert one_row(scores, 1)["percentile"] == 50

    short = one_row(scores, 3)
    assert not short["is_starter"]
    assert pd.isna(short["rank"])
    assert pd.isna(short["percentile"])

def test_works_when_nobody_is_a_starter():
    scores = pitcher_scores(pitches(1, 10, pred = 0.1))
    assert pd.isna(scores["rank"]).all()

def test_scores_can_be_stored_with_empty_ranks(tmp_path):
    scored = pd.concat([pitches(1, MIN_STARTER_PITCHES, pred = 0.01), pitches(2, 10, pred = 0.1)])
    path = tmp_path / "scores.db"
    write_table(pitcher_scores(scored), "pitcher_scores", path)

    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(path)) as conn:
        stored = conn.execute("SELECT pitcher_id, rank FROM pitcher_scores ORDER BY pitcher_id").fetchall()
    assert stored == [(1, 1), (2, None)]
