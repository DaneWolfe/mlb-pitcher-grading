import pandas as pd
import pytest
from pitchlab.features import add_arm_side_break

# Values are typical 2025 averages (inches): right-handed four-seamer about -7.6, left-handed about +8.1
def make_pitches(*rows):
    return pd.DataFrame(list(rows), columns = ["p_throws", "hb_in"]).astype({"hb_in": "float32"})

def test_arm_side_sign():
    result = add_arm_side_break(make_pitches(("R", -7.6), ("L", 8.1)))
    assert result["hb_arm_in"].tolist() == pytest.approx([-7.6, -8.1])

def test_unknown_hand_raises():
    with pytest.raises(ValueError, match = "1 rows"):
        add_arm_side_break(make_pitches(("R", 1.0), ("S", 1.0)))

def test_missing_hand_raises():
    with pytest.raises(ValueError, match = "1 rows"):
        add_arm_side_break(make_pitches(("R", 1.0), (None, 1.0)))

def test_input_unchanged():
    pitches = make_pitches(("L", 8.1))
    result = add_arm_side_break(pitches)
    assert "hb_arm_in" not in pitches.columns
    assert result["hb_in"].tolist() == pitches["hb_in"].tolist()

def test_arm_side_float32():
    pitches = make_pitches(("R", -7.6), ("L", 8.1))
    pitches["p_throws"] = pitches["p_throws"].astype("category")
    result = add_arm_side_break(pitches)
    assert result["hb_arm_in"].dtype == "float32"
