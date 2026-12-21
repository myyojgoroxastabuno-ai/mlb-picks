"""Tests for src/features/park_weather.py: park factor, roof, elevation and the day-ahead weather."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from src.config import Config
from src.features.park_weather import FEATURES, ParksAndWeather
from src.features.shrink import League, blend
from src.features.spec import columns
from src.features.timeline import GameInfo, GameResult, Lookups, Values, VenueInfo, WeatherInfo, walk
from tests.features_helpers import info, result

DAY = date(2024, 8, 1)
LOOKUPS = Lookups(
    venues={10: VenueInfo(10, 5200, "open", "America/Denver"), 20: VenueInfo(20, 100, "dome", "America/Chicago"),
            30: VenueInfo(30, 40, "open", "Europe/London")},
    weather={"T": WeatherInfo("open", 31.5, -6.0, 14.2), "DOME": WeatherInfo("closed", 22.0, 0.0, 0.0)},
)


def run(config: Config, results: list[GameResult], targets: list[GameInfo]) -> dict[str, Values]:
    league = League(LOOKUPS, config.settings.features.shrink.league_bf)
    groups = [league, ParksAndWeather(config.settings, LOOKUPS, league)]
    return dict((g.game_id, v) for g, v in walk(results, [*(r.info for r in results), *targets], groups))


def test_every_feature_is_made_and_weather_is_for_totals_only(config: Config) -> None:
    values = run(config, [], [info("T", DAY)])["T"]
    assert sorted(values) == sorted(columns(FEATURES))
    assert {f.name for f in FEATURES if f.markets == ("total",)} == {"temperature_c", "wind_out_kmh", "rain_mm"}


def test_a_hitters_park_from_home_and_road_games(config: Config) -> None:
    results = []
    for n in range(30):  # team 2 at home in park 10: 12 runs a game; on the road: 8
        day = DAY - timedelta(days=2 * n + 2)
        results.append(result(info(f"H{n}", day, away=3, home=2, venue_id=10), 6, 6 if n % 2 else 7))
        road = info(f"R{n}", day - timedelta(days=1), away=2, home=4, venue_id=99)
        results.append(result(road, 4, 4 if n % 2 else 5))
    values = run(config, results, [info("T", DAY, away=5, home=2, venue_id=10)])["T"]
    home_rpg = sum(12 if n % 2 else 13 for n in range(30)) / 30
    road_rpg = sum(8 if n % 2 else 9 for n in range(30)) / 30
    k = config.settings.features.shrink.park_games
    assert values["park_factor"] == pytest.approx(blend(home_rpg / road_rpg, 30, 1.0, k))
    assert values["park_factor"] > 1.05
    assert values["park_elevation_ft"] == 5200 and values["park_dome"] == 0.0


def test_a_one_off_venue_gets_a_neutral_park_factor(config: Config) -> None:
    normal = [result(info(f"N{n}", DAY - timedelta(days=n + 2), venue_id=99), 4, 4) for n in range(20)]
    first = result(info("L1", DAY - timedelta(days=1), venue_id=30, neutral_site=True), 15, 12)  # a slugfest
    values = run(config, [*normal, first], [info("L2", DAY, venue_id=30, neutral_site=True),
                                            info("NEW", DAY, venue_id=77)])
    assert values["L1"]["park_factor"] == 1.0  # nothing known yet
    assert 1.0 < values["L2"]["park_factor"] < 1.05  # one game barely moves it
    assert values["NEW"]["park_factor"] == 1.0 and values["NEW"]["park_dome"] is None  # a park we know nothing about
    assert values["L2"]["neutral_site"] == 1.0


def test_weather_values_rain_cap_and_missing_forecasts(config: Config) -> None:
    values = run(config, [], [info("T", DAY), info("DOME", DAY, venue_id=20), info("OLD", date(2019, 7, 1))])
    assert (values["T"]["temperature_c"], values["T"]["wind_out_kmh"]) == (31.5, -6.0)
    assert values["T"]["rain_mm"] == config.settings.features.rain_cap_mm  # 14.2 mm counts as 10
    assert values["DOME"]["park_dome"] == 1.0 and values["DOME"]["wind_out_kmh"] == 0.0
    assert values["OLD"]["temperature_c"] is None and values["OLD"]["rain_mm"] is None  # missing, never zeros
