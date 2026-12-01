from datetime import date
import subprocess
import sys
import pandas as pd
from pitchlab import pipeline
from pitchlab.pipeline import build_season, build_all
from pitchlab.db import read_pitches
from test_clean import make_pitch, make_raw

def write_day(raw_dir, name, *pitches):
    path = raw_dir / f"savant_{name}.parquet"
    make_raw(*pitches).to_parquet(path, index = False)
    return path

# Replaces download_range so no test touches the network. The pipeline then reads exactly these files
def fake_download(monkeypatch, paths):
    monkeypatch.setattr(pipeline, "download_range", lambda start, end, raw_dir: paths)

# Tests build_season: counts show what was read, what survived cleaning, and what was stored
def test_counts_and_stores(tmp_path, monkeypatch):
    day1 = write_day(tmp_path, "2026-09-01",
        make_pitch(), make_pitch(pitch_number = 2), make_pitch(pitch_number = 3, game_type = "S"))
    day2 = write_day(tmp_path, "2026-09-02", make_pitch(game_pk = 200))
    fake_download(monkeypatch, [day1, day2])
    db_path = tmp_path / "pitches.db"

    result = build_season(2026, tmp_path, db_path)

    assert result == {"raw": 4, "clean": 3, "inserted": 3}
    assert len(read_pitches(db_path, 2026)) == 3

# Tests build_season: an off-day file (0 rows) among real days is skipped and changes no count
def test_ignores_off_days(tmp_path, monkeypatch):
    off_day = tmp_path / "savant_2026-09-03.parquet"
    pd.DataFrame(columns = list(make_pitch())).to_parquet(off_day, index = False)
    day = write_day(tmp_path, "2026-09-01", make_pitch())
    fake_download(monkeypatch, [off_day, day])

    result = build_season(2026, tmp_path, tmp_path / "pitches.db")

    assert result == {"raw": 1, "clean": 1, "inserted": 1}

# Tests build_season: files that are all off-days count as no data, same as no files
def test_only_off_days(tmp_path, monkeypatch):
    off_day = tmp_path / "savant_2026-09-03.parquet"
    pd.DataFrame(columns = list(make_pitch())).to_parquet(off_day, index = False)
    fake_download(monkeypatch, [off_day])

    result = build_season(2026, tmp_path, tmp_path / "pitches.db")

    assert result == {"raw": 0, "clean": 0, "inserted": 0}

# Tests build_season: it asks for March 15 to October 10 of the given year, into the given raw folder
def test_season_window(tmp_path, monkeypatch):
    calls = []
    def fake_range(start, end, raw_dir):
        calls.append((start, end, raw_dir))
        return []
    monkeypatch.setattr(pipeline, "download_range", fake_range)

    build_season(2024, tmp_path, tmp_path / "pitches.db")

    assert calls == [(date(2024, 3, 15), date(2024, 10, 10), tmp_path)]

# Tests build_all: it builds every season in SEASONS exactly once, in order, and returns each season's counts
def test_builds_each_season(monkeypatch):
    calls = []
    def fake_build_season(year):
        calls.append(year)
        return {"raw": year, "clean": 1, "inserted": 1}
    monkeypatch.setattr(pipeline, "build_season", fake_build_season)
    monkeypatch.setattr(pipeline, "SEASONS", (2024, 2025))

    results = build_all()

    assert calls == [2024, 2025]
    assert results == {
        2024: {"raw": 2024, "clean": 1, "inserted": 1},
        2025: {"raw": 2025, "clean": 1, "inserted": 1},
    }

# Tests build_season: a pitch that appears in two day files is stored once. Duplicates are removed after the files
# are combined, so a day downloaded twice or a game spanning two files can't double-count
def test_duplicates_across_files(tmp_path, monkeypatch):
    day1 = write_day(tmp_path, "2026-09-01", make_pitch(), make_pitch(pitch_number = 2))
    day2 = write_day(tmp_path, "2026-09-02", make_pitch(pitch_number = 2), make_pitch(pitch_number = 3))
    fake_download(monkeypatch, [day1, day2])

    result = build_season(2026, tmp_path, tmp_path / "pitches.db")

    assert result == {"raw": 4, "clean": 3, "inserted": 3}

# Tests build_season: the resume case. Days that arrive after an earlier run add only their own rows
def test_resume_adds_new_days(tmp_path, monkeypatch):
    day1 = write_day(tmp_path, "2026-09-01", make_pitch(), make_pitch(pitch_number = 2))
    db_path = tmp_path / "pitches.db"
    fake_download(monkeypatch, [day1])
    build_season(2026, tmp_path, db_path)

    day2 = write_day(tmp_path, "2026-09-02", make_pitch(game_pk = 200), make_pitch(game_pk = 200, pitch_number = 2))
    fake_download(monkeypatch, [day1, day2])
    result = build_season(2026, tmp_path, db_path)

    assert result == {"raw": 4, "clean": 4, "inserted": 2}
    assert len(read_pitches(db_path, 2026)) == 4

# Runs the real __main__ block in a subprocess with download_range replaced by one that finds no files, so
# nothing is downloaded. run_module re-executes pipeline.py, and its "from pitchlab.ingest import download_range"
# picks up the replacement. DB_PATH is pointed at a temporary file first, so the real database is never opened
RUN_MAIN = """
import runpy, sys
from pathlib import Path
import pitchlab.config as config
import pitchlab.ingest as ingest
config.DB_PATH = Path(sys.argv[1])
ingest.download_range = lambda start, end, raw_dir: []
sys.argv = ["pitchlab.pipeline", "build", "--year", "2025"]
runpy.run_module("pitchlab.pipeline", run_name = "__main__")
"""

# Tests the command line: a valid year runs to the end, exits cleanly, and the log reaches the terminal. This is
# the only test of the __main__ block, where a typo (like a misspelled logging.INFO) would otherwise only
# show up on the first real run
def test_cli_runs(tmp_path):
    db_path = tmp_path / "pitches.db"
    result = subprocess.run([sys.executable, "-c", RUN_MAIN, str(db_path)], capture_output = True, text = True)

    assert result.returncode == 0
    assert db_path.exists()
    assert "2025: no pitches downloaded" in result.stderr

# Tests the command line: a year outside SEASONS (2009 has no spin data, 2020 is excluded on purpose) is rejected
# with a usage error before any download or database work starts
def test_cli_rejects_year():
    for year in ("2009", "2020"):
        result = subprocess.run(
            [sys.executable, "-m", "pitchlab.pipeline", "build", "--year", year],
            capture_output = True, text = True,
        )

        assert result.returncode == 2
        assert "invalid choice" in result.stderr
