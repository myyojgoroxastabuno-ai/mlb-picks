"""Tests for src/features/build.py: the features table, the leakage test and the readable views."""

from __future__ import annotations

import json
import random
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import Column, Integer, MetaData, String, Table, inspect
from sqlalchemy.orm import Session

import manage
from src.config import Config
from src.data.backfill import team_rows
from src.data.link import apply_links, link_games
from src.data.mlb_api import parse_schedule, played_games
from src.data.retrosheet import read_season
from src.data.tables import replace_season, replace_teams, save_players
from src.data.teams import TeamCodes
from src.db import Databases, open_databases
from src.features import build as build_module
from src.features.build import (
    ALL_FEATURES,
    FEATURE_COLUMNS,
    Names,
    build,
    day_table,
    dictionary_markdown,
    ensure_table,
    leakage_check,
    make_groups,
    rebuild_as_of,
    stored_rows,
)
from src.features.timeline import GameInfo, GameResult, Group, Values, walk
from tests.features_helpers import fake_season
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


def full_walk(config: Config, results: list[GameResult], lookups: object) -> dict[str, Values]:
    return {g.game_id: v for g, v in walk(results, [r.info for r in results], make_groups(config.settings, lookups))}


# ---------------------------------------------------------------- the leakage rules


def test_random_games_rebuilt_from_only_what_was_known_match_exactly(config: Config) -> None:
    results, lookups = fake_season()
    full = full_walk(config, results, lookups)
    by_day: dict[date, list[GameInfo]] = defaultdict(list)
    for result in random.Random(1).sample(results, 30):
        by_day[result.info.us_date].append(result.info)
    for games in by_day.values():
        rebuilt = rebuild_as_of(config, results, lookups, games)
        for game in games:
            assert rebuilt[game.game_id] == full[game.game_id], game.game_id


def test_adding_later_games_never_changes_earlier_ones(config: Config) -> None:
    results, lookups = fake_season()
    cut = date(2024, 4, 25)
    full = full_walk(config, results, lookups)
    early = [r for r in results if r.known_on < cut]
    targets = [r.info for r in results if r.info.us_date <= cut]
    partial = {g.game_id: v for g, v in walk(early, targets, make_groups(config.settings, lookups))}
    assert partial and all(partial[game_id] == full[game_id] for game_id in partial)


def test_both_games_of_a_doubleheader_get_the_same_past(config: Config) -> None:
    results, lookups = fake_season()
    full = full_walk(config, results, lookups)
    first, second = sorted((r.info for r in results if r.info.game_number), key=lambda g: g.game_number)
    assert (first.us_date, first.away_team_id) == (second.us_date, second.away_team_id)
    team_level = ("elo", "run", "split", "rest", "tz", "pythag", "bp")  # features about teams, not starters
    same_past = [c for c in FEATURE_COLUMNS
                 if c.split("_")[:2][-1] in team_level or c in ("elo_home_win_prob", "park_factor")]
    assert len(same_past) > 20
    assert {c: full[first.game_id][c] for c in same_past} == {c: full[second.game_id][c] for c in same_past}


def leaky_walk(results: Iterable[GameResult], targets: Iterable[GameInfo], groups: Sequence[Group],
               until: date | None = None) -> Iterator[tuple[GameInfo, Values]]:
    """A broken walk that reveals each day's results before making that day's features."""
    by_day: dict[date, list[GameResult]] = defaultdict(list)
    for result in results:
        by_day[result.known_on].append(result)
    wanted: dict[date, list[GameInfo]] = defaultdict(list)
    for game in targets:
        wanted[game.us_date].append(game)
    for day in sorted(set(by_day) | set(wanted)):
        for result in by_day.get(day, []):
            for group in groups:
                group.add(result)
        for game in wanted.get(day, []):
            values: Values = {}
            for group in groups:
                values.update(group.values(game))
            yield game, values


