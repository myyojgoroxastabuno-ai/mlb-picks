"""Tests for src/features/team_offense.py: team hitting against the opposing starter's hand."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from src.config import Config
from src.features.shrink import DEFAULTS, Counts, League, blend, woba
from src.features.spec import columns
from src.features.team_offense import FEATURES, Offenses
from src.features.timeline import GameInfo, GameResult, Lookups, Values, walk
from tests.features_helpers import info, result

DAY = date(2024, 7, 1)
HANDS = Lookups(throws={201: "L", 202: "R", 203: "L", 900: "R"})
HOT = dict(pa=40, ab=35, h=14, doubles=4, triples=1, hr=3, bb=4, ibb=0, hbp=1, sf=0, k=5)
COLD = dict(pa=34, ab=32, h=5, doubles=1, triples=0, hr=0, bb=2, ibb=0, hbp=0, sf=0, k=12)


def run(config: Config, results: list[GameResult], target: GameInfo, lookups: Lookups = HANDS) -> Values:
    league = League(lookups, config.settings.features.shrink.league_bf)
    rows = dict((g.game_id, v) for g, v in walk(results, [*(r.info for r in results), target],
                                                 [league, Offenses(config.settings, lookups, league)]))
    return rows[target.game_id]


def games_against(starter: int, days_ago: list[int], batting: dict[str, int]) -> list[GameResult]:
    """Team 1 (away) batting against the home team's starter on each of these days."""
    return [result(info(f"G{starter}-{d}", DAY - timedelta(days=d), away_sp=900, home_sp=starter), 3, 2,
                   away_batting=batting) for d in days_ago]


def test_every_feature_is_made_for_both_teams(config: Config) -> None:
    assert sorted(run(config, [], info("T", DAY, away_sp=900, home_sp=201))) == sorted(columns(FEATURES))


def test_a_team_with_no_history_gets_the_league_numbers(config: Config) -> None:
    values = run(config, [], info("T", DAY, away_sp=900, home_sp=201))
    assert values["away_off_woba_vs_hand_60d"] == pytest.approx(DEFAULTS["woba"])
    assert values["away_off_k_rate_vs_hand_60d"] == pytest.approx(DEFAULTS["k_rate"])


def test_only_games_against_the_same_hand_in_the_last_60_days_count(config: Config) -> None:
    results = games_against(201, [3, 10, 20], HOT) + games_against(202, [4, 11, 21], COLD)
    results += games_against(203, [75], COLD)  # a left-hander, but too long ago for the window
    vs_left = run(config, results, info("T", DAY, away_sp=900, home_sp=203))
    vs_right = run(config, results, info("T", DAY, away_sp=900, home_sp=202))
    assert vs_left["away_off_woba_vs_hand_60d"] > vs_right["away_off_woba_vs_hand_60d"]
    # by hand: the window holds the three hot games against left-handers
    k = config.settings.features.shrink.team_pa
    window = Counts({key: 3.0 * value for key, value in HOT.items()})
    season = Counts({key: 3.0 * value for key, value in HOT.items()})
    for key, value in COLD.items():
        season[key] += value  # the season so far against left-handers also has the old cold game
    league_last = DEFAULTS["woba"]  # nothing is known about 2023
    shrunk_season = blend(woba(season), season["pa"], league_last, k)
    assert vs_left["away_off_woba_vs_hand_60d"] == pytest.approx(blend(woba(window), window["pa"], shrunk_season, k))


def test_an_unknown_hand_uses_every_game(config: Config) -> None:
    results = games_against(201, [3], HOT) + games_against(202, [4], COLD)
    values = run(config, results, info("T", DAY, away_sp=900, home_sp=999))  # 999's hand isn't known
    left = run(config, results, info("T", DAY, away_sp=900, home_sp=201))
    right = run(config, results, info("T", DAY, away_sp=900, home_sp=202))
    low, high = sorted((left["away_off_woba_vs_hand_60d"], right["away_off_woba_vs_hand_60d"]))
    assert low < values["away_off_woba_vs_hand_60d"] < high
