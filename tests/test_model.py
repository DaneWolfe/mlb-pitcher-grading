import numpy as np
import pandas as pd
import pytest
import torch
from pitchlab.features import add_arm_side_break, add_location
from pitchlab.model import PITCH, Columns, Model, PitchNet, _weights, baseline_average, encode, fit, predict, split_by_season, split_validation, weighted_rmse

# Rows that stand for many pitches each, so they are weighted by how many pitches they stand for
WEIGHTED = Columns(
    categories = ["pitch_type", "p_throws"],
    numbers = ["velo_mph", "spin_rpm", "ivb_in", "hb_arm_in"],
    label = "run_value_per100",
    weight = "pitches"
)

# A plain mean of the two FF rows would be 2.5; weighting by pitches pulls it toward the 300-pitch row
def test_baseline_weighted():
    train = pd.DataFrame({
        "pitch_type": pd.Categorical(["FF", "FF", "SL"]),
        "run_value_per100": [1.0, 4.0, 2.0],
        "pitches": [300, 100, 50],
    })
    rows = pd.DataFrame({"pitch_type": pd.Categorical(["SL", "FF"])})
    assert baseline_average(train, rows, ["pitch_type"], WEIGHTED).tolist() == pytest.approx([2.0, 1.75])

# The same pitch type gets a different average in each count
def test_baseline_groups():
    train = pd.DataFrame({
        "pitch_type": ["FF", "FF", "FF", "SL"],
        "count": ["0-0", "0-0", "3-2", "0-0"],
        "y": [1.0, 3.0, -5.0, 2.0],
    })
    rows = pd.DataFrame({"pitch_type": ["FF", "FF", "SL"], "count": ["3-2", "0-0", "0-0"]})
    assert baseline_average(train, rows, ["pitch_type", "count"], TINY).tolist() == pytest.approx([-5.0, 2.0, 2.0])

# A type missing from train gives NaN instead of an error, which weighted_rmse then passes on as NaN
def test_baseline_unseen_group():
    train = pd.DataFrame({"pitch_type": ["FF"], "count": ["0-0"], "y": [1.0]})
    rows = pd.DataFrame({"pitch_type": ["FF", "FF", "SV"], "count": ["0-0", "3-2", "0-0"]})
    assert baseline_average(train, rows, ["pitch_type", "count"], TINY).isna().tolist() == [False, True, True]

# predict() keeps the index of the rows it is given, and the baseline has to line up with it
def test_baseline_keeps_index():
    train = pd.DataFrame({"pitch_type": ["FF", "SL"], "y": [1.0, 5.0]})
    rows = pd.DataFrame({"pitch_type": ["SL", "FF"]}, index = [40, 7])
    result = baseline_average(train, rows, ["pitch_type"], TINY)
    assert result.index.tolist() == [40, 7]
    assert result.tolist() == pytest.approx([5.0, 1.0])


TINY = Columns(categories = ["pitch_type", "stand"], numbers = ["a", "b"], label = "y", weight = None)

def make_rows(types, stands):
    n = len(types)
    return pd.DataFrame({"pitch_type": types, "stand": stands, "a": [1.0] * n, "b": [10.0] * n})

# Both models use the same column names the feature functions produce, so a rename in one place is caught
def test_pitch_columns_exist():
    pitches = pd.DataFrame({
        "p_throws": ["R", "L"], "stand": ["L", "R"], "hb_in": [-7.0, 8.0],
        "plate_x_in": [3.0, -3.0], "plate_z_in": [30.0, 30.0], "sz_top_in": [42.0, 42.0], "sz_bot_in": [18.0, 18.0],
        "balls": [1, 3], "strikes": [2, 2], "pitch_type": ["FF", "SL"], "velo_mph": [95.0, 85.0],
        "spin_rpm": [2300.0, 2500.0], "ivb_in": [16.0, 2.0], "run_value": [0.1, -0.1],
    })
    rows = add_location(add_arm_side_break(pitches))
    assert set(PITCH.categories + PITCH.numbers + [PITCH.label]) <= set(rows.columns)