def test_the_leakage_check_catches_a_walk_that_peeks_at_the_same_day(config: Config, dbs: Databases,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_module, "walk", leaky_walk)
    build(config, dbs.history, 2021, 2021)
    monkeypatch.undo()
    check = leakage_check(config, dbs.history, 100)
    assert check.problems and check.summary().endswith("changed when rebuilt: leakage or a bug")


# ---------------------------------------------------------------- the table


def test_the_build_saves_every_game_with_its_labels_and_passes_the_leakage_check(config: Config,
                                                                                 dbs: Databases) -> None:
    result = build(config, dbs.history, 2021, 2021)
    rows = stored_rows(dbs.history)
    assert result.games == len(rows) == 5
    game = rows["NYA202104010"]
    assert (game["away_runs"], game["home_runs"], game["total_runs"], game["home_win"]) == (3, 5, 8, 1)
    assert game["feature_version"] == result.version and len(result.version) == 12
    assert game["home_elo"] == 1500 and game["season_day"] == 0  # opening day: nothing known yet
    check = leakage_check(config, dbs.history, 100)
    assert not check.problems and len(check.checked) == len(rows)
    assert build(config, dbs.history, 2021, 2021).games == result.games  # building again replaces, never doubles


def test_the_table_is_made_again_when_the_feature_list_changes(config: Config, dbs: Databases) -> None:
    old = Table("features", MetaData(), Column("game_id", String(12), primary_key=True), Column("x", Integer))
    old.create(dbs.history)
    assert ensure_table(dbs.history) is True
    assert [c["name"] for c in inspect(dbs.history).get_columns("features")][5:6] == [FEATURE_COLUMNS[0]]
    assert ensure_table(dbs.history) is False


def test_an_empty_history_or_table_says_what_to_run(config: Config) -> None:
    databases = open_databases(config)
    with pytest.raises(build_module.FeatureError, match=r"Run python manage\.py backfill first"):
        build(config, databases.history, 2021, 2021)
    with pytest.raises(build_module.FeatureError, match=r"Run python manage\.py build-features first"):
        leakage_check(config, databases.history, 5)
    databases.dispose()


# ---------------------------------------------------------------- reading it


def test_the_day_table_and_one_games_detail_read_well(config: Config, dbs: Databases,
                                                      monkeypatch: pytest.MonkeyPatch,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(manage, "ROOT", config.root)
    assert manage.main(["build-features", "--date", "2021-04-01"]) == 0
    out = capsys.readouterr().out
    assert "Features for Thu 01 Apr 2021" in out and "BOS @ NYA" in out and "K% last 5" in out
    assert " R / " in out or " L / " in out  # each starter's throwing hand
    assert manage.main(["build-features", "--game", "NYA202104010"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("NYA202104010: BOS at NYA, Thu 01 Apr 2021")
    assert "sp_k_rate_l5" in out and "has no earlier start" in out
    assert "No stored games on this date" in day_table(date(2021, 12, 25), [], Names())


def test_the_manage_command_builds_and_checks(config: Config, dbs: Databases, monkeypatch: pytest.MonkeyPatch,
                                              capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(manage, "ROOT", config.root)
    monkeypatch.setenv("PS5_HISTORY_FIRST_SEASON", "2021")
    monkeypatch.setenv("PS5_HISTORY_LAST_SEASON", "2021")
    assert manage.main(["build-features"]) == 0
    assert stored_rows(dbs.history)
    assert manage.main(["build-features", "--check-leakage", "3"]) == 0
    assert "Leakage check: all 3 games rebuilt exactly" in capsys.readouterr().out


def test_the_data_dictionary_lists_every_feature() -> None:
    text = (REPO / "docs" / "data_dictionary.md").read_text(encoding="utf-8")
    assert dictionary_markdown() in text, "Run the dictionary update: docs/data_dictionary.md is out of date"
    assert len(FEATURE_COLUMNS) == len(set(FEATURE_COLUMNS)) and len(ALL_FEATURES) > 50
