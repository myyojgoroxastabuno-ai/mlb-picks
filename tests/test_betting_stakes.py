"""Stakes: 1% of the starting bankroll, to the nearest 10 PHP, never below the book's minimum."""

from __future__ import annotations

import pytest

from src.betting.stakes import StakeError, daily_cap, fixed_stake, parlay_stake, round_to_10, single_stake
from src.config import load_config


def settings(project, **env: str):
    return load_config(project, environ={f"PS5_{k.upper()}": v for k, v in env.items()}).settings


def test_rounding_goes_to_the_nearest_10_pesos() -> None:
    assert round_to_10(100) == 100
    assert round_to_10(72.5) == 70
    assert round_to_10(75) == 80  # a half goes up, never to the even ten
    assert round_to_10(104.99) == 100
    assert round_to_10(115) == 120


@pytest.mark.parametrize(("start", "stake"), [("10000", 100), ("7000", 70), ("12000", 120), ("7250", 70),
                                              ("7550", 80)])
def test_the_fixed_stake_is_one_percent_of_the_start(project, start: str, stake: int) -> None:
    s = settings(project, bankroll_starting_php=start)
    assert single_stake(s) == stake
    assert parlay_stake(s) == stake  # the parlay's share is also 1%


def test_the_stake_never_goes_below_the_books_minimum(project) -> None:
    assert fixed_stake(settings(project, bankroll_starting_php="400")) == 10  # 1% = 4 PHP -> 0 -> the 10 PHP minimum
    assert fixed_stake(settings(project, money_min_bet_php="150")) == 150


def test_kelly_waits_for_version_2(project) -> None:
    s = settings(project, money_staking="kelly")
    with pytest.raises(StakeError, match="version 2"):
        single_stake(s)
    with pytest.raises(StakeError, match="version 2"):
        parlay_stake(s)


def test_the_daily_cap_is_six_percent_of_the_current_bankroll(project) -> None:
    s = settings(project)
    assert daily_cap(s, 10000) == pytest.approx(600)
    assert daily_cap(s, 8000) == pytest.approx(480)
    assert daily_cap(s, -50) == 0
