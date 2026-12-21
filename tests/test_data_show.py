"""Tests for src/data/show.py: one stored game in plain words."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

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
from src.data.tables import Game, replace_season, replace_teams, save_players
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
