"""The backtest: a tiny made-up season with profit and CLV worked out by hand, the stop rules, and no peeking."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date

import numpy as np
import pytest

from src.betting import backtest as bt_module
from src.betting.backtest import Refit, favored_side_calibration, refit, replay_season, run_backtest, summarize
from src.betting.backtest_report import bankroll_svg, bets_csv, render
from src.betting.blend import BlendWeights, Games
from src.config import Config, load_config
from tests.betting_helpers import fake_games


def tiny(rows: list[tuple[str, str, float, float, float, float]]) -> Games:
    """Games from (game_id, US date, market home chance, model home chance, home won, closing home chance)."""
    n = len(rows)
    market = np.array([r[2] for r in rows])
    return Games(game_ids=[r[0] for r in rows], seasons=np.array([int(r[1][:4]) for r in rows]),
                 dates=np.array([r[1] for r in rows], dtype="datetime64[D]"), y=np.array([r[4] for r in rows]),
                 model=np.array([r[3] for r in rows]), counted=np.ones(n, dtype=bool), market=market,
                 market_close=np.array([r[5] for r in rows]), home_price=1 / market, away_price=1 / (1 - market),
                 first_pitch=np.array([f"{r[1]}T23:{10 + i:02d}:00" for i, r in enumerate(rows)],
                                      dtype="datetime64[s]"))


@pytest.fixture
def model_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """A blend that is the model's own chance, so the tiny season's edges can be worked out by hand."""
    def model_blend(games, before, min_games, level, home_bonus=True):
        return Refit(before, 0, BlendWeights(0.0, 0.0, 1.0), "test")

    monkeypatch.setattr(bt_module, "refit", model_blend)


def test_a_tiny_season_gives_the_profit_and_clv_worked_out_by_hand(config: Config, model_only: None) -> None:
    games = tiny([
        ("AAA202506020", "2025-06-02", 0.50, 0.60, 1, 0.55),  # home 0.60 x 1.94 - 1 = +16.4%: a pick, wins
        ("BBB202506020", "2025-06-02", 0.40, 0.30, 1, 0.38),  # away 0.70 x 1.6167 - 1 = +13.2%: a pick, loses
        ("CCC202506020", "2025-06-02", 0.50, 0.51, 0, np.nan),  # home 0.51 x 1.94 - 1 = -1.1%: a price check
        ("DDD202506030", "2025-06-03", 0.50, 0.45, 0, 0.48),  # away 0.55 x 1.94 - 1 = +6.7%: a pick, wins
    ])
    run = replay_season(games, 2025, config.settings)
    assert [(b.game_id, b.side, b.won) for b in run.singles] == [
        ("AAA202506020", "home", True), ("BBB202506020", "away", False), ("DDD202506030", "away", True)]
    a, b, d = run.singles
    assert a.price == pytest.approx(1.94) and b.price == pytest.approx(round(1 / 0.6 * 0.97, 4))
    assert a.edge == pytest.approx(0.6 * 1.94 - 1)
    # profit: +94 (100 at 1.94) - 100 + 94 = +88 PHP on 300 staked
    s = summarize(run.singles)
    assert (s.bets, s.won, s.staked, s.profit) == (3, 2, 300.0, pytest.approx(88.0))
    assert s.roi.mean == pytest.approx(88 / 300)
    # CLV at the bet's price: price x the side's closing no-vig chance - 1
    assert a.clv == pytest.approx(1.94 * 0.55 - 1)
    assert b.clv == pytest.approx(b.price * 0.62 - 1)
    assert d.clv == pytest.approx(1.94 * 0.52 - 1)
    assert s.clv.mean == pytest.approx(((1.94 * 0.55 - 1) + (b.price * 0.62 - 1) + (1.94 * 0.52 - 1)) / 3)
    # the parlay: day 1's two picks, priced at the prices multiplied; it lost with the away pick
    (parlay,) = run.parlays
    assert parlay.price == pytest.approx(1.94 * b.price) and not parlay.won and parlay.profit == -100
    assert run.bankroll == [pytest.approx(10000 + 94 - 100 - 100), pytest.approx(10000 + 94 - 100 - 100 + 94)]
    assert run.price_checks == 1  # game C: the blend leans home, below 3%
    # leans: the model at least 1 point above the market (C is exactly 1 point), CLV = close - 3 PM
    assert [(x.game_id, x.side) for x in run.leans] == [
        ("AAA202506020", "home"), ("BBB202506020", "away"), ("CCC202506020", "home"), ("DDD202506030", "away")]
    assert [None if x.clv is None else round(x.clv, 4) for x in run.leans] == [0.05, 0.02, None, 0.02]
    assert run.games == 4 and run.games_with_close == 3


def test_five_losses_in_a_row_skip_the_next_game_day(config: Config, model_only: None) -> None:
    days = [f"2025-06-{d:02d}" for d in range(2, 10)]
    games = tiny([(f"AAA202506{d[-2:]}0", d, 0.5, 0.6, 0, 0.5) for d in days])  # every pick loses
    run = replay_season(games, 2025, config.settings)
    assert [str(b.us_date) for b in run.singles] == days[:5] + days[6:]  # June 7 was the self-review
    assert run.paused_days == 1
    assert run.events == ["2025-06-06: 5 losses in a row, picks paused for a self-review"]
    assert run.longest_streak == 5  # after the review the streak started again: 2 more losses, no new pause


def test_the_bankroll_stop_ends_the_seasons_betting_at_exactly_25_percent(project, model_only: None) -> None:
    # 500 PHP stakes, and a daily cap of 10% so the cap never stops a pick first
    settings = load_config(project, environ={"PS5_MONEY_FIXED_STAKE_SHARE": "0.05",
                                             "PS5_MONEY_MAX_DAILY_STAKE_SHARE": "0.10"}).settings
    days = [f"2025-06-{d:02d}" for d in range(2, 9)]
    games = tiny([(f"AAA202506{d[-2:]}0", d, 0.5, 0.6, 0, 0.5) for d in days])
    run = replay_season(games, 2025, settings)
    assert len(run.singles) == 5  # 10,000 - 5 x 500 = 7,500: exactly 25% below the start
    assert run.stopped_on == date(2025, 6, 6)
    assert run.end == 7500 and run.paused_days == 2
    assert "all picks paused" in run.events[-1]


def test_refits_only_ever_see_earlier_games() -> None:
    games = fake_games(n=6000, seasons=(2024, 2025), per_day=15)
    found = refit(games, date(2025, 6, 1), min_games=1000, level=0.95)
    assert found.games == int((games.dates < np.datetime64("2025-06-01")).sum())
    assert not found.weights.market_only
    early = refit(games, date(2024, 5, 1), min_games=1000, level=0.95)
    assert early.weights.market_only and "fewer than 1,000" in early.note
    no_bonus = refit(games, date(2025, 6, 1), min_games=1000, level=0.95, home_bonus=False)
    assert no_bonus.weights.intercept == 0.0 and found.weights.intercept != 0.0


def test_the_first_season_with_odds_waits_for_enough_earlier_games(config: Config) -> None:
    games = fake_games(n=2400, seasons=(2025,), per_day=15, weights=(0.0, 1.0, 1.2))
    run = replay_season(games, 2025, config.settings)
    first_fit = next(r for r in run.refits if not r.weights.market_only)
    assert first_fit.games >= 1000
    assert all(b.us_date >= first_fit.from_day for b in run.singles)  # no pick before the blend could be fitted
    assert run.singles  # a model this strong gets picks once the blend trusts it


def test_flat_baselines_bet_every_game(config: Config, model_only: None) -> None:
    games = tiny([("AAA202506020", "2025-06-02", 0.60, 0.6, 1, 0.6), ("BBB202506020", "2025-06-02", 0.40, 0.4, 1, 0.4)])
    run = replay_season(games, 2025, config.settings)
    assert [b.side for b in run.baselines["home"]] == ["home", "home"]
    assert [b.side for b in run.baselines["favorite"]] == ["home", "away"]
    assert [b.won for b in run.baselines["favorite"]] == [True, False]
    assert run.baselines["home"][0].price == pytest.approx(round(1 / 0.6 * 0.97, 4))


def test_the_favored_side_calibration() -> None:
    games = tiny([("A", "2025-06-02", 0.5, 0.7, 1, 0.5), ("B", "2025-06-02", 0.5, 0.2, 1, 0.5)])
    cal = favored_side_calibration(games)
    assert cal.predicted == pytest.approx((0.7 + 0.8) / 2)
    assert cal.actual == pytest.approx(0.5)  # A's home won, B's favored away side lost
    assert cal.gap == pytest.approx(0.25)


def test_a_whole_backtest_lists_seasons_waiting_for_odds_and_renders(config: Config) -> None:
    games = fake_games(n=4800, seasons=(2024, 2025), per_day=15, weights=(0.0, 1.0, 1.0), close_drift=0.5)
    games.market[games.seasons == 2024] = np.nan  # like now: only 2025 has odds
    games.home_price[games.seasons == 2024] = np.nan
    bt = run_backtest(games, [2021, 2024, 2025], config.settings, "ml-20261221-1")
    assert list(bt.runs) == [2025] and bt.waiting == [2021, 2024]
    assert set(bt.worse) == {0.04, 0.05}
    assert bt.calibration.games == 2400  # every 2025 game, with odds or not
    text = render(bt, config.settings, "Tue 22 Dec 2026, 2:00 AM, Manila", {2025: "backtest_2026-12-22_2025.svg"})
    for heading in ("## In plain words", "## Season by season", "## Parlays (tracked separately)",
                    "## Shadow leans", "## Against flat betting", "## By bet type", "## By edge size", "## By side",
                    "## If my book's prices were worse", "## The blend in the backtest", "## Stop rules",
                    "## The luck check", "## Bankroll", "## Honest notes"):
        assert heading in text
    assert "Waiting for odds (the paid month): 2021, 2024." in text
    assert "| The home team |" in text and "| The away team |" in text
    assert "![Bankroll through 2025](backtest_2026-12-22_2025.svg)" in text
    ET.fromstring(bankroll_svg(bt.runs[2025]))  # the chart is well-formed SVG
    assert bets_csv(bt).splitlines()[0] == "season,us_date,kind,game_id,side,chance,price,edge,stake,won,profit,clv"


def test_with_no_odds_at_all_the_report_says_so(config: Config) -> None:
    games = fake_games(n=300, seasons=(2025,))
    games.market[:] = np.nan
    bt = run_backtest(games, [2025], config.settings, "v")
    assert bt.runs == {} and bt.waiting == [2025]
    assert "nothing to replay" in render(bt, config.settings, "now", {})


def test_the_baselines_leans_use_the_same_rule_as_the_models(config: Config) -> None:
    from src.betting.backtest import lean_clvs

    games = fake_games(n=2400, seasons=(2025,), close_drift=0.5)
    games.baselines["elo_sp"] = games.market + 0.02  # a baseline that always likes the home side a little
    bt = run_backtest(games, [2025], config.settings, "v", what_if=())
    model_leans = [x.clv for x in bt.leans if x.clv is not None]
    assert bt.lean_comparison["model"].count == len(model_leans)
    assert bt.lean_comparison["model"].mean == pytest.approx(np.mean(model_leans))
    elo = lean_clvs(games.baselines["elo_sp"], games.market, games.market_close, 0.01)
    assert len(elo) == 2400 and bt.lean_comparison["elo_sp"].count == 2400
    text = render(bt, config.settings, "now", {})
    assert "| Elo with starters | 2,400 |" in text


def test_numbers_never_show_a_minus_zero() -> None:
    from src.betting.backtest_report import pct, points

    assert pct(-0.00001, 2) == "+0.00%"
    assert points(-0.000001) == "+0.00"
    assert pct(float("nan")) == "\u2013"
