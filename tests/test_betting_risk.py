"""The stop rules fire at exactly 25% below the start and at exactly 5 losses in a row, not before."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from src.betting.risk import Risk, Settled
from src.config import Config

DAY = date(2025, 7, 4)


def bet(outcome: str, profit: float, *, kind: str = "single", hour: int = 23, game: str = "G1",
        day: date = DAY) -> Settled:
    return Settled(day, datetime(day.year, day.month, day.day, hour, 5, tzinfo=UTC), game, kind, outcome, profit)


def fresh(config: Config) -> Risk:
    return Risk.from_settings(config.settings)  # 10,000 PHP, 25%, 5 losses


def test_stop_1_fires_at_exactly_25_percent_below_the_start(config: Config) -> None:
    risk = fresh(config)
    assert risk.stop_level == 7500
    risk.settle(bet("win", 100))
    risk.settle(bet("loss", -2599))  # 7,501 PHP: 24.99% below
    assert risk.bankroll == pytest.approx(7501) and risk.paused is None
    assert risk.drop_from_start == pytest.approx(0.2499)
    risk.settle(bet("loss", -1))  # 7,500 PHP: exactly 25% below
    assert risk.stopped
    assert "25% below its start" in risk.paused
    risk.settle(bet("win", 1000))  # winning back doesn't restart picks by itself
    assert risk.stopped
    risk.restart()
    assert risk.paused is None
    assert len(risk.events) == 1


def test_stop_2_fires_at_exactly_5_losses_in_a_row(config: Config) -> None:
    risk = fresh(config)
    for _ in range(4):
        risk.settle(bet("loss", -100))
    assert risk.streak == 4 and risk.paused is None
    risk.settle(bet("loss", -100))
    assert risk.review_needed
    assert risk.paused == "5 losses in a row; picks are paused until you finish the self-review"
    risk.settle(bet("loss", -100))  # a pick placed before the pause still settles
    assert risk.streak == 6 and risk.longest_streak == 6 and len(risk.events) == 1
    risk.finish_review()
    assert risk.paused is None and risk.streak == 0


def test_a_win_resets_the_streak_and_pushes_voids_and_parlays_dont_count(config: Config) -> None:
    risk = fresh(config)
    for outcome, profit in (("loss", -100), ("loss", -100), ("push", 0), ("void", 0), ("loss", -100)):
        risk.settle(bet(outcome, profit))
    risk.settle(bet("loss", -100, kind="parlay"))
    assert risk.streak == 3  # the push, void and parlay left it alone
    risk.settle(bet("win", 95))
    assert risk.streak == 0 and risk.longest_streak == 3
    assert risk.bankroll == pytest.approx(10000 - 400 + 95)  # the parlay's loss still counts in the bankroll


def test_bets_settle_in_the_order_their_games_started(config: Config) -> None:
    risk = fresh(config)
    for n in range(3):
        risk.settle(bet("loss", -100, day=date(2025, 7, 3), game=f"P{n}"))
    # given out of order: the win came last that night, so the streak reaches 5 first
    risk.settle_all([bet("win", 90, hour=23, game="G3"), bet("loss", -100, hour=17, game="G1"),
                     bet("loss", -100, hour=20, game="G2")])
    assert risk.review_needed and risk.streak == 0 and risk.longest_streak == 5
    other = fresh(config)
    for n in range(3):
        other.settle(bet("loss", -100, day=date(2025, 7, 3), game=f"P{n}"))
    other.settle_all([bet("win", 90, hour=17, game="G1"), bet("loss", -100, hour=20, game="G2"),
                      bet("loss", -100, hour=23, game="G3")])
    assert not other.review_needed and other.streak == 2


def test_the_biggest_drop_is_measured_from_the_high_point(config: Config) -> None:
    risk = fresh(config)
    for outcome, profit in (("win", 200), ("loss", -100), ("loss", -100), ("loss", -100), ("win", 90),
                            ("loss", -100), ("loss", -100)):
        risk.settle(bet(outcome, profit))
    assert risk.peak == 10200
    assert risk.biggest_drop == pytest.approx(410)  # 10,200 down to 9,790


def test_an_unknown_outcome_is_refused() -> None:
    with pytest.raises(ValueError, match="win, loss, push, void"):
        Settled(DAY, None, "G1", "single", "half-win", 0)
