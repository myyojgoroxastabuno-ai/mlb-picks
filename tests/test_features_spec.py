"""Tests for src/features/spec.py: feature names, columns and values shown in plain words."""

from __future__ import annotations

import pytest

from src.features.spec import Feature, columns, show


def test_a_per_team_feature_makes_two_columns() -> None:
    both = Feature("{side}_sp_k_rate_l5", "m", "k", "r", "share")
    one = Feature("park_factor", "m", "k", "r", "factor")
    assert both.per_side and not one.per_side
    assert columns([both, one]) == ["away_sp_k_rate_l5", "home_sp_k_rate_l5", "park_factor"]
    assert both.column("home") == "home_sp_k_rate_l5" and one.column() == "park_factor"
    with pytest.raises(ValueError, match="unknown kind"):
        Feature("x", "m", "k", "r", "percent")


def test_values_read_like_a_person_would_say_them() -> None:
    assert show("share", 0.2714) == "27%"
    assert show("rate", 0.3152) == ".315"
    assert show("flag", 1.0) == "yes" and show("flag", 0.0) == "no"
    assert show("speed", -12.4) == "12 km/h in" and show("speed", 8.0) == "8 km/h out"
    assert show("factor", 1.0834) == "1.08" and show("days", 4.0) == "4"
    assert show("hours", -3.0) == "-3 h" and show("temperature", 21.6) == "22 °C"
    assert show("signed", 0.564) == "+0.56" and show("signed", -1.2) == "-1.20"
    assert show("number", None) == "unknown"
