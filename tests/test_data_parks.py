"""Tests for src/data/parks.py: one row per ballpark, and which games were at neutral sites."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.config import Config
from src.data import parks
from src.data.parks import PARKS_FILE, ParksFileError, build_venues, load_overrides, parse_venues
from src.data.tables import Venue
from src.db import open_databases
from tests.helpers import REPO, SAMPLES

HEADER = "venue_id,name,latitude,longitude,elevation_ft,roof,cf_bearing_deg,time_zone,neutral,note\n"


@pytest.fixture(scope="module")
def mlb() -> dict[int, dict]:
    return parse_venues(json.loads((SAMPLES / "mlb" / "venues.json").read_text(encoding="utf-8"))["venues"])


def write_parks(root: Path, body: str) -> Path:
    path = root / PARKS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# a note line\n" + HEADER + body, encoding="utf-8")
    return root


def test_mlb_facts_become_our_columns(mlb: dict[int, dict]) -> None:
    assert mlb[3] == {"name": "Fenway Park", "city": "Boston", "country": "USA", "latitude": 42.346456,
                      "longitude": -71.097441, "elevation_ft": 21, "roof": "open", "cf_bearing_deg": 45.0,
                      "time_zone": "America/New_York"}
    assert mlb[12]["roof"] == "dome"
    assert (mlb[5000]["elevation_ft"], mlb[5000]["cf_bearing_deg"], mlb[5000]["roof"]) == (None, None, None)


def test_the_repos_parks_file_loads() -> None:
    assert isinstance(load_overrides(REPO), dict)


def test_hand_written_rows_fill_gaps_and_can_set_neutral(tmp_path: Path, mlb: dict[int, dict]) -> None:
    write_parks(tmp_path, "5000,,,,36,open,62,,,from a satellite photo\n3,,,,,,,,no,\n")
    overrides = load_overrides(tmp_path)
    assert overrides[5000] == {"note": "from a satellite photo", "elevation_ft": 36, "roof": "open",
                               "cf_bearing_deg": 62.0}
    assert overrides[3] == {"note": None, "neutral": False}
    games = {3: {2021: 81}, 12: {2021: 81}, 5000: {2019: 2, 2023: 2}, 7777: {2020: 30}}
    rows = {r["venue_id"]: r for r in build_venues(mlb, overrides, games, {3: "BOS07"}, neutral_max_games=10)}
    assert rows[5000]["cf_bearing_deg"] == 62.0 and rows[5000]["latitude"] == 51.5386
    assert rows[5000]["neutral"] is True and rows[5000]["source"] == "mlb+static"
    assert rows[3]["neutral"] is False and rows[3]["retro_park_id"] == "BOS07"
    assert rows[12]["neutral"] is False and rows[12]["source"] == "mlb"
    assert rows[7777]["name"] == "Venue 7777" and rows[7777]["source"] == "games"  # MLB had nothing on it
    assert rows[7777]["neutral"] is False  # a temporary home for a whole season isn't a one-off site


def test_the_data_report_lists_missing_facts(mlb: dict[int, dict]) -> None:
    rows = build_venues(mlb, {}, {}, {}, neutral_max_games=10)
    assert parks.missing_facts(rows) == ["A One-Off Stadium (venue 5000): no elevation_ft, roof, cf_bearing_deg"]


def test_a_dome_or_a_one_off_site_needs_no_direction_to_center_field() -> None:
    park = {"name": "A Park", "latitude": 40.0, "longitude": -75.0, "elevation_ft": 20, "roof": "open",
            "cf_bearing_deg": None, "time_zone": "America/New_York", "neutral": False}
    rows = [{**park, "venue_id": 1}, {**park, "venue_id": 2, "roof": "dome"}, {**park, "venue_id": 3, "neutral": True}]
    assert parks.missing_facts(rows) == ["A Park (venue 1): no cf_bearing_deg"]


def test_the_committed_parks_file_reads_cleanly() -> None:
    overrides = load_overrides(REPO)
    assert overrides[5340]["elevation_ft"] > 7000  # Mexico City's thin air
    assert all(-90 <= row.get("latitude", 0) <= 90 and -180 <= row.get("longitude", 0) <= 180
               for row in overrides.values())


@pytest.mark.parametrize(
    ("line", "complaint"),
    [
        ("abc,,,,,,,,,\n", "line 3: venue_id 'abc'"),
        ("3,,north,,,,,,,\n", "line 3: latitude 'north' should be a number"),
        ("3,,,,,tent,,,,\n", "line 3: roof 'tent' should be open, retractable or dome"),
        ("3,,,,,,400,,,\n", "line 3: cf_bearing_deg should be a compass direction"),
        ("3,,,,,,,,maybe,\n", "line 3: neutral 'maybe'"),
        ("3,,,,high,,,,,\n", "line 3: elevation_ft 'high'"),
    ],
)
def test_a_bad_value_names_its_line(tmp_path: Path, line: str, complaint: str) -> None:
    write_parks(tmp_path, line)
    with pytest.raises(ParksFileError, match=complaint):
        load_overrides(tmp_path)


def test_a_wrong_header_or_missing_file_is_explained(tmp_path: Path) -> None:
    with pytest.raises(ParksFileError, match="git checkout"):
        load_overrides(tmp_path)
    (tmp_path / "data" / "static").mkdir(parents=True)
    (tmp_path / PARKS_FILE).write_text("venue,name\n1,x\n", encoding="utf-8")
    with pytest.raises(ParksFileError, match="should start with the columns"):
        load_overrides(tmp_path)


def game(season: int, home: int, venue: int | None, park: str = "XXX01") -> dict:
    return {"season": season, "home_team_id": home, "venue_id": venue, "retro_park_id": park}


def test_games_away_from_the_home_teams_usual_park_are_neutral_sites() -> None:
    games = [game(2019, 147, 3313) for _ in range(3)] + [game(2019, 147, 5000)]  # a London trip
    games += [game(2020, 119, 22) for _ in range(3)] + [game(2020, 119, 5325)]  # a World Series game in Texas
    games += [game(2021, 141, None, "BUF05") for _ in range(2)]  # not linked to MLB yet
    assert parks.mark_neutral_sites(games, 10) == 2
    assert [g["neutral_site"] for g in games] == [False] * 3 + [True] + [False] * 3 + [True] + [False] * 2


def test_a_team_can_have_several_home_parks_in_one_season() -> None:
    """Like Toronto in 2021: Dunedin, then Buffalo, then home. A one-off trip is still neutral."""
    games = [game(2021, 141, 901) for _ in range(20)] + [game(2021, 141, 902) for _ in range(10)]
    games += [game(2021, 141, 14) for _ in range(40)] + [game(2021, 141, 5000)]
    assert parks.home_parks(games, 10)[(2021, 141)] == {901, 902, 14}
    assert parks.mark_neutral_sites(games, 10) == 1
    assert games[-1]["neutral_site"] and not games[0]["neutral_site"]
    assert parks.home_parks(games[:5], 10)[(2021, 141)] == {901}  # early in a season: the most-used park


def test_venues_are_saved_and_replaced(config: Config, mlb: dict[int, dict]) -> None:
    rows = build_venues(mlb, {}, {}, {}, neutral_max_games=10)
    dbs = open_databases(config)
    try:
        with Session(dbs.history) as session, session.begin():
            assert parks.save_venues(session, rows) == 3
        with Session(dbs.history) as session, session.begin():
            parks.save_venues(session, rows[:1])
        with Session(dbs.history) as session:
            assert list(session.scalars(select(Venue.name))) == ["Fenway Park"]
    finally:
        dbs.dispose()
