import numpy as np
import pandas as pd
import pytest
import sqlite3
from contextlib import closing
import pitchlab.model as model_module
import pitchlab.train as train_module
from pitchlab.model import ENSEMBLE_SIZE, PITCH, Columns, baseline_average, fit_ensemble, predict, predict_ensemble, score_held_out

def pitch_rows(n = 300, seed = 0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "season": rng.choice([2023, 2024, 2025], n),
        "pitcher_id": rng.choice([1, 2], n),
        "player_name": "Someone",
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

def forbid_training(*args, **kwargs):
    raise AssertionError("a saved model should have been loaded instead of trained")

def test_saves_distinct_models(tmp_path):
    folder = tmp_path / "models" / "final"
    models = fit_ensemble(pitch_rows(), folder, size = 3)
    assert len(models) == 3
    assert len({m.seed for m in models}) == 3
    assert sorted(p.name for p in folder.iterdir()) == ["model_1.pkl", "model_2.pkl", "model_3.pkl"]

def test_reuses_saved_models(tmp_path, monkeypatch):
    rows = pitch_rows()
    first = fit_ensemble(rows, tmp_path, size = 2)
    monkeypatch.setattr(model_module, "fit", forbid_training)
    second = fit_ensemble(rows, tmp_path, size = 2)
    assert [m.seed for m in second] == [m.seed for m in first]
    assert predict_ensemble(second, rows).tolist() == pytest.approx(predict_ensemble(first, rows).tolist())

# A run stopped partway through must only train what is missing
def test_trains_only_missing(tmp_path, monkeypatch):
    rows = pitch_rows()
    first = fit_ensemble(rows, tmp_path, size = 3)
    (tmp_path / "model_2.pkl").unlink()

    trained = []
    real_fit = model_module.fit
    def counting_fit(*args, **kwargs):
        trained.append(1)
        return real_fit(*args, **kwargs)
    monkeypatch.setattr(model_module, "fit", counting_fit)

    second = fit_ensemble(rows, tmp_path, size = 3)
    assert len(trained) == 1
    assert second[0].seed == first[0].seed
    assert second[2].seed == first[2].seed

# A half-written file must never sit under the final name, where it would count as finished
def test_failed_save_leaves_no_model(tmp_path, monkeypatch):
    def broken_dump(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(model_module.pickle, "dump", broken_dump)
    with pytest.raises(OSError):
        fit_ensemble(pitch_rows(), tmp_path, size = 1)
    assert not (tmp_path / "model_1.pkl").exists()

def test_rejects_other_columns(tmp_path):
    rows = pitch_rows()
    fit_ensemble(rows, tmp_path, size = 1)
    fewer = Columns(categories = PITCH.categories, numbers = ["velo_mph"], label = "run_value", weight = None)
    with pytest.raises(ValueError, match = "other columns"):
        fit_ensemble(rows, tmp_path, columns = fewer, size = 1)

def test_predictions_are_averaged(tmp_path):
    rows = pitch_rows()
    models = fit_ensemble(rows, tmp_path, size = 3)
    some = rows.iloc[[40, 7, 90]]
    result = predict_ensemble(models, some)
    expected = sum(predict(m, some).to_numpy() for m in models) / 3
    assert result.index.tolist() == some.index.tolist()
    assert result.tolist() == pytest.approx(expected.tolist())

def test_held_out_excludes_season(tmp_path, monkeypatch):
    rows = pitch_rows()
    seen = []
    real_fit_ensemble = model_module.fit_ensemble
    def spying_fit_ensemble(train, folder, *args, **kwargs):
        seen.append((folder.name, sorted(train["season"].unique().tolist())))
        return real_fit_ensemble(train, folder, size = 1)
    monkeypatch.setattr(model_module, "fit_ensemble", spying_fit_ensemble)

    scored = score_held_out(rows, tmp_path)

    assert seen == [
        ("held_out_2023", [2024, 2025]),
        ("held_out_2024", [2023, 2025]),
        ("held_out_2025", [2023, 2024]),
    ]
    # Every row comes back exactly once, with both predictions
    assert sorted(scored.index.tolist()) == rows.index.tolist()
    assert scored[["pred", "baseline"]].notna().all().all()

def test_held_out_baseline(tmp_path, monkeypatch):
    rows = pitch_rows()
    real_fit_ensemble = model_module.fit_ensemble
    monkeypatch.setattr(model_module, "fit_ensemble", lambda train, folder: real_fit_ensemble(train, folder, size = 1))

    scored = score_held_out(rows, tmp_path)

    test = rows[rows["season"] == 2024]
    train = rows[rows["season"] != 2024]
    expected = baseline_average(train, test, ["pitch_type", "count"])
    assert scored.loc[test.index, "baseline"].tolist() == pytest.approx(expected.tolist())

def test_training_run(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "pitches.db"
    monkeypatch.setattr(train_module, "load_pitches", pitch_rows)
    monkeypatch.setattr(train_module, "DB_PATH", db_path)
    monkeypatch.setattr(train_module, "MODELS_DIR", tmp_path / "models")
    final_seasons = []
    real_fit_ensemble = train_module.fit_ensemble
    def spying_fit_ensemble(train, folder):
        final_seasons.append(sorted(train["season"].unique().tolist()))
        return real_fit_ensemble(train, folder)
    monkeypatch.setattr(train_module, "fit_ensemble", spying_fit_ensemble)

    train_module.main()

    for folder in ["held_out_2023", "held_out_2024", "held_out_2025", "final"]:
        assert len(list((tmp_path / "models" / folder).glob("*.pkl"))) == ENSEMBLE_SIZE
    # The final models learn from every season
    assert final_seasons == [[2023, 2024, 2025]]
    with closing(sqlite3.connect(db_path)) as conn:
        stored = conn.execute("SELECT COUNT(*), SUM(pitches) FROM pitcher_scores").fetchone()
        season_totals = conn.execute("SELECT SUM(pitching_runs) FROM pitcher_scores GROUP BY season").fetchall()
    assert stored == (6, 300)
    # Re-centered predictions add to zero over each season; raw ones would not
    assert [total for (total,) in season_totals] == pytest.approx([0.0] * 3, abs = 1e-9)
    assert "2024: model RMSE" in capsys.readouterr().out
