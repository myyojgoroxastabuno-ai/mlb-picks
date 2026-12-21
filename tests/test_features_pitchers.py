"""Tests for src/features/pitchers.py: starters' rates, rest, hand, opener and little-data flags."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from src.config import Config
from src.features.pitchers import FEATURES, Starters
from src.features.shrink import DEFAULTS, League, blend, game_score
from src.features.spec import columns
from src.features.timeline import GameInfo, GameResult, Lookups, Values, walk
from tests.features_helpers import info, pline, result

START = date(2024, 4, 1)


def run(config: Config, results: list[GameResult], target: GameInfo,
        lookups: Lookups | None = None) -> Values:
    lookups = lookups or Lookups()
    league = League(lookups, config.settings.features.shrink.league_bf)
    groups = [league, Starters(config.settings, lookups, league)]
    rows = dict((g.game_id, v) for g, v in walk(results, [*(r.info for r in results), target], groups))
    return rows[target.game_id]


def test_every_feature_is_made_for_both_starters(config: Config) -> None:
    values = run(config, [], info("T", START, away_sp=101, home_sp=102))
    assert sorted(values) == sorted(columns(FEATURES))


def test_a_rookie_gets_league_numbers_and_the_little_data_flag(config: Config) -> None:
    values = run(config, [], info("T", START, away_sp=101, home_sp=102))
    for when in ("l5", "season", "last_season"):
        assert values[f"away_sp_k_rate_{when}"] == DEFAULTS["k_rate"]
    assert values["away_sp_little_data"] == 1.0
    assert values["away_sp_days_rest"] is None and values["away_sp_last_bf"] is None
    assert values["away_sp_opener"] == 0.0 and values["away_sp_throws_left"] is None
    assert values["away_sp_game_score"] == DEFAULTS["game_score"]


def test_the_last_5_starts_match_a_hand_calculation(config: Config) -> None:
    lines = [(25, 5, 2, 1), (24, 8, 1, 0), (27, 6, 3, 2), (22, 9, 0, 1), (26, 4, 2, 0), (25, 7, 1, 1)]  # bf, k, bb, hr
    results = []
    for n, (bf, k, bb, hr) in enumerate(lines):
        game = info(f"G{n}", START + timedelta(days=5 * n), away_sp=101, home_sp=200 + n)
        results.append(result(game, 2, 3, (pline(101, 1, bf=bf, k=k, bb=bb, hr=hr), pline(200 + n, 2))))
    values = run(config, results, info("T", START + timedelta(days=31), away_sp=101, home_sp=300))
    last5 = lines[1:]
    raw_k = sum(x[1] for x in last5) / sum(x[0] for x in last5)  # 34 strikeouts / 124 batters = 27.4%
    assert raw_k == pytest.approx(34 / 124)
    k = config.settings.features.shrink.starter_bf
    # His season (all 6 starts, 149 batters) leans on the league, since he has no 2023 line
    league_k = values["home_sp_k_rate_last_season"]  # a pitcher with no 2023 line gets the 2023 league rate
    season = blend(39 / 149, 149, league_k, k)
    assert values["away_sp_k_rate_season"] == pytest.approx(season)
    assert values["away_sp_k_rate_l5"] == pytest.approx(blend(raw_k, 124, season, k))
    assert values["away_sp_last_bf"] == 25 and values["away_sp_days_rest"] == 6
    assert values["away_sp_little_data"] == 1.0  # 149 batters this season and none last: under 150
    assert values["away_sp_opener"] == 0.0


def test_an_opener_and_days_of_rest(config: Config) -> None:
    results = []
    for n in range(5):  # five one-inning appearances in relief, two days apart
        game = info(f"R{n}", START + timedelta(days=2 * n), away_sp=200 + n, home_sp=300 + n)
        results.append(result(game, 1, 2, (pline(200 + n, 1), pline(101, 1, seq=2, outs=3, bf=4),
                                           pline(300 + n, 2))))
    values = run(config, results, info("T", START + timedelta(days=60), away_sp=101, home_sp=400),
                 Lookups(throws={101: "L"}))
    assert values["away_sp_opener"] == 1.0
    assert values["away_sp_days_rest"] == config.settings.features.max_rest_days  # 52 days, shown as 30
    assert values["away_sp_last_bf"] is None  # he has never started
    assert values["away_sp_throws_left"] == 1.0


def test_a_doubleheader_starter_doesnt_see_game_one(config: Config) -> None:
    first = info("D0", START, away_sp=101, home_sp=102)
    game1 = info("D1", START + timedelta(days=4), away_sp=103, home_sp=104, game_number=1)
    game2 = info("D2", START + timedelta(days=4), away_sp=105, home_sp=101, game_number=2)
    results = [result(first, 1, 0), result(game1, 2, 1, (pline(103, 1), pline(104, 2), pline(101, 2, seq=2)))]
    values = run(config, results, game2)
    assert values["home_sp_days_rest"] == 4  # from his start 4 days ago, not his relief outing in game 1


def test_game_scores_roll_toward_recent_starts(config: Config) -> None:
    game = info("G", START, away_sp=101, home_sp=102)
    line = pline(101, 1, outs=24, k=10, bb=0, h=3, r=0, hr=0)
    results = [result(game, 0, 3, (line, pline(102, 2)))]
    values = run(config, results, info("T", START + timedelta(days=5), away_sp=101, home_sp=103))
    alpha = 2 / (config.settings.features.game_score_starts + 1)
    # when his start is added, the league average already includes both of that day's starts
    league_then = (game_score(line) + game_score(pline(102, 2))) / 2
    assert values["away_sp_game_score"] == pytest.approx(league_then + alpha * (game_score(line) - league_then))
    assert values["home_sp_game_score"] == pytest.approx(league_then)  # a new pitcher starts at the league average
