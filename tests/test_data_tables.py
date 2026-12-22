"""Tests for src/data/tables.py: the history tables and how rows are saved into them."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from src.config import Config
from src.data import tables
from src.data.tables import (
    BattingLine,
    Game,
    GameRows,
    Linescore,
    LineupSlot,
    PitchingLine,
    Player,
    Team,
    TeamGame,
    Weather,
    forget_loads,
    loaded_parts,
    mark_loaded,
    replace_games,
    replace_season,
    replace_teams,
    save_players,
)
from src.db import Databases, open_databases


@pytest.fixture
def dbs(config: Config) -> Databases:
    databases = open_databases(config)
    yield databases
    databases.dispose()


def one_game(season: int, game_id: str, us_date: date, away_runs: int = 2, home_runs: int = 3) -> GameRows:
    """A season holding one game, with one row in every table, like a source would hand over."""
    rows = GameRows(season)
    rows.games.append({
        "game_id": game_id, "game_pk": None, "season": season, "us_date": us_date, "completed_us_date": None,
        "game_number": 0, "game_type": "R", "away_team_id": 111, "home_team_id": 147, "venue_id": None,
        "retro_park_id": "NYC21", "neutral_site": None, "first_pitch_utc": None, "day_night": "night",
        "scheduled_innings": 9, "innings_played": 9, "uses_dh": True, "extra_runner_rule": season >= 2020,
        "home_bats_first": False,
        "away_runs": away_runs, "home_runs": home_runs, "away_starter_id": 1, "home_starter_id": 2,
        "source": "retrosheet",
    })
    for team_id, runs in ((111, away_runs), (147, home_runs)):
        rows.linescores.append({"game_id": game_id, "team_id": team_id, "inning": 1, "runs": runs})
        rows.team_games.append({"game_id": game_id, "team_id": team_id, "side": "home" if team_id == 147 else "away",
                                "opponent_id": 258 - team_id, "runs": runs, "won": runs == max(away_runs, home_runs)})
        rows.lineups.append({"game_id": game_id, "team_id": team_id, "batting_order": 1, "player_id": team_id * 10,
                             "position": 8})
        rows.batting_lines.append({"game_id": game_id, "player_id": team_id * 10, "team_id": team_id, "pa": 4,
                                   "h": 1})
    rows.pitching_lines.append({"game_id": game_id, "player_id": 1, "team_id": 111, "seq": 1, "outs": 24})
    rows.pitching_lines.append({"game_id": game_id, "player_id": 2, "team_id": 147, "seq": 1, "outs": 27})
    return rows


def count(session: Session, model: Any) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def save(dbs: Databases, rows: GameRows) -> None:
    with Session(dbs.history) as session, session.begin():
        replace_season(session, rows)


def test_the_history_database_gets_every_table(dbs: Databases) -> None:
    names = set(inspect(dbs.history).get_table_names())
    assert {"games", "linescores", "team_games", "batting_lines", "pitching_lines", "lineups", "players", "teams",
            "venues", "id_map", "loads"} <= names
    columns = {c["name"] for c in inspect(dbs.history).get_columns("games")}
    assert {"game_pk", "us_date", "completed_us_date", "scheduled_innings", "first_pitch_utc"} <= columns


def test_saving_a_season_twice_adds_no_duplicates(dbs: Databases) -> None:
    rows = one_game(2021, "NYA202104010", date(2021, 4, 1))
    save(dbs, rows)
    save(dbs, rows)
    with Session(dbs.history) as session:
        assert count(session, Game) == 1
        assert count(session, Linescore) == count(session, TeamGame) == count(session, LineupSlot) == 2
        assert count(session, BattingLine) == count(session, PitchingLine) == 2
        game = session.get(Game, "NYA202104010")
        assert game is not None and game.us_date == date(2021, 4, 1) and game.home_runs == 3


def test_replacing_a_season_leaves_other_seasons_alone(dbs: Databases) -> None:
    save(dbs, one_game(2020, "NYA202008010", date(2020, 8, 1)))
    save(dbs, one_game(2021, "NYA202104010", date(2021, 4, 1)))
    save(dbs, one_game(2021, "NYA202104020", date(2021, 4, 2), home_runs=7))  # a corrected 2021
    with Session(dbs.history) as session:
        assert sorted(session.scalars(select(Game.game_id))) == ["NYA202008010", "NYA202104020"]
        assert count(session, Linescore) == 4


def test_a_stopped_save_leaves_the_old_season_as_it_was(dbs: Databases) -> None:
    save(dbs, one_game(2021, "NYA202104010", date(2021, 4, 1)))
    with pytest.raises(RuntimeError), Session(dbs.history) as session, session.begin():
        replace_season(session, one_game(2021, "NYA202104020", date(2021, 4, 2)))
        raise RuntimeError("the laptop went to sleep")
    with Session(dbs.history) as session:
        assert list(session.scalars(select(Game.game_id))) == ["NYA202104010"]
        assert count(session, BattingLine) == 2


def test_replacing_a_season_forgets_its_later_parts(dbs: Databases) -> None:
    with Session(dbs.history) as session, session.begin():
        mark_loaded(session, 2021, "retrosheet", 1)
        mark_loaded(session, 2021, "link", 1)
        mark_loaded(session, 2020, "link", 1)
    save(dbs, one_game(2021, "NYA202104010", date(2021, 4, 1)))
    with Session(dbs.history) as session:
        assert set(loaded_parts(session)) == {(2021, "retrosheet"), (2020, "link")}


def test_finished_parts_are_noted_updated_and_forgotten(dbs: Databases) -> None:
    with Session(dbs.history) as session, session.begin():
        mark_loaded(session, 2021, "retrosheet", 10, "first try")
        mark_loaded(session, 2021, "retrosheet", 12, "x" * 500)  # the same part again just updates it
        mark_loaded(session, 2021, "link", 12)
        mark_loaded(session, 0, "players", 99)
    with Session(dbs.history) as session:
        parts = loaded_parts(session)
        assert parts[(2021, "retrosheet")].rows == 12 and len(parts[(2021, "retrosheet")].detail) == 400
        assert parts[(2021, "retrosheet")].finished_at.tzinfo is not None
    with Session(dbs.history) as session, session.begin():
        forget_loads(session, 2021, ["link"])
    with Session(dbs.history) as session:
        assert set(loaded_parts(session)) == {(2021, "retrosheet"), (0, "players")}
    with Session(dbs.history) as session, session.begin():
        forget_loads(session, 2021)
    with Session(dbs.history) as session:
        assert set(loaded_parts(session)) == {(0, "players")}


def test_players_are_added_then_updated(dbs: Databases) -> None:
    with Session(dbs.history) as session, session.begin():
        assert save_players(session, [{"player_id": 1, "retro_id": "testa001", "name_first": "Al", "bats": "R"}]) == 1
    with Session(dbs.history) as session, session.begin():
        save_players(session, [{"player_id": 1, "retro_id": "testa001", "name_first": "Albert", "name_last": "Test",
                                "bats": "R", "throws": "L"}])
    with Session(dbs.history) as session:
        player = session.get(Player, 1)
        assert player is not None and (player.name_first, player.name_last, player.throws) == ("Albert", "Test", "L")
        assert count(session, Player) == 1
    with Session(dbs.history) as session, session.begin():  # a box score knows the name, not the hands
        save_players(session, [{"player_id": 1, "retro_id": None, "name_first": "Al", "name_last": "Test",
                                "bats": None, "throws": None}])
    with Session(dbs.history) as session:
        player = session.get(Player, 1)
        assert (player.retro_id, player.name_first, player.bats, player.throws) == ("testa001", "Al", "R", "L")


def test_a_player_with_a_temporary_id_moves_to_his_real_one(dbs: Databases) -> None:
    with Session(dbs.history) as session, session.begin():
        save_players(session, [{"player_id": -55, "retro_id": "newgu001", "name_last": "Newguy"}])
    with Session(dbs.history) as session, session.begin():
        save_players(session, [{"player_id": 700001, "retro_id": "newgu001", "name_last": "Newguy"}])
    with Session(dbs.history) as session:
        assert list(session.scalars(select(Player.player_id))) == [700001]
    with Session(dbs.history) as session, session.begin():
        assert save_players(session, []) == 0


def test_a_seasons_teams_are_replaced(dbs: Databases) -> None:
    teams = [{"team_id": 147, "retro_code": "NYA", "name": "New York Yankees", "league": "AL"},
             {"team_id": 111, "retro_code": "BOS", "name": "Boston Red Sox", "league": "AL"}]
    with Session(dbs.history) as session, session.begin():
        assert replace_teams(session, 2021, teams) == 2
        replace_teams(session, 2020, teams)
    with Session(dbs.history) as session, session.begin():
        replace_teams(session, 2021, teams[:1])
    with Session(dbs.history) as session:
        assert count(session, Team) == 3
        assert session.get(Team, (2021, 147)).retro_code == "NYA"


def test_merging_adds_only_the_games_not_there_yet() -> None:
    season = one_game(2021, "NYA202104010", date(2021, 4, 1))
    season.players[1] = {"player_id": 1}
    extra = one_game(2021, "HOU202110260", date(2021, 10, 26))
    extra.games.append(dict(season.games[0]))  # the same regular-season game, in both files
    extra.players[2] = {"player_id": 2}
    extra.skipped["allstar"] += 1
    extra.problems.append("something odd")
    assert season.merge(extra) == 1
    assert [g["game_id"] for g in season.games] == ["NYA202104010", "HOU202110260"]
    assert len(season.linescores) == 4 and len(season.pitching_lines) == 4
    assert set(season.players) == {1, 2} and season.skipped == {"allstar": 1}
    assert season.problems == ["something odd"]
    assert season.counts() == {"games": 2, "linescores": 4, "team_games": 4, "batting_lines": 4,
                               "pitching_lines": 4, "lineups": 4, "players": 2}


def test_the_season_tables_list_children_before_games() -> None:
    assert tables.SEASON_TABLES[-1] is Game
    assert all(model.__table__.c.game_id.foreign_keys for model in tables.SEASON_TABLES[:-1])


def test_one_game_can_be_added_or_replaced_without_touching_the_rest(dbs: Databases) -> None:
    save(dbs, one_game(2027, "NYA202704010", date(2027, 4, 1)))
    with Session(dbs.history) as session, session.begin():
        session.add(Weather(game_id="NYA202704010", venue_id=3313, roof="open", source="open-meteo",
                            forecast_for_utc=datetime(2027, 4, 1, 23, 5, tzinfo=UTC)))
        assert replace_games(session, one_game(2027, "NYA202704020", date(2027, 4, 2))) == 1
    with Session(dbs.history) as session, session.begin():  # the same game again, corrected: no duplicates
        replace_games(session, one_game(2027, "NYA202704010", date(2027, 4, 1), away_runs=7))
    with Session(dbs.history) as session:
        assert count(session, Game) == 2 and count(session, Linescore) == 4 and count(session, PitchingLine) == 4
        assert session.get(Game, "NYA202704010").away_runs == 7
        assert session.get(Weather, "NYA202704010") is not None  # its weather row keeps its link
