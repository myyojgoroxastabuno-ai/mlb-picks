"""The day's picks, price checks and parlay under the money rules."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from src.betting.edge import Offer
from src.betting.rules import DayState, plan_day
from src.config import Config

DAY = date(2025, 7, 4)


def side(game: str, edge: float, *, side: str = "home", market: str = "moneyline", chance: float = 0.5,
         market_chance: float | None = None, hour: int = 23, **changes: object) -> Offer:
    """An offer with exactly this edge at my book's price: price = (1 + edge) / chance."""
    values: dict[str, object] = {
        "game_id": game, "us_date": DAY, "market": market, "side": side, "chance": chance,
        "model_chance": chance + 0.02, "market_chance": chance - 0.02 if market_chance is None else market_chance,
        "reference_price": 1.9, "worse_by": 0.03, "book_price": round((1 + edge) / chance, 6),
        "first_pitch": datetime(2025, 7, 4, hour, 5, tzinfo=UTC),
    }
    values.update(changes)
    return Offer(**values)  # type: ignore[arg-type]


def games(*edges: float) -> list[Offer]:
    return [side(f"G{n:02d}", e) for n, e in enumerate(edges)]


def test_never_more_than_three_picks_and_the_best_edges_go_first(config: Config) -> None:
    plan = plan_day(games(0.04, 0.09, 0.031, 0.05, 0.07), config.settings, DayState(bankroll=10000))
    assert [p.offer.game_id for p in plan.picks] == ["G01", "G04", "G03"]  # 9%, 7%, 5%
    assert all(p.stake == 100 for p in plan.picks)
    assert [(o.game_id, why) for o, why in plan.skipped] == [
        ("G00", "the day already has 3 strong picks"), ("G02", "the day already has 3 strong picks")]


def test_never_a_pick_below_the_threshold(config: Config) -> None:
    plan = plan_day(games(0.029, 0.0299, 0.01), config.settings, DayState(bankroll=10000))
    assert plan.picks == [] and plan.parlay is None
    exactly = plan_day(games(0.03), config.settings, DayState(bankroll=10000))
    assert len(exactly.picks) == 1  # exactly 3% is strong


def test_two_picks_on_one_game_only_when_each_is_strong(config: Config) -> None:
    offers = [side("G01", 0.05), side("G01", 0.04, market="total", side="over"), side("G02", 0.02),
              side("G03", 0.01, market="total", side="under")]
    plan = plan_day(offers, config.settings, DayState(bankroll=10000))
    assert [(p.offer.game_id, p.offer.market) for p in plan.picks] == [("G01", "moneyline"), ("G01", "total")]
    assert plan.parlay is None  # both picks are on one game


def test_only_the_better_side_of_a_game_counts(config: Config) -> None:
    offers = [side("G01", 0.05, side="home", chance=0.55), side("G01", 0.06, side="away", chance=0.45)]
    plan = plan_day(offers, config.settings, DayState(bankroll=10000))
    assert [p.offer.side for p in plan.picks] == ["away"]


def test_a_third_pick_on_one_game_is_left_out(project) -> None:
    from src.config import load_config

    settings = load_config(project, environ={"PS5_MONEY_MAX_PICKS_PER_GAME": "1"}).settings
    offers = [side("G01", 0.05), side("G01", 0.04, market="total", side="over")]
    plan = plan_day(offers, settings, DayState(bankroll=10000))
    assert len(plan.picks) == 1
    assert plan.skipped[0][1] == "this game already has 1 picks"


def test_the_days_stakes_stay_within_six_percent(config: Config) -> None:
    # bankroll 3,000: the cap is 180 PHP, so only one 100 PHP pick fits and no parlay
    plan = plan_day(games(0.08, 0.06, 0.05), config.settings, DayState(bankroll=3000))
    assert len(plan.picks) == 1 and plan.staked == 100
    assert plan.parlay is None
    assert {why for _, why in plan.skipped} == {"the day's stakes would pass 6% of the bankroll"}
    # bankroll 4,000: the cap is 240: two picks fit, the parlay would make it 300
    two = plan_day(games(0.08, 0.06), config.settings, DayState(bankroll=4000))
    assert len(two.picks) == 2 and two.parlay is None and two.staked == 200


