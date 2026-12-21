"""Helpers shared by several test files: the made-up Retrosheet season in tests/samples/.

Import them like this: from tests.helpers import make_retrosheet_zip, sample_player_ids

The game and ballpark helpers at the end store made-up rows straight into a test database.
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.orm import Session

REPO = Path(__file__).resolve().parent.parent
SAMPLES = REPO / "tests" / "samples"
RETROSHEET_SAMPLE = SAMPLES / "retrosheet_2021"
RETROSHEET_FILES = ("gameinfo", "teamstats", "batting", "pitching", "allplayers")
UNLINKED = "seaht001"  # a Seattle batter the made-up ID map doesn't know yet

Rows = list[dict[str, str]]
Edit = Callable[[list[str], Rows], tuple[list[str], Rows]]


def read_sample_csv(name: str) -> tuple[list[str], Rows]:
    """One of the made-up season's CSV files: its column names and rows."""
    with (RETROSHEET_SAMPLE / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def make_retrosheet_zip(
    folder: Path,
    edit: dict[str, Edit] | None = None,
    prefix: str = "",
    leave_out: tuple[str, ...] = (),
    encoding: str = "utf-8",
) -> Path:
    """Zip the made-up season's CSV files, after any edits, like Retrosheet's season download."""
    path = Path(folder) / "2021csvs.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for name in RETROSHEET_FILES:
            if name in leave_out:
                continue
            columns, rows = read_sample_csv(name)
            if edit and name in edit:
                columns, rows = edit[name](columns, rows)
            text = io.StringIO()
            writer = csv.DictWriter(text, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
            archive.writestr(f"{prefix}{name}.csv", text.getvalue().encode(encoding))
    return path


def sample_player_ids() -> dict[str, int]:
    """Made-up MLB IDs for every sample player but one, as the Chadwick register would give them.

    tests/samples/mlb/ uses the same IDs, plus 999001 for the unlinked player.
    """
    _, people = read_sample_csv("allplayers")
    ids = sorted({p["id"] for p in people} - {UNLINKED})
    return {retro_id: 900_001 + n for n, retro_id in enumerate(ids)}


def game_row(game_id: str, us_date: date, **changes: Any) -> dict[str, Any]:
    """One row for the games table, with plain made-up values that changes can override."""
    row: dict[str, Any] = {
        "game_id": game_id, "game_pk": None, "season": us_date.year, "us_date": us_date, "completed_us_date": None,
        "game_number": 0, "game_type": "R", "away_team_id": 111, "home_team_id": 147, "venue_id": None,
        "retro_park_id": None, "neutral_site": False, "first_pitch_utc": None, "day_night": "night",
        "scheduled_innings": 9, "innings_played": 9, "uses_dh": True, "extra_runner_rule": True,
        "home_bats_first": False, "away_runs": 2, "home_runs": 3, "away_starter_id": None, "home_starter_id": None,
        "source": "retrosheet",
    }
    row.update(changes)
    return row


def save_games(engine: Engine, season: int, games: list[dict[str, Any]]) -> None:
    """Store these games as a whole season, the way the backfill does."""
    from src.data.tables import GameRows, replace_season

    rows = GameRows(season)
    rows.games.extend(games)
    with Session(engine) as session, session.begin():
        replace_season(session, rows)


def save_venues(engine: Engine, venues: list[dict[str, Any]]) -> None:
    """Store ballparks; each dict needs venue_id and name, and may give any other venues column."""
    from src.data.tables import Venue

    with Session(engine) as session, session.begin():
        for venue in venues:
            session.merge(Venue(**{"source": "test", "neutral": False, **venue}))