# Embedding tables kept in a plain list would silently never train; they must show up as parameters
def test_embeddings_registered():
    net = PitchNet(n_values = [11, 2, 12], n_numbers = 4)
    shapes = [tuple(p.shape) for p in net.parameters()]
    assert (11, 4) in shapes
    assert (2, 2) in shapes
    assert (12, 4) in shapes

# The means and stds passed in are used as given, never recomputed from the rows being encoded
def test_encode_standardizes():
    means = pd.Series([0.0, 4.0], index = ["a", "b"])
    stds = pd.Series([2.0, 3.0], index = ["a", "b"])
    maps = {"pitch_type": {"FF": 0, "SL": 1}, "stand": {"R": 0, "L": 1}}
    category_idx, numbers = encode(make_rows(["SL", "FF"], ["L", "R"]), TINY, maps, means, stds)
    assert [c.tolist() for c in category_idx] == [[1, 0], [1, 0]]
    assert numbers[0].tolist() == pytest.approx([0.5, 2.0])

def test_encode_rejects_unseen():
    means = pd.Series([0.0, 0.0], index = ["a", "b"])
    stds = pd.Series([1.0, 1.0], index = ["a", "b"])
    maps = {"pitch_type": {"FF": 0}, "stand": {"R": 0}}
    with pytest.raises(ValueError, match = "not seen in training"):
        encode(make_rows(["FF", "SV"], ["R", "R"]), TINY, maps, means, stds)

def test_weights():
    rows = pd.DataFrame({"pitches": [30, 120]})
    assert _weights(rows, TINY).tolist() == [1.0, 1.0]
    weighted = Columns(categories = [], numbers = [], label = "y", weight = "pitches")
    assert _weights(rows, weighted).tolist() == [30.0, 120.0]

def test_predict_keeps_index():
    torch.manual_seed(0)
    model = Model(
        net = PitchNet(n_values = [2, 2], n_numbers = 2),
        columns = TINY,
        category_maps = {"pitch_type": {"FF": 0, "SL": 1}, "stand": {"R": 0, "L": 1}},
        means = pd.Series([0.0, 0.0], index = ["a", "b"]),
        stds = pd.Series([1.0, 1.0], index = ["a", "b"]),
        seed = 0,
    )
    rows = make_rows(["FF", "SL"], ["R", "L"])
    rows.index = [5, 7]
    out = predict(model, rows)
    assert out.index.tolist() == [5, 7]
    assert out.notna().all()


def test_split_validation():
    train = pd.DataFrame({"x": range(1000)})
    fit_rows, val_rows = split_validation(train, seed=3)
    assert len(fit_rows) + len(val_rows) == 1000
    assert set(fit_rows.index).isdisjoint(val_rows.index)
    assert 50 < len(val_rows) < 150
    _, val_again = split_validation(train, seed=3)
    assert val_again.index.tolist() == val_rows.index.tolist()


def test_split_by_season():
    df = pd.DataFrame({"season": [2023, 2024, 2025, 2026, 2025], "x": range(5)})
    train, test = split_by_season(df, [2025, 2026])
    assert train["season"].tolist() == [2023, 2024]
    assert test["season"].tolist() == [2025, 2026, 2025]
    assert sorted(train.index.tolist() + test.index.tolist()) == [0, 1, 2, 3, 4]

def test_split_without_test_season():
    df = pd.DataFrame({"season": [2023, 2024]})
    train, test = split_by_season(df, [2030])
    assert len(train) == 2
    assert len(test) == 0

def test_rmse():
    rows = pd.DataFrame({"y": [0.0, 0.0]})
    assert weighted_rmse(pd.Series([1.0, 3.0]), rows, TINY) == pytest.approx(np.sqrt(5.0))

