"""Tests for src/data/weather.py: day-ahead weather from Open-Meteo's archive, with the site faked."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.config import Config
from src.data import weather
from src.data.fetch import Fetcher, Reply
from src.data.tables import Weather
from src.data.weather import WeatherError, forecast_hour, known_in_time, parse_hours, wind_out
from src.db import Databases, open_databases
from tests.helpers import SAMPLES, game_row, save_games, save_venues

SAMPLE = SAMPLES / "open_meteo" / "previous_runs_fenway.json"
FENWAY, DOME, RETRACTABLE, NOWHERE = 3, 2, 4, 5


class FakeOpenMeteo:
    """Answers every request with the saved sample, and remembers what was asked."""

    def __init__(self) -> None:
        self.asked: list[dict[str, str]] = []

    def __call__(self, url: str, params: Mapping[str, str] | None, timeout: float) -> Reply:
        assert url.startswith("https://previous-runs-api.open-meteo.com/")
        self.asked.append(dict(params or {}))
        return Reply(200, SAMPLE.read_bytes())


@pytest.fixture
def dbs(config: Config) -> Iterator[Databases]:
    databases = open_databases(config)
    yield databases
    databases.dispose()


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


@pytest.fixture
def season_2024(dbs: Databases) -> Databases:
    """Six 2024 games: Fenway twice, a dome, a retractable roof, a park with no location, and no first pitch."""
    save_venues(dbs.history, [
        {"venue_id": FENWAY, "name": "Fenway Park", "latitude": 42.3467, "longitude": -71.0972, "roof": "open",
         "cf_bearing_deg": 45.0},
        {"venue_id": DOME, "name": "Test Dome", "latitude": 27.77, "longitude": -82.65, "roof": "dome"},
        {"venue_id": RETRACTABLE, "name": "Roof Park", "latitude": 33.44, "longitude": -112.07,
         "roof": "retractable", "cf_bearing_deg": 0.0},
        {"venue_id": NOWHERE, "name": "Somewhere Field", "roof": "open"},
    ])
    games = [
        game_row("BOS202407010", date(2024, 7, 1), venue_id=FENWAY, first_pitch_utc=utc("2024-07-01T23:10")),
        game_row("BOS202407020", date(2024, 7, 2), venue_id=FENWAY, first_pitch_utc=utc("2024-07-02T05:40"),
                 home_team_id=111, away_team_id=147),
        game_row("TBA202407010", date(2024, 7, 1), venue_id=DOME, first_pitch_utc=utc("2024-07-01T22:50"),
                 home_team_id=139, away_team_id=110),
        game_row("ARI202407010", date(2024, 7, 1), venue_id=RETRACTABLE, first_pitch_utc=utc("2024-07-02T01:40"),
                 home_team_id=109, away_team_id=115),
        game_row("XXX202407010", date(2024, 7, 1), venue_id=NOWHERE, first_pitch_utc=utc("2024-07-01T17:05"),
                 home_team_id=120, away_team_id=121),
        game_row("NYN202407010", date(2024, 7, 1), venue_id=FENWAY, first_pitch_utc=None,
                 home_team_id=121, away_team_id=143),
    ]
    save_games(dbs.history, 2024, games)
    save_games(dbs.history, 2023, [game_row("BOS202307010", date(2023, 7, 1), venue_id=FENWAY,
                                            first_pitch_utc=utc("2023-07-01T23:10"))])
    return dbs


def run_season(config: Config, dbs: Databases, fake: FakeOpenMeteo, season: int = 2024) -> weather.SeasonWeather:
    fetcher = Fetcher(config.path("data/raw"), transport=fake, sleep=lambda _: None)
    with Session(dbs.history) as session, session.begin():
        result = weather.load_season(session, fetcher, config, season)
        weather.save_season(session, result)
    return result


def stored(dbs: Databases) -> dict[str, Weather]:
    with Session(dbs.history) as session:
        rows = session.scalars(select(Weather)).all()
        session.expunge_all()
    return {row.game_id: row for row in rows}


# ---------------------------------------------------------------- the math


def test_wind_from_home_plate_toward_center_field_counts_as_blowing_out() -> None:
    # Fenway's center field is to the north-east (45 degrees). Wind blowing toward the
    # north-east comes FROM the south-west (225 degrees), from behind home plate.
    assert wind_out(20.0, 225.0, 45.0) == pytest.approx(20.0)
    assert wind_out(20.0, 45.0, 45.0) == pytest.approx(-20.0)  # from center field toward home plate: blowing in
    assert wind_out(20.0, 135.0, 45.0) == pytest.approx(0.0, abs=1e-9)  # straight across the field
    assert wind_out(10.0, 180.0, 0.0) == pytest.approx(10.0)  # from the south, center field due north
    assert wind_out(10.0, 345.0, 45.0) == pytest.approx(-5.0)  # 120 degrees off center field: half, blowing in
    assert wind_out(None, 225.0, 45.0) is None
    assert wind_out(20.0, 225.0, None) is None  # no center-field direction, no wind-out value


def test_the_forecast_hour_is_first_pitch_to_the_nearest_hour() -> None:
    assert forecast_hour(utc("2024-07-01T23:10")) == utc("2024-07-01T23:00")
    assert forecast_hour(utc("2024-07-01T23:40")) == utc("2024-07-02T00:00")
    assert forecast_hour(utc("2024-07-01T23:30")) == utc("2024-07-02T00:00")


def test_a_day_ahead_forecast_counts_only_if_it_was_out_by_the_prediction_moment() -> None:
    game_day = date(2024, 7, 1)
    assert known_in_time(game_day, utc("2024-07-01T17:00"))  # a 1 PM Eastern start
    assert known_in_time(game_day, utc("2024-07-02T02:00"))  # a late West Coast start: still before 06:00 UTC
    assert not known_in_time(game_day, utc("2024-07-02T06:00"))


# ---------------------------------------------------------------- Open-Meteo's replies


def test_open_meteos_reply_is_read_hour_by_hour_in_utc() -> None:
    hours = parse_hours(json.loads(SAMPLE.read_text(encoding="utf-8")))
    assert len(hours) == 48
    first = hours[utc("2024-07-01T23:00")]
    assert first == {"temperature_c": 18.4, "humidity_pct": 71.0, "wind_kmh": 13.0, "wind_from_deg": 345.0,
                     "precip_mm": 0.0}
    assert hours[utc("2024-07-02T06:00")]["temperature_c"] is None  # the sample's gap stays a gap


@pytest.mark.parametrize("change, message", [
    (lambda r: {"error": True, "reason": "Parameter hourly is invalid"}, "Parameter hourly is invalid"),
    (lambda r: {**r, "utc_offset_seconds": 3600}, "GMT"),
    (lambda r: {**r, "hourly": {k: v for k, v in r["hourly"].items() if not k.startswith("wind_speed")}},
     "wind_speed_10m_previous_day1"),
    (lambda r: {**r, "hourly": None}, "no hourly times"),
])
def test_a_strange_reply_is_refused_with_a_reason(change, message) -> None:
    reply = json.loads(SAMPLE.read_text(encoding="utf-8"))
    with pytest.raises(WeatherError, match=message):
        parse_hours(change(reply))


# ---------------------------------------------------------------- a season


def test_a_season_gets_one_download_per_outdoor_park_and_neutral_values_under_a_dome(
    config: Config, season_2024: Databases
) -> None:
    fake = FakeOpenMeteo()
    result = run_season(config, season_2024, fake)
    assert len(fake.asked) == 2  # Fenway and the retractable roof; never the dome or the park with no location
    fenway_request = next(asked for asked in fake.asked if asked["latitude"] == "42.3467")
    assert fenway_request["hourly"].split(",") == list(weather.VARIABLES)
    assert (fenway_request["start_date"], fenway_request["end_date"]) == ("2024-07-01", "2024-07-02")
    assert fenway_request["timezone"] == "GMT"

    rows = stored(season_2024)
    assert set(rows) == {"BOS202407010", "BOS202407020", "TBA202407010", "ARI202407010"}
    night = rows["BOS202407010"]
    assert night.roof == "open" and night.source == "open-meteo" and night.lead_hours == 24
    assert night.forecast_for_utc == utc("2024-07-01T23:00")
    assert (night.temperature_c, night.humidity_pct, night.wind_kmh, night.wind_from_deg) == (18.4, 71.0, 13.0, 345.0)
    assert night.wind_out_kmh == pytest.approx(-6.5)  # from 345: 120 degrees off center field, so blowing in
    assert night.precip_mm == pytest.approx(1.6)  # rain in the 3 hours after first pitch: 0.4 + 1.2 + 0.0

    dome = rows["TBA202407010"]
    assert (dome.roof, dome.source, dome.lead_hours) == ("closed", "dome", None)
    assert (dome.temperature_c, dome.humidity_pct, dome.wind_kmh, dome.wind_out_kmh, dome.precip_mm) == (
        22.0, 50.0, 0.0, 0.0, 0.0)
    assert rows["ARI202407010"].roof == "unknown"  # a retractable roof: decided too late to know
    assert rows["ARI202407010"].temperature_c is not None
    assert rows["BOS202407020"].temperature_c is None  # Open-Meteo's gap stays missing, never zero

    notes = "\n".join(result.notes)
    assert "XXX202407010: Somewhere Field (venue 5) has no location" in notes
    assert "NYN202407010: no first-pitch time" in notes
    assert "Fenway Park (venue 3): 1 games are missing some forecast values" in notes
    assert result.summary() == f"4 games with weather (1 under a dome), {len(result.notes)} notes"


def test_a_game_before_2024_gets_missing_weather_not_zeros(config: Config, season_2024: Databases) -> None:
    run_season(config, season_2024, FakeOpenMeteo())
    assert "BOS202307010" not in stored(season_2024)
    with pytest.raises(WeatherError, match="starts in 2024"):
        run_season(config, season_2024, FakeOpenMeteo(), season=2023)


def test_a_second_run_reuses_the_downloads_and_adds_no_duplicates(config: Config, season_2024: Databases) -> None:
    run_season(config, season_2024, FakeOpenMeteo())
    again = FakeOpenMeteo()
    run_season(config, season_2024, again)
    assert again.asked == []  # every park's season came from data/raw/open_meteo/
    with Session(season_2024.history) as session:
        assert session.scalar(select(func.count()).select_from(Weather)) == 4


def test_a_first_pitch_too_late_for_the_prediction_moment_gets_no_weather(config: Config, dbs: Databases) -> None:
    save_venues(dbs.history, [{"venue_id": FENWAY, "name": "Fenway Park", "latitude": 42.3, "longitude": -71.1,
                               "roof": "open", "cf_bearing_deg": 45.0}])
    save_games(dbs.history, 2024, [game_row("BOS202407010", date(2024, 7, 1), venue_id=FENWAY,
                                            first_pitch_utc=utc("2024-07-02T06:10"))])
    fake = FakeOpenMeteo()
    result = run_season(config, dbs, fake)
    assert result.rows == [] and fake.asked == []
    assert "too late for a forecast known at 07:00 UTC" in result.notes[0]


def test_reloading_a_season_from_retrosheet_clears_its_weather(config: Config, season_2024: Databases) -> None:
    run_season(config, season_2024, FakeOpenMeteo())
    save_games(season_2024.history, 2024, [game_row("BOS202407010", date(2024, 7, 1), venue_id=FENWAY)])
    assert stored(season_2024) == {}  # the reload worked despite the weather rows, and they went with the games
