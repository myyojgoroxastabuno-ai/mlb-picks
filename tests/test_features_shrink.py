"""Tests for src/features/shrink.py: blending with what we knew before, and the league averages."""

from __future__ import annotations

from datetime import date

import pytest

from src.features.shrink import DEFAULTS, Counts, League, blend, fip_core, game_score, ra9, woba
from src.features.timeline import Lookups
from tests.features_helpers import info, pline, result


def test_two_games_dont_count_like_thirty() -> None:
    # A hitter-friendly start: .400 over 2 games' worth of data barely moves a .300 prior; over 30 it mostly counts
    assert blend(0.400, 2, 0.300, 20) == pytest.approx(0.30909, abs=1e-5)
    assert blend(0.400, 30, 0.300, 20) == pytest.approx(0.360)
    assert blend(None, 0, 0.300, 20) == 0.300  # nothing seen yet: the prior alone
    assert blend(0.400, 5, 0.300, 0) == 0.400  # k = 0 turns shrinking off


def test_rates_from_counts() -> None:
    c = Counts()
    c.add(ab=30, h=9, doubles=2, triples=0, hr=1, bb=3, ibb=1, hbp=1, sf=1)
    # 6 singles, 2 doubles, 1 HR, 2 unintentional walks, 1 HBP over 30 + 3 - 1 + 1 + 1 = 34
    expected = (0.69 * 2 + 0.72 * 1 + 0.89 * 6 + 1.27 * 2 + 2.10 * 1) / 34
    assert woba(c) == pytest.approx(expected)
    assert c.rate("h", "ab") == pytest.approx(0.3) and c.rate("h", "pa") is None
    p = Counts()
    p.add(outs=27, r=3, hr=1, bb=2, hbp=1, k=9)
    assert ra9(p) == pytest.approx(3.0)
    assert fip_core(p) == pytest.approx((13 * 1 + 3 * 3 - 2 * 9) / 9)
    assert game_score(pline(1, 1, outs=21, k=8, bb=1, h=4, r=1, hr=1)) == 40 + 42 + 8 - 2 - 8 - 3 - 6


def test_league_averages_lean_on_last_season_early_on() -> None:
    league = League(Lookups(), season_weight=100)
    assert league.starter_rate(2024, "k") == DEFAULTS["k_rate"]  # nothing known at all yet
    last = info("L", date(2023, 9, 1), away_sp=101, home_sp=102)
    league.add(result(last, 1, 2, (pline(101, 1, bf=100, k=30), pline(102, 2, bf=100, k=10))))
    assert league.starter_rate(2024, "k") == pytest.approx(0.20)  # nothing of 2024 yet: last season's 40 / 200
    now = info("N", date(2024, 4, 1), away_sp=103, home_sp=104)
    league.add(result(now, 1, 2, (pline(103, 1, bf=50, k=20), pline(104, 2, bf=50, k=20))))
    # 2024 so far: 40 / 100 = 0.40, over 100 batters, blended with 0.20 at a weight of 100
    assert league.starter_rate(2024, "k") == pytest.approx(0.30)
    assert league.runs_per_game(2024) == pytest.approx(blend(1.5, 76, 1.5, 100))
