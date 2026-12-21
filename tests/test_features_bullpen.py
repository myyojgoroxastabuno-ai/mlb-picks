"""Tests for src/features/bullpen.py: bullpen quality and tiredness."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from src.config import Config
from src.features.bullpen import FEATURES, Bullpens
from src.features.shrink import DEFAULTS, League
from src.features.spec import columns
from src.features.timeline import GameInfo, GameResult, Lookups, Values, walk
from tests.features_helpers import info, pline, result

DAY = date(2024, 6, 15)


def run(config: Config, results: list[GameResult], target: GameInfo) -> Values:
    league = League(Lookups(), config.settings.features.shrink.league_bf)
    rows = dict((g.game_id, v) for g, v in walk(results, [*(r.info for r in results), target],
                                                 [league, Bullpens(config.settings, league)]))
    return rows[target.game_id]


def relief_game(days_ago: int, outings: list[tuple[int, int, int]], n: int = 0) -> GameResult:
    """A game for team 2 (home), days_ago before DAY, with these relief outings: (pitcher, outs, batters)."""
    game = info(f"G{days_ago}{n}", DAY - timedelta(days=days_ago), away_sp=500 + days_ago, home_sp=600 + days_ago)
    lines = [pline(500 + days_ago, 1), pline(600 + days_ago, 2)]
    lines += [pline(pid, 2, seq=2 + i, outs=outs, bf=bf, h=1, hr=0, r=0, bb=0, k=1)
              for i, (pid, outs, bf) in enumerate(outings)]
    return result(game, 2, 3, tuple(lines))


def test_every_feature_is_made_for_both_bullpens(config: Config) -> None:
    assert sorted(run(config, [], info("T", DAY))) == sorted(columns(FEATURES))


def test_a_bullpen_with_no_history_gets_the_league_numbers(config: Config) -> None:
    values = run(config, [], info("T", DAY))
    assert values["home_bp_fip_30d"] == pytest.approx(DEFAULTS["fip"])
    assert values["home_bp_ra9_30d"] == pytest.approx(DEFAULTS["ra9"])
    assert values["home_bp_bf_3d"] == 0 and values["home_bp_top3_pitched_yesterday"] == 0


def test_tiredness_counts_batters_faced_by_day_and_the_top_relievers(config: Config) -> None:
    results = [
        relief_game(1, [(11, 3, 5), (12, 6, 4)]),  # yesterday: relievers 11 and 12
        relief_game(2, [(13, 9, 6)]),
        relief_game(4, [(11, 6, 3)]),
        relief_game(6, [(14, 3, 8)]),
        relief_game(20, [(11, 6, 4), (12, 3, 4), (13, 3, 4)]),
        relief_game(40, [(15, 27, 40)]),  # too long ago to count
    ]
    values = run(config, results, info("T", DAY))
    assert (values["home_bp_bf_1d"], values["home_bp_bf_3d"], values["home_bp_bf_5d"]) == (9, 15, 18)
    # last 30 days' relief outs: 11 -> 15, 13 -> 12, 12 -> 9, 14 -> 3; the top 3 are 11, 13 and 12
    assert values["home_bp_top3_pitched_yesterday"] == 2  # 11 and 12 pitched yesterday
    assert values["away_bp_bf_5d"] == 0  # the starters don't count as relievers


def test_a_great_month_pulls_the_bullpen_below_the_league(config: Config) -> None:
    great = [relief_game(d, [(20 + d, 9, 9)]) for d in range(1, 29)]  # 3 perfect innings a day, a strikeout each
    values = run(config, great, info("T", DAY))
    assert values["home_bp_fip_30d"] < values["away_bp_fip_30d"]
    assert values["home_bp_ra9_30d"] < values["away_bp_ra9_30d"]
