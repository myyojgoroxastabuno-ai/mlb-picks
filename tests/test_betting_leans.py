"""Shadow leans: at most one a game and market, their CLV, and their place in live.db."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime

import numpy as np
import pytest

from src.betting.edge import Offer
from src.betting.leans import Lean, close_leans, find_leans, log_leans, saved_leans
from src.config import Config
from src.db import Databases, open_databases
from src.model.metrics import bootstrap_mean

DAY = date(2025, 7, 4)
NOW = datetime(2025, 7, 4, 7, 0, tzinfo=UTC)


@pytest.fixture
def dbs(config: Config) -> Iterator[Databases]:
    databases = open_databases(config)
    yield databases
    databases.dispose()


def both_sides(game: str, model_home: float, market_home: float, close_home: float | None = None,
               market: str = "moneyline") -> list[Offer]:
    sides = ("home", "away") if market == "moneyline" else ("over", "under")
    out = []
    for side in sides:
        flip = side in ("away", "under")
        out.append(Offer(game, DAY, market, side, chance=0.5, model_chance=1 - model_home if flip else model_home,
                         market_chance=1 - market_home if flip else market_home, reference_price=1.9, worse_by=0.03,
                         close_chance=None if close_home is None else (1 - close_home if flip else close_home)))
    return out


def test_a_lean_needs_the_model_at_least_one_point_above_the_market() -> None:
    offers = (both_sides("G1", 0.56, 0.52, 0.54) + both_sides("G2", 0.45, 0.50, 0.47)
              + both_sides("G3", 0.505, 0.50) + both_sides("G4", 0.51, 0.50))
    leans = find_leans(offers, min_gap=0.01)
    assert [(x.game_id, x.side) for x in leans] == [("G1", "home"), ("G2", "away"), ("G4", "home")]
    g1, g2, g4 = leans
    assert g1.gap == pytest.approx(0.04) and g1.clv == pytest.approx(0.02)  # the market moved 2 points our way
    assert g2.model_chance == pytest.approx(0.55) and g2.clv == pytest.approx(0.03)  # away: 0.53 - 0.50
    assert g4.clv is None  # exactly 1 point counts; no close yet


def test_at_most_one_lean_a_game_and_market() -> None:
    offers = both_sides("G1", 0.60, 0.50) + both_sides("G1", 0.58, 0.50, market="total")
    leans = find_leans(offers, 0.01)
    assert sorted((x.market, x.side) for x in leans) == [("moneyline", "home"), ("total", "over")]
    # even a broken input with both sides ahead keeps only the bigger gap
    odd = both_sides("G9", 0.6, 0.5)
    broken = [odd[0], Offer("G9", DAY, "moneyline", "away", 0.5, 0.48, 0.45, 1.9, 0.03)]
    assert [(x.side, round(x.gap, 2)) for x in find_leans(broken, 0.01)] == [("home", 0.1)]


def test_leans_are_logged_once_and_closed_later(dbs: Databases) -> None:
    leans = find_leans(both_sides("G1", 0.56, 0.52) + both_sides("G2", 0.45, 0.50), 0.01)
    assert log_leans(dbs.live, leans, "ml-20261221-1", NOW) == 2
    assert log_leans(dbs.live, leans, "ml-20261221-1", NOW) == 0  # running the day again adds nothing
    assert log_leans(dbs.live, [], "ml-20261221-1", NOW) == 0
    assert close_leans(dbs.live, "moneyline", {"G1": 0.55, "G2": 0.52}, NOW) == 2
    assert close_leans(dbs.live, "moneyline", {"G1": 0.40}, NOW) == 0  # already closed
    saved = saved_leans(dbs.live, DAY, DAY)
    assert [(x.game_id, x.side) for x in saved] == [("G1", "home"), ("G2", "away")]
    assert saved[0].clv == pytest.approx(0.03)  # 0.55 - 0.52
    assert saved[1].market_close == pytest.approx(0.48) and saved[1].clv == pytest.approx(-0.02)
    assert saved_leans(dbs.live, date(2025, 7, 5), date(2025, 7, 6)) == []


def test_the_average_clv_comes_with_a_likely_range() -> None:
    rng = np.random.default_rng(1)
    good = bootstrap_mean(0.004 + rng.normal(0, 0.02, 4000))
    assert good.count == 4000 and good.low < good.mean < good.high
    assert good.above_zero
    unclear = bootstrap_mean(rng.normal(0, 0.02, 100))
    assert not unclear.above_zero
    empty = bootstrap_mean(np.array([]))
    assert empty.count == 0 and not empty.above_zero


def test_a_lean_is_plain_data() -> None:
    lean = Lean("G1", DAY, "moneyline", "home", 0.56, 0.52, 0.5)
    assert lean.gap == pytest.approx(0.04) and lean.clv == pytest.approx(-0.02)
