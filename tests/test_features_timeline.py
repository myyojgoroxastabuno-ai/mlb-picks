"""Tests for src/features/timeline.py: the date-by-date walk that keeps the future out."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session

from src.config import Config
from src.data.backfill import team_rows
from src.data.link import apply_links, link_games
from src.data.mlb_api import parse_schedule, played_games
from src.data.retrosheet import read_season
from src.data.tables import replace_season, replace_teams, save_players
from src.data.teams import TeamCodes
from src.db import open_databases
from src.features.timeline import GameInfo, GameResult, Values, load_history, walk
from tests.features_helpers import info, result
from tests.helpers import REPO, SAMPLES, make_retrosheet_zip, sample_player_ids


class Seen:
    """A feature group that only counts the games it has been shown."""

    def __init__(self) -> None:
        self.games: list[str] = []

    def values(self, game: GameInfo) -> Values:
        return {"seen": float(len(self.games))}

    def add(self, result: GameResult) -> None:
        self.games.append(result.info.game_id)


def test_a_game_sees_only_games_finished_on_earlier_dates() -> None:
    d1, d2, d3 = date(2024, 4, 1), date(2024, 4, 2), date(2024, 4, 3)
    games = [info("A", d1), info("B", d2), info("C", d2, game_number=1), info("D", d2, game_number=2),
             info("E", d3)]
    seen = Seen()
    rows = {g.game_id: v["seen"] for g, v in walk([result(g, 1, 2) for g in games], games, [seen])}
    assert rows == {"A": 0, "B": 1, "C": 1, "D": 1, "E": 4}  # both doubleheader games get the same past


def test_a_suspended_game_counts_only_once_it_has_ended() -> None:
    d1, d2, d3, d4 = date(2024, 6, 1), date(2024, 6, 2), date(2024, 6, 3), date(2024, 6, 4)
    suspended = info("S", d1)
    games = [suspended, info("X", d2), info("Y", d3), info("Z", d4)]
    results = [result(suspended, 3, 4, known_on=d3), result(games[1], 1, 0), result(games[2], 2, 5),
               result(games[3], 0, 1)]
    seen = Seen()
    rows = {g.game_id: v["seen"] for g, v in walk(results, games, [seen])}
    assert rows == {"S": 0, "X": 0, "Y": 1, "Z": 3}  # the game ending on June 3 is unknown on June 3


def test_walk_stops_after_the_chosen_date_and_takes_games_with_no_result_yet() -> None:
    d1, d2 = date(2024, 5, 1), date(2024, 5, 2)
    past = [info("P", d1)]
    today = info("T", d2)  # a live game: no result
    rows = list(walk([result(past[0], 4, 1)], [*past, today, info("LATER", date(2024, 5, 9))], [Seen()], until=d2))
    assert [(g.game_id, v["seen"]) for g, v in rows] == [("P", 0), ("T", 1)]


def test_the_history_loads_with_its_pitchers_and_batting(config: Config, tmp_path: Path) -> None:
    teams = TeamCodes.load(REPO)
    season = read_season(make_retrosheet_zip(tmp_path), 2021, teams, sample_player_ids())
    schedule = played_games(parse_schedule(json.loads((SAMPLES / "mlb" / "schedule_2021.json").read_text())))
    apply_links(season.games, link_games(season.games, schedule), 10)
    dbs = open_databases(config)
    with Session(dbs.history) as session, session.begin():
        replace_season(session, season)
        save_players(session, season.players.values())
        replace_teams(session, 2021, team_rows(season, teams, 2021))
    results, lookups = load_history(dbs.history)
    dbs.dispose()
    assert len(results) == len(season.games)
    game = next(r for r in results if r.info.game_id == "NYA202104010")
    assert (game.away.runs, game.home.runs) == (3, 5) and game.home.won is True
    assert any(p.player_id == game.info.home_starter_id and p.seq == 1 for p in game.pitchers)
    assert game.home.pa > 0 and game.home.ab > 0
    suspended = next(r for r in results if r.info.game_id == "ANA202106010")
    assert suspended.known_on == date(2021, 6, 2) and suspended.info.us_date == date(2021, 6, 1)
    assert lookups.throws  # the sample's players have throwing hands
