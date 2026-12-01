import pandas as pd
import pytest
from pitchlab.features import add_location

# Inches. A typical zone runs from about 18 (bottom) to 42 (top)
def make_pitches(*rows):
    return pd.DataFrame(list(rows), columns = ["stand", "plate_x_in", "plate_z_in", "sz_top_in", "sz_bot_in", "balls", "strikes"]).astype({
        "plate_x_in": "float32", "plate_z_in": "float32", "sz_top_in": "float32", "sz_bot_in": "float32",
        "balls": "int8", "strikes": "int8",
    })

# Savant's plate_x is positive toward first base. Right-handed batters stand on the third-base side,
# so for them positive is already away; left-handed batters are flipped
def test_away_is_positive():
    result = add_location(make_pitches(("R", 3.0, 30.0, 42.0, 18.0, 0, 0), ("L", -3.0, 30.0, 42.0, 18.0, 0, 0)))
    assert result["plate_x_away_in"].tolist() == [3.0, 3.0]

def test_zone_height_edges():
    result = add_location(make_pitches(("R", 0.0, 18.0, 42.0, 18.0, 0, 0), ("R", 0.0, 42.0, 42.0, 18.0, 0, 0), ("R", 0.0, 30.0, 42.0, 18.0, 0, 0)))
    assert result["zone_height"].tolist() == pytest.approx([0.0, 1.0, 0.5])

# The same height is a different share of a tall batter's zone and a short batter's zone
def test_zone_height_per_batter():
    result = add_location(make_pitches(("R", 0.0, 30.0, 42.0, 18.0, 0, 0), ("R", 0.0, 30.0, 38.0, 22.0, 0, 0)))
    assert result["zone_height"].tolist() == pytest.approx([0.5, 0.5])
    result = add_location(make_pitches(("R", 0.0, 36.0, 42.0, 18.0, 0, 0), ("R", 0.0, 36.0, 38.0, 22.0, 0, 0)))
    assert result["zone_height"].tolist() == pytest.approx([0.75, 0.875])

# Balls come first, as in "3-2"
def test_count_format():
    result = add_location(make_pitches(("R", 0.0, 30.0, 42.0, 18.0, 1, 2), ("R", 0.0, 30.0, 42.0, 18.0, 3, 0)))
    assert result["count"].tolist() == ["1-2", "3-0"]

def test_unknown_side_raises():
    with pytest.raises(ValueError, match = "1 rows"):
        add_location(make_pitches(("R", 1.0, 30.0, 42.0, 18.0, 0, 0), ("S", 1.0, 30.0, 42.0, 18.0, 0, 0)))

def test_missing_side_raises():
    with pytest.raises(ValueError, match = "1 rows"):
        add_location(make_pitches(("R", 1.0, 30.0, 42.0, 18.0, 0, 0), (None, 1.0, 30.0, 42.0, 18.0, 0, 0)))

def test_input_unchanged():
    pitches = make_pitches(("L", 4.0, 30.0, 42.0, 18.0, 0, 1))
    result = add_location(pitches)
    assert not {"plate_x_away_in", "zone_height", "count"} & set(pitches.columns)
    assert result["plate_x_in"].tolist() == [4.0]

def test_location_float32():
    pitches = make_pitches(("R", 3.0, 30.0, 42.0, 18.0, 0, 0), ("L", -3.0, 30.0, 42.0, 18.0, 0, 0))
    pitches["stand"] = pitches["stand"].astype("category")
    result = add_location(pitches)
    assert result["plate_x_away_in"].dtype == "float32"
    assert result["zone_height"].dtype == "float32"
