"""Tests for src/data/weather_forecast.py: the day-ahead forecast for today's games, with Open-Meteo faked."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.data.fetch import Fetcher
from src.data.starters_live import SlateGame
from src.data.weather_forecast import forecast_games, save_forecasts, weather_infos
from src.db import open_databases
from src.pipeline.tables import Forecast
from tests.helpers import SAMPLES, save_venues
from tests.pipeline_helpers import FakeWeb, utc

SAMPLE = SAMPLES / "open_meteo" / "previous_runs_fenway.json"
DAY = date(2024, 7, 1)


def game(game_id: str, venue: int, when: str, state: str = "scheduled") -> SlateGame:
    return SlateGame(game_id, 1, 2024, DAY, 0, "R", 110, 111, venue, False, utc(when), False, "night", 9, state,
                     state.title(), 501, 502)


def test_todays_games_get_day_ahead_forecasts_and_domes_neutral_values(config):
    import json

    dbs = open_databases(config)
    web = FakeWeb({"previous-runs-api": json.loads(SAMPLE.read_text(encoding="utf-8"))})
    try:
        save_venues(dbs.history, [
            {"venue_id": 3, "name": "Fenway Park", "latitude": 42.3467, "longitude": -71.0972, "roof": "open",
             "cf_bearing_deg": 45.0},
            {"venue_id": 2, "name": "Test Dome", "latitude": 27.77, "longitude": -82.65, "roof": "dome"},
        ])
        games = [game("BOS202407010", 3, "2024-07-01T23:10"), game("TBA202407010", 2, "2024-07-01T22:50"),
                 game("BOS202407011", 3, "2024-07-01T17:05", state="postponed")]
        fetcher = Fetcher(config.path("data/raw"), transport=web, sleep=lambda _: None)
        with Session(dbs.history) as session:
            result = forecast_games(config, session, fetcher, DAY, games)
        rows = {r["game_id"]: r for r in result.rows}
        assert set(rows) == {"BOS202407010", "TBA202407010"}  # a postponed game needs no forecast
        assert rows["BOS202407010"]["source"] == "open-meteo" and rows["BOS202407010"]["temperature_c"] is not None
        assert rows["TBA202407010"]["roof"] == "closed" and rows["TBA202407010"]["wind_out_kmh"] == 0.0
        assert len(web.calls) == 1  # one call for the one outdoor park
        assert web.calls[0][1]["hourly"].count("previous_day1") == 5
        assert (config.path("data/raw") / "open_meteo" / "live" / "2024-07-01" / "venue_3.json").exists()

        with Session(dbs.live) as session, session.begin():
            assert save_forecasts(session, DAY, result.rows, utc("2024-07-01T07:00")) == 2
        with Session(dbs.live) as session, session.begin():  # a second run replaces, never duplicates
            save_forecasts(session, DAY, result.rows, utc("2024-07-01T07:05"))
        with Session(dbs.live) as session:
            stored = session.scalars(select(Forecast)).all()
        assert len(stored) == 2 and all(f.fetched_at == utc("2024-07-01T07:05") for f in stored)
        infos = weather_infos(result.rows)
        assert infos["TBA202407010"].roof == "closed"
        assert infos["BOS202407010"].temperature_c == rows["BOS202407010"]["temperature_c"]
    finally:
        dbs.dispose()