def test_no_picks_while_paused_or_without_starters_or_with_a_failed_health_check(config: Config) -> None:
    offers = games(0.08, 0.06)
    paused = plan_day(offers, config.settings, DayState(bankroll=10000, paused="5 losses in a row"))
    assert paused.picks == [] and paused.price_checks == [] and paused.parlay is None
    assert paused.paused == "5 losses in a row"
    unknown = plan_day([side("G01", 0.08, starters_known=False), side("G02", 0.06)], config.settings,
                       DayState(bankroll=10000))
    assert [p.offer.game_id for p in unknown.picks] == ["G02"]
    assert unknown.skipped == [(unknown.skipped[0][0], "a starting pitcher isn't known yet")]
    blocked = plan_day(offers, config.settings, DayState(bankroll=10000, blocked={"moneyline": "MLB is down"}))
    assert blocked.picks == [] and blocked.price_checks == []
    assert all("health check" in why for _, why in blocked.skipped)


def test_price_checks_are_the_best_leans_that_arent_picks(config: Config) -> None:
    offers = [side("G01", 0.05), side("G02", 0.02), side("G03", -0.01), side("G04", 0.025), side("G05", 0.0),
              side("G06", 0.029, market_chance=0.51)]  # the blend doesn't lean to G06's side (0.50 vs 0.51)
    plan = plan_day(offers, config.settings, DayState(bankroll=10000))
    assert [p.offer.game_id for p in plan.picks] == ["G01"]
    assert [c.offer.game_id for c in plan.price_checks] == ["G04", "G02", "G05"]
    # the lowest odds worth taking: 1.03 / 0.50 = 2.06
    assert all(c.min_odds == 2.06 for c in plan.price_checks)


def test_one_parlay_from_strong_picks_of_different_games(config: Config) -> None:
    offers = [side("G01", 0.05, chance=0.55), side("G01", 0.04, market="total", side="over"),
              side("G02", 0.06, chance=0.6)]
    plan = plan_day(offers, config.settings, DayState(bankroll=10000))
    assert len(plan.picks) == 3
    parlay = plan.parlay
    assert parlay is not None
    assert [leg.game_id for leg in parlay.legs] == ["G02", "G01"]  # one leg a game, never two from one game
    assert parlay.legs[1].market == "moneyline"  # G01's best pick
    assert parlay.price == pytest.approx(parlay.legs[0].price * parlay.legs[1].price)
    assert parlay.chance == pytest.approx(0.6 * 0.55)
    assert parlay.edge == pytest.approx(1.06 * 1.05 - 1, abs=1e-5)  # (1 + 6%) x (1 + 5%) - 1
    assert parlay.stake == 100 and plan.staked == 400  # within 600


def test_no_parlay_when_turned_off(project) -> None:
    from src.config import load_config

    settings = load_config(project, environ={"PS5_MONEY_PARLAY_ENABLED": "false"}).settings
    assert plan_day(games(0.05, 0.06), settings, DayState(bankroll=10000)).parlay is None


def test_ties_are_broken_by_first_pitch_then_game(config: Config) -> None:
    offers = [side("G03", 0.05, hour=20), side("G01", 0.05, hour=23), side("G02", 0.05, hour=20)]
    plan = plan_day(offers, config.settings, DayState(bankroll=10000))
    assert [p.offer.game_id for p in plan.picks] == ["G02", "G03", "G01"]


def test_an_empty_day_is_a_good_day(config: Config) -> None:
    plan = plan_day([], config.settings, DayState(bankroll=10000))
    assert plan.picks == [] and plan.price_checks == [] and plan.parlay is None and plan.staked == 0
