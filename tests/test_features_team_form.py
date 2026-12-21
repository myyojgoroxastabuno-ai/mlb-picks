"""Tests for src/features/team_form.py: Elo, run difference, splits, rest, travel and Pythagorean win rate."""

from __future__ import annotations

import math
from datetime import date, timedelta

import pytest

from src.config import Config
from src.features.shrink import League, blend
from src.features.spec import columns
from src.features.team_form import FEATURES, TeamForm, elo_chance, mov_multiplier, utc_offset_hours
from src.features.timeline import GameInfo, GameResult, Lookups, Values, VenueInfo, walk
from tests.features_helpers import info, result

DAY = date(2024, 6, 1)
PARKS = Lookups(venues={10: VenueInfo(10, 20, "open", "America/New_York"),
                        11: VenueInfo(11, 300, "open", "America/Los_Angeles"),
                        12: VenueInfo(12, 50, "open", None)})


def run(config: Config, results: list[GameResult], targets: list[GameInfo]) -> dict[str, Values]:
    league = League(PARKS, config.settings.features.shrink.league_bf)
    groups = [league, TeamForm(config.settings, PARKS, league)]
    return dict((g.game_id, v) for g, v in walk(results, [*(r.info for r in results), *targets], groups))


def test_every_feature_is_made(config: Config) -> None:
    values = run(config, [], [info("T", DAY)])["T"]
    assert sorted(values) == sorted(columns(FEATURES))


def test_elo_moves_more_for_big_wins_and_upsets(config: Config) -> None:
    first = info("G1", DAY)
    values = run(config, [result(first, 2, 3)], [info("T", DAY + timedelta(days=1))])
    start = values["G1"]
    assert start["home_elo"] == start["away_elo"] == 1500
    assert start["elo_home_win_prob"] == pytest.approx(elo_chance(1500, 1500, 24.0))
    expected_change = 4.0 * mov_multiplier(1, 24.0) * (1 - elo_chance(1500, 1500, 24.0))
    assert values["T"]["home_elo"] == pytest.approx(1500 + expected_change)
    assert values["T"]["away_elo"] == pytest.approx(1500 - expected_change)
    assert mov_multiplier(6, 0) > mov_multiplier(1, 0)  # a 6-run win counts more than a 1-run win
    assert mov_multiplier(3, 200) < mov_multiplier(3, -200)  # and an upset more than the favorite winning
    assert mov_multiplier(1, 0) == pytest.approx(math.log(2))


def test_no_home_field_at_a_neutral_site_and_ratings_carry_over_between_seasons(config: Config) -> None:
    neutral = run(config, [], [info("N", DAY, neutral_site=True)])["N"]
    assert neutral["elo_home_win_prob"] == pytest.approx(0.5)
    wins = [result(info(f"W{n}", date(2023, 5, 1) + timedelta(days=n)), 0, 9) for n in range(30)]
    values = run(config, wins, [info("NEXT", date(2024, 4, 1))])
    end_2023 = run(config, wins, [info("LATE", date(2023, 9, 30))])["LATE"]["home_elo"]
    assert values["NEXT"]["home_elo"] == pytest.approx(1500 + 0.67 * (end_2023 - 1500))


def test_run_difference_rest_and_a_doubleheader_share_the_same_past(config: Config) -> None:
    games = [result(info(f"G{n}", DAY + timedelta(days=n)), 1, 1 + n % 4) for n in range(12)]  # home wins most
    day = DAY + timedelta(days=13)
    targets = [info("D1", day, game_number=1), info("D2", day, game_number=2)]
    values = run(config, games, targets)
    assert values["D1"] == values["D2"]
    diffs = [n % 4 for n in range(12)][-10:]  # the home team's margins in its last 10 games
    assert values["D1"]["home_run_diff_l10"] == pytest.approx(blend(sum(diffs) / 10, 10, 0.0, 20))
    assert values["D1"]["home_rest_days"] == 2  # its last game was 2 days before
    assert values["D1"]["home_split_win_pct"] > 0.5 > values["D1"]["away_split_win_pct"]
    assert values["D1"]["home_pythag"] > 0.5 > values["D1"]["away_pythag"]


def test_time_zones_crossed(config: Config) -> None:
    west = result(info("W", DAY, away=1, home=3, venue_id=11), 2, 1)  # team 1 plays in Los Angeles
    values = run(config, [west], [info("E", DAY + timedelta(days=1), venue_id=10),  # then in New York
                                  info("LATER", DAY + timedelta(days=6), venue_id=10),
                                  info("UNKNOWN", DAY + timedelta(days=1), venue_id=12)])
    assert values["E"]["away_tz_shift"] == 3.0  # moved 3 zones east
    assert values["LATER"]["away_tz_shift"] == 0.0  # 6 days later: rested
    assert values["UNKNOWN"]["away_tz_shift"] is None
    assert values["E"]["away_rest_days"] == 1 and values["E"]["home_rest_days"] is None
    assert utc_offset_hours("America/New_York", date(2024, 1, 15)) == -5.0