# Errors of 1 and 3 with weights 1 and 3: (1 * 1 + 3 * 9) / 4 = 7
def test_rmse_weighted():
    columns = Columns(categories = [], numbers = [], label = "y", weight = "pitches")
    rows = pd.DataFrame({"y": [0.0, 0.0], "pitches": [1, 3]})
    assert weighted_rmse(pd.Series([1.0, 3.0]), rows, columns) == pytest.approx(np.sqrt(7.0))

# A missing prediction must show up in the score, not be skipped
def test_rmse_missing_prediction():
    rows = pd.DataFrame({"y": [0.0, 0.0]})
    assert np.isnan(weighted_rmse(pd.Series([np.nan, 1.0]), rows, TINY))

def pitch_rows(n = 200):
    rng = np.random.default_rng(0)
    return pd.DataFrame({
        "pitch_type": rng.choice(["FF", "SL", "CH"], n),
        "p_throws": rng.choice(["R", "L"], n),
        "stand": rng.choice(["R", "L"], n),
        "count": rng.choice(["0-0", "1-2", "3-2"], n),
        "velo_mph": rng.normal(90, 3, n),
        "spin_rpm": rng.normal(2300, 150, n),
        "ivb_in": rng.normal(12, 4, n),
        "hb_arm_in": rng.normal(6, 4, n),
        "plate_x_away_in": rng.normal(0, 8, n),
        "zone_height": rng.normal(0.5, 0.4, n),
        "run_value": rng.normal(0, 0.2, n),
    })

def season_rows(n = 200):
    rng = np.random.default_rng(1)
    return pd.DataFrame({
        "pitch_type": rng.choice(["FF", "SL", "CH"], n),
        "p_throws": rng.choice(["R", "L"], n),
        "velo_mph": rng.normal(90, 3, n),
        "spin_rpm": rng.normal(2300, 150, n),
        "ivb_in": rng.normal(12, 4, n),
        "hb_arm_in": rng.normal(6, 4, n),
        "run_value_per100": rng.normal(0, 1, n),
        "pitches": rng.integers(30, 500, n),
    })


# Weight init, the validation split and batch order must all come from the seed, or runs can't be repeated
def test_same_seed_repeats():
    train = pitch_rows()
    first = fit(train, seed = 7)
    second = fit(train, seed = 7)
    assert first.seed == 7
    assert predict(first, train).tolist() == pytest.approx(predict(second, train).tolist())

def test_fit_draws_seed():
    model = fit(pitch_rows(), seed = None)
    assert 0 <= model.seed < 2**32

def test_rejects_unknown_kind():
    with pytest.raises(NotImplementedError):
        fit(pitch_rows(), kind = "gbm")

def test_fit_builds_category_maps():
    model = fit(pitch_rows(), seed = 1)
    assert model.columns == PITCH
    assert set(model.category_maps) == set(PITCH.categories)
    assert sorted(model.category_maps["count"]) == ["0-0", "1-2", "3-2"]
    assert sorted(model.category_maps["pitch_type"]) == ["CH", "FF", "SL"]

def test_fit_weighted_columns():
    train = season_rows()
    model = fit(train, columns = WEIGHTED, seed = 1)
    assert model.columns == WEIGHTED
    out = predict(model, train)
    assert len(out) == len(train)
    assert out.notna().all()

def test_predict_rejects_unseen():
    model = fit(pitch_rows(), seed = 1)
    rows = pitch_rows(5)
    rows["count"] = "2-2"
    with pytest.raises(ValueError, match = "not seen in training"):
        predict(model, rows)

# Without this, a fit that returned an untrained network would pass every other test: they only check
# shapes, seeds and names. Here run value follows velocity, so a trained model must track it
def test_fit_learns():
    train = pitch_rows(3000)
    noise = np.random.default_rng(5).normal(0, 0.02, len(train))
    train["run_value"] = 0.1 * (train["velo_mph"] - 90) + noise
    model = fit(train, seed = 3)
    predicted = predict(model, train)
    assert np.corrcoef(predicted, train["run_value"])[0, 1] > 0.9
