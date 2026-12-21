"""Tests for src/data/show.py: one stored game in plain words."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

import manage
from src.config import Config
from src.data.backfill import team_rows
from src.data.link import apply_links, link_games
from src.data.mlb_api import parse_schedule, played_games
from src.data.retrosheet import read_season
from src.data.show import GameNotFoundError, describe_game
from src.data.tables import Game, OddsLine, Weather, replace_season, replace_teams, save_players
from src.data.teams import TeamCodes
from src.db import Databases, open_databases
from tests.helpers import REPO, SAMPLES, make_retrosheet_zip, sample_player_ids


@pytest.fixture
def dbs(config: Config, tmp_path: Path) -> Iterator[Databases]:
    teams = TeamCodes.load(REPO)
    season = read_season(make_retrosheet_zip(tmp_path), 2021, teams, sample_player_ids())
    schedule = played_games(parse_schedule(json.loads((SAMPLES / "mlb" / "schedule_2021.json").read_text())))
    apply_links(season.games, link_games(season.games, schedule), 10)
    databases = open_databases(config)
    with Session(databases.history) as session, session.begin():
        replace_season(session, season)
        save_players(session, season.players.values())
        replace_teams(session, 2021, team_rows(season, teams, 2021))
    yield databases
    databases.dispose()


def test_a_game_by_our_id(dbs: Databases) -> None:
    with Session(dbs.history) as session:
        text = describe_game(session, "nya202104010")
    assert text.startswith("NYA202104010 (MLB game 634001): Boston Red Sox at New York Yankees\n")
    assert "US date Thu 01 Apr 2021, regular season" in text
    assert "First pitch: 7:05 AM Fri 2 Apr, Manila time" in text
    assert "Final: Boston Red Sox 3, New York Yankees 5 (9 innings)" in text
    assert "New York Yankees   1  0  0  2  0  0  2  0  x   5" in text
    assert "  New York Yankees: Test Nya-J" in text  # the starter, who didn't bat with the DH in use
    assert "  3. Test Nya-C (DH)" in text
    assert text.endswith("Compare with mlb.com: https://www.mlb.com/gameday/634001")


def test_a_game_by_mlbs_id_with_its_special_cases(dbs: Databases) -> None:
    with Session(dbs.history) as session:
        doubleheader = describe_game(session, "634003")
        suspended = describe_game(session, "ANA202106010")
    assert "game 2 of a doubleheader" in doubleheader and "(9 innings, scheduled for 7)" in doubleheader
    assert "Suspended, finished on Wed 02 Jun 2021" in suspended


def test_an_unknown_game_says_what_an_id_looks_like(dbs: Databases) -> None:
    with Session(dbs.history) as session, pytest.raises(GameNotFoundError, match="like NYA202404010"):
        describe_game(session, "XYZ202104010")


def test_the_manage_command_prints_the_game(project: Path, config: Config, dbs: Databases,
                                            monkeypatch: pytest.MonkeyPatch,
                                            capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(manage, "ROOT", project)
    assert manage.main(["game", "NYA202104010"]) == 0
    assert "Final: Boston Red Sox 3, New York Yankees 5" in capsys.readouterr().out
    assert manage.main(["game", "634999"]) == 1
    assert "No game '634999'" in capsys.readouterr().err


def test_a_game_where_the_home_team_batted_first_says_so(dbs: Databases) -> None:
    with Session(dbs.history) as session, session.begin():
        session.execute(update(Game).where(Game.game_id == "NYA202104010").values(home_bats_first=True))
    with Session(dbs.history) as session:
        text = describe_game(session, "NYA202104010")
    assert "New York Yankees batted first in its own park, so mlb.com lists Boston Red Sox as the home team" in text


def test_the_day_ahead_weather_and_the_stored_odds_show_up(dbs: Databases) -> None:
    first_pitch = datetime(2021, 4, 1, 23, 0, tzinfo=UTC)
    common: dict[str, Any] = dict(source="free_2025", event_id="aaaa0001", season=2021, us_date=date(2021, 4, 1),
                                  start_utc=first_pitch, home_team="New York Yankees", away_team="Boston Red Sox",
                                  game_id="NYA202104010", book="consensus", fair=True, kind="closing")
    with Session(dbs.history) as session, session.begin():
        session.add(Weather(game_id="NYA202104010", venue_id=3313, roof="open", forecast_for_utc=first_pitch,
                            lead_hours=24, temperature_c=5.83, humidity_pct=72.0, wind_kmh=9.2, wind_from_deg=333.0,
                            wind_out_kmh=-1.94, precip_mm=0.0, source="open-meteo"))
        session.add_all([
            OddsLine(**common, market="moneyline", outcome="home", team_id=147, price=1.8),
            OddsLine(**common, market="moneyline", outcome="away", team_id=111, price=2.25),
            OddsLine(**common, market="total", outcome="under", line=8.5, price=2.05),
            OddsLine(**common, market="total", outcome="over", line=8.5, price=1.95),
            OddsLine(**{**common, "kind": "opening"}, market="total", outcome="over", line=9.0, price=None),
        ])
    with Session(dbs.history) as session:
        text = describe_game(session, "NYA202104010")
    assert ("Weather forecast 24 hours ahead: 5.8 °C, wind 9 km/h from 333° (1.9 km/h blowing in), "
            "humidity 72%, rain 0.0 mm") in text
    assert "Odds (decimal; consensus prices have the margin taken out):" in text
    # the away team first, like the title; overs before unders
    assert ("  free_2025, consensus, closing: Boston Red Sox 2.25 / New York Yankees 1.80; "
            "total 8.5 (over 1.95, under 2.05)") in text
    assert "  free_2025, consensus, opening: total 9\n" in text  # the opening total has a line but no price
    assert text.endswith("Compare with mlb.com: https://www.mlb.com/gameday/634001")


def test_a_dome_and_a_retractable_roof_say_so(dbs: Databases) -> None:
    first_pitch = datetime(2021, 4, 1, 23, 0, tzinfo=UTC)
    with Session(dbs.history) as session, session.begin():
        session.add(Weather(game_id="NYA202104010", venue_id=3313, roof="closed", forecast_for_utc=first_pitch,
                            lead_hours=None, temperature_c=22.0, humidity_pct=50.0, wind_kmh=0.0, wind_from_deg=None,
                            wind_out_kmh=0.0, precip_mm=0.0, source="dome"))
    with Session(dbs.history) as session:
        assert "Weather: under a dome (neutral values)" in describe_game(session, "NYA202104010")
    with Session(dbs.history) as session, session.begin():
        session.execute(update(Weather).values(roof="unknown", lead_hours=24, wind_kmh=12.0, wind_from_deg=90.0,
                                               wind_out_kmh=4.0, source="open-meteo"))
    with Session(dbs.history) as session:
        text = describe_game(session, "NYA202104010")
    assert ("Weather forecast 24 hours ahead (retractable roof, open or closed unknown): 22.0 °C, "
            "wind 12 km/h from 90° (4.0 km/h blowing out), humidity 50%, rain 0.0 mm") in text


def test_a_game_without_weather_or_odds_shows_neither(dbs: Databases) -> None:
    with Session(dbs.history) as session:
        text = describe_game(session, "NYA202104010")
    assert "Weather" not in text and "Odds" not in text
