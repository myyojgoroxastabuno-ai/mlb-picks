"""Tests for src/data/checks.py, on the made-up season stored in a throwaway database."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from src.config import Config, load_config
from src.data import checks
from src.data.backfill import team_rows
from src.data.checks import check_players, check_season, render_report
from src.data.link import apply_links, link_games
from src.data.mlb_api import parse_schedule, played_games
from src.data.retrosheet import read_season
from src.data.tables import Game, Linescore, LineupSlot, replace_season, replace_teams, save_players
from src.data.teams import TeamCodes
from src.db import Databases, open_databases
from tests.helpers import REPO, SAMPLES, make_retrosheet_zip, sample_player_ids


@pytest.fixture
def small_config(project: Path) -> Config:
    """Settings for a made-up season of 4 regular-season games."""
    return load_config(project, environ={"PS5_DATA_CHECKS_REGULAR_SEASON_GAMES": "4"})


@pytest.fixture
def dbs(small_config: Config, tmp_path: Path) -> Iterator[Databases]:
    teams = TeamCodes.load(REPO)
    season = read_season(make_retrosheet_zip(tmp_path), 2021, teams, sample_player_ids())
    schedule = played_games(parse_schedule(json.loads((SAMPLES / "mlb" / "schedule_2021.json").read_text())))
    apply_links(season.games, link_games(season.games, schedule), 10)
    databases = open_databases(small_config)
    with Session(databases.history) as session, session.begin():
        replace_season(session, season)
        save_players(session, season.players.values())
        replace_teams(session, 2021, team_rows(season, teams, 2021))
    yield databases
    databases.dispose()


def texts(result: checks.SeasonCheck, level: str = "problem") -> list[str]:
    return [f.text for f in result.findings if f.level == level]


def run(dbs: Databases, config: Config, season: int = 2021) -> checks.SeasonCheck:
    with Session(dbs.history) as session:
        return check_season(session, season, config.settings)


def test_the_made_up_season_passes_the_game_checks(dbs: Databases, small_config: Config) -> None:
    result = run(dbs, small_config)
    assert (result.regular_games, result.expected_games, result.postseason_games) == (4, 4, 1)
    assert (result.seven_inning_games, result.extra_inning_games, result.suspended_games) == (2, 1, 1)
    assert result.unlinked_games == 0
    assert texts(result) == ["6 teams played regular-season games, expected 30"]  # it's a tiny made-up season


def test_runs_by_inning_that_dont_add_up_are_found(dbs: Databases, small_config: Config) -> None:
    with Session(dbs.history) as session, session.begin():
        session.execute(update(Linescore).where(Linescore.game_id == "NYA202104010", Linescore.team_id == 147,
                                                Linescore.inning == 1).values(runs=4))
    result = run(dbs, small_config)
    finding = next(f for f in result.problems if f.text.startswith("runs by inning"))
    assert finding.examples == ["NYA202104010 (team 147: 5 runs, innings add to 8)"]


def test_missing_starters_and_lineup_spots_are_found(dbs: Databases, small_config: Config) -> None:
    with Session(dbs.history) as session, session.begin():
        session.execute(update(Game).where(Game.game_id == "SLN202105051").values(home_starter_id=None))
        session.execute(update(Game).where(Game.game_id == "SLN202105052").values(away_starter_id=12345))
        session.execute(delete(LineupSlot).where(LineupSlot.game_id == "HOU202110260", LineupSlot.batting_order == 9))
    result = run(dbs, small_config)
    by_text = {f.text: f.examples for f in result.problems}
    assert by_text["games without both starting pitchers"] == ["SLN202105051"]
    assert by_text["starting pitchers without a pitching line as their team's first pitcher"] == ["SLN202105052"]
    assert by_text["games without two full starting lineups (9 batters each)"] == ["HOU202110260 (16 batters)"]


def test_seven_innings_outside_2020_and_2021_is_a_problem(dbs: Databases, small_config: Config) -> None:
    with Session(dbs.history) as session, session.begin():
        session.execute(update(Game).where(Game.game_id == "NYA202104010").values(scheduled_innings=7))
    result = run(dbs, small_config)
    assert "games with unexpected scheduled innings" in texts(result)
    assert "NYA202104010 (7)" in next(f for f in result.problems if "scheduled innings" in f.text).examples


def test_a_game_stored_twice_under_two_ids_is_a_problem(dbs: Databases, small_config: Config) -> None:
    with Session(dbs.history) as session, session.begin():  # the same game again, with home and away swapped
        game = session.get(Game, "NYA202104010")
        copy = {c.key: getattr(game, c.key) for c in Game.__table__.columns}
        session.add(Game(**{**copy, "game_id": "BOS202104010", "game_pk": None, "home_team_id": 111,
                            "away_team_id": 147}))
    result = run(dbs, small_config)
    finding = next(f for f in result.problems if f.text.startswith("teams with two games"))
    assert finding.examples == ["BOS202104010", "NYA202104010"]


def test_counts_far_from_expected_are_a_problem(project: Path, dbs: Databases) -> None:
    normal = load_config(project, environ={})
    result = run(dbs, normal)
    assert "4 regular-season games, expected about 2,430 (between 2,426 and 2,432)" in texts(result)


def test_a_count_off_by_a_little_names_the_teams_that_explain_it(project: Path, dbs: Databases) -> None:
    config = load_config(project, environ={"PS5_DATA_CHECKS_REGULAR_SEASON_GAMES": "5"})  # one game never made up
    finding = next(f for f in run(dbs, config).findings if "instead of 5" in f.text)
    assert finding.level == "note"
    assert finding.text.startswith("4 regular-season games instead of 5. A team under 2 lost a game")
    assert finding.examples == ["ANA played 1", "BOS played 1", "NYA played 1", "SEA played 1"]


def test_seven_innings_on_the_day_a_suspended_game_finished_is_fine(dbs: Databases, small_config: Config) -> None:
    with Session(dbs.history) as session, session.begin():  # game 2 is now the day's only game, so number 0
        session.execute(update(Game).where(Game.game_id == "SLN202105052").values(game_number=0))
    assert "games with unexpected scheduled innings" in texts(run(dbs, small_config))
    with Session(dbs.history) as session, session.begin():  # ...unless the same teams finished an earlier game
        session.execute(update(Game).where(Game.game_id == "SLN202105051").values(
            us_date=date(2021, 5, 4), completed_us_date=date(2021, 5, 5)))
    assert "games with unexpected scheduled innings" not in texts(run(dbs, small_config))


def test_an_empty_season_is_a_problem(dbs: Databases, small_config: Config) -> None:
    assert texts(run(dbs, small_config, 2019)) == ["no games stored for this season"]


def test_shortened_games_are_a_note(dbs: Databases, small_config: Config) -> None:
    with Session(dbs.history) as session, session.begin():
        session.execute(update(Game).where(Game.game_id == "NYA202104010").values(innings_played=6))
    result = run(dbs, small_config)
    assert result.shortened_games == 1
    assert any(f.text.startswith("games ended early") for f in result.findings if f.level == "note")


def test_players_with_temporary_ids_are_listed(dbs: Databases) -> None:
    with Session(dbs.history) as session:
        findings = check_players(session)
    assert "Test Sea-H (seaht001)" in findings[0].examples
    assert findings[0].count == 1


def test_the_report_has_a_row_per_season_and_every_finding(dbs: Databases, small_config: Config) -> None:
    with Session(dbs.history) as session:
        results = [check_season(session, 2021, small_config.settings), check_season(session, 2019,
                                                                                    small_config.settings)]
        general = check_players(session)
    text = render_report(results, general, {"Ballparks missing facts": []}, made_on=date(2026, 12, 21))
    assert text.startswith("# Data report, 2026-12-21\n\n2 of 2 seasons have a problem")
    assert "| 2021 | 4 | 4 | 1 | 2 | 1 | 0 | 1 | " in text
    assert "- **Problem:** no games stored for this season" in text
    assert "## Ballparks missing facts\n\n- Nothing to report." in text
    assert "seaht001" in text


def test_a_finding_lists_ten_examples_then_counts_the_rest() -> None:
    finding = checks.Finding("note", "many", [str(i) for i in range(10)], 25)
    assert finding.line() == "many: 0, 1, 2, 3, 4, 5, 6, 7, 8, 9 and 15 more"
