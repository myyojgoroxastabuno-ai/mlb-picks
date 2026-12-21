"""Tests for src/data/players.py: the player ID map from the Chadwick register."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from src.config import Config
from src.data import players
from src.data.fetch import Fetcher, Reply
from src.data.players import RegisterFormatError, load_retro_to_mlb, read_register, save_id_map
from src.data.tables import IdMap
from src.db import open_databases
from tests.helpers import SAMPLES

SAMPLE = SAMPLES / "chadwick" / "people-0.csv"


@pytest.fixture(scope="module")
def register() -> players.IdMapRows:
    return read_register([SAMPLE])


def test_keeps_everyone_with_a_retrosheet_id_or_mlb_games(register: players.IdMapRows) -> None:
    assert register.read == 7
    assert [r["key_person"] for r in register.rows] == ["aaaa0001", "aaaa0002", "aaaa0005", "aaaa0006", "aaaa0007"]
    first = register.rows[0]
    assert first == {"key_person": "aaaa0001", "mlbam_id": 900001, "retro_id": "testa001", "bbref_id": "testa01",
                     "fangraphs_id": "12345", "name_first": "Test", "name_last": "Test-A", "mlb_played_first": 2015,
                     "mlb_played_last": 2026}
    old_timer = register.rows[1]
    assert (old_timer["retro_id"], old_timer["mlbam_id"]) == ("oldti001", None)


def test_an_id_listed_for_two_people_stays_with_the_first(register: players.IdMapRows) -> None:
    by_person = {r["key_person"]: r for r in register.rows}
    assert by_person["aaaa0005"]["mlbam_id"] is None and by_person["aaaa0005"]["retro_id"] == "testb001"
    assert by_person["aaaa0007"]["retro_id"] is None and by_person["aaaa0007"]["mlbam_id"] == 900007
    assert len(register.problems) == 2
    assert "MLB ID 900001 belongs to both aaaa0001 and aaaa0005" in register.problems[0]


def test_the_retrosheet_to_mlb_map(register: players.IdMapRows) -> None:
    assert register.retro_to_mlb() == {"testa001": 900001}  # the rookie has no Retrosheet ID yet


def test_a_changed_file_layout_is_explained(tmp_path: Path) -> None:
    bad = tmp_path / "people-1.csv"
    bad.write_text("key_uuid,name_last\nx,Test\n", encoding="utf-8")
    with pytest.raises(RegisterFormatError, match=r"people-1\.csv has no column key_mlbam, key_person, key_retro"):
        read_register([bad])


def test_the_map_is_saved_and_replaced(config: Config, register: players.IdMapRows) -> None:
    dbs = open_databases(config)
    try:
        with Session(dbs.history) as session, session.begin():
            assert save_id_map(session, register.rows) == 5
        with Session(dbs.history) as session, session.begin():
            save_id_map(session, register.rows[:1])  # a newer register replaces the old one
        with Session(dbs.history) as session:
            assert session.query(IdMap).count() == 1
            assert load_retro_to_mlb(session) == {"testa001": 900001}
    finally:
        dbs.dispose()


def test_the_16_files_download_once(tmp_path: Path, config: Config) -> None:
    asked: list[str] = []

    def transport(url: str, params: object, timeout: float) -> Reply:
        asked.append(url)
        return Reply(200, SAMPLE.read_bytes() if url.endswith("people-0.csv") else b"key_person,key_retro,key_mlbam\n")

    fetcher = Fetcher(tmp_path / "raw", pause_seconds=0, transport=transport, sleep=lambda s: None)
    paths = players.download_register(fetcher, config)
    players.download_register(fetcher, config)
    assert len(paths) == len(asked) == 16
    assert asked[0] == "https://raw.githubusercontent.com/chadwickbureau/register/master/data/people-0.csv"
    assert asked[-1].endswith("people-f.csv")
    assert len(read_register(paths).rows) == 5
