"""Tests for src/data/backfill.py and `python manage.py backfill`, with every site faked.

The fake sites serve the made-up 2021 season (Retrosheet), the made-up schedule (MLB),
a register that links every made-up player but one (Chadwick) and simple ballparks.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator, Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import manage
from src.config import Config, load_config
from src.data import backfill as backfill_module
from src.data.backfill import BackfillIncompleteError, check_range, run_backfill
from src.data.fetch import FetchNetworkError, Reply
from src.data.tables import BattingLine, Game, IdMap, Linescore, Load, Player, Team, Venue
from src.db import Databases, JobRun, open_databases
from tests.helpers import REPO, SAMPLES, make_retrosheet_zip, sample_player_ids

TODAY = date(2026, 12, 21)
SETTINGS = {
    "PS5_HISTORY_FIRST_SEASON": "2020",
    "PS5_HISTORY_LAST_SEASON": "2021",
    "PS5_DATA_CHECKS_REGULAR_SEASON_GAMES": "4",
}


class FakeSites:
    """Answers like Retrosheet, the MLB Stats API and the Chadwick register, and counts the questions."""

    def __init__(self, zip_bytes: bytes) -> None:
        self.zip = zip_bytes
        self.asked: list[str] = []
        self.down: set[str] = set()  # sites that can't be reached right now
        ids = sample_player_ids()
        lines = ["key_person,key_retro,key_mlbam,name_first,name_last,mlb_played_first,mlb_played_last"]
        lines += [f"{n:08x},{retro},{mlbam},Test,{retro},2015,2026" for n, (retro, mlbam) in enumerate(ids.items())]
        self.register = ("\n".join(lines) + "\n").encode()

    def __call__(self, url: str, params: Mapping[str, str] | None, timeout: float) -> Reply:
        self.asked.append(url)
        site = url.split("/")[2]
        if site in self.down:
            raise FetchNetworkError(f"Couldn't reach {site} (ConnectionError).")
        if url.endswith("2021/2021csvs.zip"):
            return Reply(200, self.zip)
        if "chadwickbureau" in url:
            return Reply(200, self.register if url.endswith("people-0.csv") else b"key_person,key_retro,key_mlbam\n")
        if url.endswith("/schedule") and params and params["startDate"].startswith("2021"):
            return Reply(200, (SAMPLES / "mlb" / "schedule_2021.json").read_bytes())
        if url.endswith("/venues") and params:
            ids = [int(i) for i in params["venueIds"].split(",")]
            venues = [{"id": i, "name": f"Park {i}", "fieldInfo": {"roofType": "Open"},
                       "timeZone": {"id": "America/New_York"},
                       "location": {"defaultCoordinates": {"latitude": 40.0, "longitude": -75.0}, "elevation": 100,
                                    **({} if i == 1 else {"azimuthAngle": 30.0})}} for i in ids]
            return Reply(200, json.dumps({"venues": venues}).encode())
        return Reply(404, b"")

    def count(self, part: str) -> int:
        return sum(part in url for url in self.asked)


@pytest.fixture
def setup(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Config, Databases,
                                                                                               FakeSites]]:
    """A throwaway project with the real team and parks files, fake sites and no waiting between calls."""
    shutil.copytree(REPO / "data" / "static", project / "data" / "static")
    config = load_config(project, environ=SETTINGS)
    sites = FakeSites(make_retrosheet_zip(tmp_path).read_bytes())
    monkeypatch.setattr("src.data.fetch.requests_transport", sites)
    monkeypatch.setattr("src.data.fetch.time.sleep", lambda seconds: None)
    dbs = open_databases(config)
    yield config, dbs, sites
    dbs.dispose()


def counts(dbs: Databases) -> dict[str, int]:
    with Session(dbs.history) as session:
        return {model.__tablename__: session.scalar(select(func.count()).select_from(model)) or 0
                for model in (Game, Linescore, BattingLine, Player, Team, Venue, IdMap)}


def test_a_backfill_loads_links_and_reports(setup: tuple[Config, Databases, FakeSites]) -> None:
    config, dbs, sites = setup
    result = run_backfill(config, dbs, 2021, 2021, TODAY)
    assert (result.loaded, result.linked, result.skipped, result.failed) == ([2021], [2021], [], [])
    assert counts(dbs) == {"games": 5, "linescores": 84, "batting_lines": 90, "players": 93, "teams": 8,
                           "venues": 4, "id_map": 116}
    with Session(dbs.history) as session:
        game = session.get(Game, "SLN202105052")
        assert (game.game_pk, game.venue_id, game.scheduled_innings, game.innings_played) == (634003, 2889, 7, 9)
        assert session.get(Player, sample_player_ids()["nyaat001"]) is not None  # stored under his MLB ID
        assert session.scalar(select(func.count()).select_from(Player).where(Player.player_id < 0)) == 1
    report = result.report_path.read_text(encoding="utf-8")
    assert result.report_path == config.path("reports/data_report_2026-12-21.md")
    assert "| 2021 | 4 | 4 | 1 | 2 | 1 | 0 | 1 | 0 | 0 |" in report
    assert "Park 1 (venue 1): no cf_bearing_deg" in report
    assert "## 2021: notes from loading" in report and "seakt001 pitched twice" in report
    assert sites.count("chadwickbureau") == 16 and sites.count("2021csvs.zip") == 1


def test_a_second_backfill_adds_nothing_and_asks_no_site(setup: tuple[Config, Databases, FakeSites]) -> None:
    config, dbs, sites = setup
    run_backfill(config, dbs, 2021, 2021, TODAY)
    before, asked = counts(dbs), len(sites.asked)
    result = run_backfill(config, dbs, 2021, 2021, TODAY)
    assert result.skipped == [2021] and result.loaded == [] and result.linked == []
    assert counts(dbs) == before and len(sites.asked) == asked


def test_a_backfill_that_lost_the_connection_carries_on_later(setup: tuple[Config, Databases, FakeSites]) -> None:
    config, dbs, sites = setup
    sites.down.add("statsapi.mlb.com")
    unreachable = r"(?s)2021 link: Couldn't reach statsapi\.mlb\.com.*Run the same"
    with pytest.raises(BackfillIncompleteError, match=unreachable):
        run_backfill(config, dbs, 2021, 2021, TODAY)
    with Session(dbs.history) as session:
        assert session.scalar(select(func.count()).select_from(Game).where(Game.game_pk.is_not(None))) == 0
        assert {(load.season, load.part) for load in session.scalars(select(Load))} == {
            (0, "players"), (2021, "retrosheet"), (0, "venues")}  # ballparks get redone once the link works
    sites.down.clear()
    result = run_backfill(config, dbs, 2021, 2021, TODAY)
    assert result.loaded == [] and result.linked == [2021]  # only the missing part runs
    assert sites.count("2021csvs.zip") == 1
    with Session(dbs.history) as session:
        assert session.scalar(select(func.count()).select_from(Game).where(Game.game_pk.is_not(None))) == 5


def test_a_stop_while_saving_leaves_nothing_half_done(setup: tuple[Config, Databases, FakeSites],
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    config, dbs, _ = setup
    real = backfill_module.replace_teams
    stops = [KeyboardInterrupt]  # the first save is stopped halfway, like a laptop closing

    def laptop_closes_once(*args: Any) -> Any:
        if stops:
            raise stops.pop()
        return real(*args)

    monkeypatch.setattr(backfill_module, "replace_teams", laptop_closes_once)
    with pytest.raises(KeyboardInterrupt):
        run_backfill(config, dbs, 2021, 2021, TODAY)
    assert counts(dbs)["games"] == 0 and counts(dbs)["players"] == 0
    result = run_backfill(config, dbs, 2021, 2021, TODAY)
    assert result.loaded == [2021] and counts(dbs)["games"] == 5


def test_redo_downloads_and_loads_again_without_duplicates(setup: tuple[Config, Databases,
                                                                        FakeSites]) -> None:
    config, dbs, sites = setup
    run_backfill(config, dbs, 2021, 2021, TODAY)
    before = counts(dbs)
    result = run_backfill(config, dbs, 2021, 2021, TODAY, redo=True)
    assert result.loaded == [2021] and result.linked == [2021]
    assert sites.count("2021csvs.zip") == 2 and sites.count("chadwickbureau") == 32
    assert counts(dbs) == before


def test_a_season_retrosheet_doesnt_have_is_listed_to_retry(setup: tuple[Config, Databases, FakeSites]) -> None:
    config, dbs, _ = setup
    with pytest.raises(BackfillIncompleteError, match=r"2020 Retrosheet: .*2020csvs\.zip wasn't found"):
        run_backfill(config, dbs, 2020, 2021, TODAY)
    report = config.path("reports/data_report_2026-12-21.md").read_text(encoding="utf-8")
    assert "## Parts to retry (run the backfill again)" in report
    assert "| 2020 | 0 |" in report and "| 2021 | 4 |" in report


def test_seasons_outside_the_settings_are_refused(setup: tuple[Config, Databases, FakeSites]) -> None:
    config, _, _ = setup
    with pytest.raises(BackfillIncompleteError, match="after --to"):
        check_range(config, 2021, 2020)
    with pytest.raises(BackfillIncompleteError, match="covers 2020 to 2021"):
        check_range(config, 2014, 2021)


def test_the_manage_command_runs_the_backfill_and_records_it(setup: tuple[Config, Databases, FakeSites],
                                                             monkeypatch: pytest.MonkeyPatch,
                                                             capsys: pytest.CaptureFixture[str]) -> None:
    config, dbs, _ = setup
    monkeypatch.setattr(manage, "ROOT", config.root)
    monkeypatch.setenv("PS5_HISTORY_FIRST_SEASON", "2020")
    monkeypatch.setenv("PS5_HISTORY_LAST_SEASON", "2021")
    monkeypatch.setenv("PS5_DATA_CHECKS_REGULAR_SEASON_GAMES", "4")
    assert manage.main(["backfill", "--from", "2021", "--to", "2021", "--date", "2026-12-21"]) == 0
    with Session(dbs.live) as session:
        run = session.scalars(select(JobRun)).one()
    assert (run.job, run.status, run.for_date) == ("backfill", "ok", TODAY)
    assert run.message.startswith("1 seasons loaded, 1 linked")
    assert manage.main(["backfill", "--from", "2013"]) == 1  # outside the settings: a plain message
    assert "covers 2020 to 2021" in capsys.readouterr().err


def test_a_mistyped_season_is_refused_by_the_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        manage.main(["backfill", "--from", "15"])
    assert "'15' isn't a season" in capsys.readouterr().err
