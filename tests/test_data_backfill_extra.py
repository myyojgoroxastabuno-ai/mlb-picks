"""Tests for src/data/backfill_extra.py and the backfill-extra and odds-check commands, with every site faked."""

from __future__ import annotations

import shutil
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import manage
from src.config import Config, load_config
from src.data.backfill_extra import ExtraIncompleteError, run_extra
from src.data.fetch import FetchNetworkError, Reply
from src.data.tables import Load, OddsLine, Weather
from src.db import Databases, JobRun, open_databases
from tests.helpers import REPO, SAMPLES, game_row, save_games, save_venues

TODAY = date(2026, 12, 21)
FENWAY, DOME = 3, 12
NYA, BOS, TBA = 147, 111, 139
SETTINGS = {"PS5_ODDS_API_HISTORY_SEASONS": "[2026]"}


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


class FakeSites:
    """Answers like Open-Meteo, Hugging Face and The Odds API, and counts the questions."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.down: set[str] = set()
        self.used = 0

    def __call__(self, url: str, params: Mapping[str, str] | None, timeout: float) -> Reply:
        site = url.split("/")[2]
        self.asked.append(site)
        if site in self.down:
            raise FetchNetworkError(f"Couldn't reach {site} (ConnectionError).")
        if site == "previous-runs-api.open-meteo.com":
            return Reply(200, (SAMPLES / "open_meteo" / "previous_runs_fenway.json").read_bytes())
        if site == "huggingface.co":
            return Reply(200, (SAMPLES / "odds" / "free_2025_sample.csv").read_bytes())
        if site == "api.the-odds-api.com":
            cost = 0 if url.endswith("/sports") else (1 if url.endswith("/events") else 20)
            self.used += cost
            if url.endswith("/sports"):
                body = b"[]"
            else:
                name = "historical_events" if url.endswith("/events") else "historical_odds"
                body = (SAMPLES / "odds_api" / f"{name}_2026-04-01.json").read_bytes()
            return Reply(200, body, {"x-requests-used": str(self.used), "x-requests-remaining": str(20_000 - self.used),
                                     "x-requests-last": str(cost)})
        raise AssertionError(f"unexpected site {site}")


@pytest.fixture
def setup(project: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Config, Databases, FakeSites]]:
    shutil.copytree(REPO / "data" / "static", project / "data" / "static")
    sites = FakeSites()
    monkeypatch.setattr("src.data.fetch.requests_transport", sites)
    monkeypatch.setattr("src.data.fetch.time.sleep", lambda seconds: None)
    config = load_config(project, environ=SETTINGS)
    dbs = open_databases(config)
    save_venues(dbs.history, [
        {"venue_id": FENWAY, "name": "Fenway Park", "latitude": 42.3467, "longitude": -71.0972, "roof": "open",
         "cf_bearing_deg": 45.0},
        {"venue_id": DOME, "name": "Tropicana Field", "latitude": 27.77, "longitude": -82.65, "roof": "dome"},
    ])
    save_games(dbs.history, 2024, [
        game_row("BOS202407010", date(2024, 7, 1), venue_id=FENWAY, first_pitch_utc=utc("2024-07-01T23:10"),
                 home_team_id=BOS, away_team_id=NYA),
        game_row("TBA202407010", date(2024, 7, 1), venue_id=DOME, first_pitch_utc=utc("2024-07-01T22:50"),
                 home_team_id=TBA, away_team_id=NYA),
    ])
    save_games(dbs.history, 2025, [
        game_row("NYA202504010", date(2025, 4, 1), venue_id=DOME, first_pitch_utc=utc("2025-04-01T23:05"),
                 away_team_id=BOS, home_team_id=NYA),
    ])
    save_games(dbs.history, 2026, [
        game_row("NYA202604010", date(2026, 4, 1), venue_id=DOME, first_pitch_utc=utc("2026-04-01T23:05"),
                 away_team_id=BOS, home_team_id=NYA),
    ])
    yield config, dbs, sites
    dbs.dispose()


def count(dbs: Databases, model: type) -> int:
    with Session(dbs.history) as session:
        return session.scalar(select(func.count()).select_from(model)) or 0


def test_backfill_extra_adds_weather_and_free_odds_and_reports_coverage(
    setup: tuple[Config, Databases, FakeSites]
) -> None:
    config, dbs, sites = setup
    result = run_extra(config, dbs, TODAY)
    assert result.done == ["2024 weather", "2025 weather", "2026 weather", "2025 odds_free"]
    assert count(dbs, Weather) == 4  # 2 games in 2024, one each in 2025 and 2026 (under the dome)
    assert sites.asked.count("previous-runs-api.open-meteo.com") == 1  # only Fenway needed a download
    assert "api.the-odds-api.com" not in sites.asked  # the paid download needs --paid-odds
    with Session(dbs.history) as session:
        linked = session.scalars(select(OddsLine.game_id).where(OddsLine.game_id.is_not(None)).distinct()).all()
    assert linked == ["NYA202504010"]
    report = result.report_path.read_text(encoding="utf-8")
    assert report.startswith("# Weather and odds report, 2026-12-21")
    assert "| 2024 | 2 | 2 | 1 | 0 | 0 |" in report
    assert "| 2025 | 1 | 1 (100%) from the opening | line only: 1 (100%) from the opening | 1 (100%) | 1 (100%) |" \
        in report
    assert "| 2026 | 1 | none (paid month not bought) |" in report
    assert "Seasons waiting for The Odds API's paid month: 2026." in report


def test_a_second_run_asks_no_site_and_redo_rebuilds_from_the_saved_downloads(
    setup: tuple[Config, Databases, FakeSites]
) -> None:
    config, dbs, sites = setup
    run_extra(config, dbs, TODAY)
    asked = len(sites.asked)
    again = run_extra(config, dbs, TODAY)
    assert again.done == [] and len(again.skipped) == 4 and len(sites.asked) == asked
    redo = run_extra(config, dbs, TODAY, redo=True)
    assert len(redo.done) == 4 and len(sites.asked) == asked  # everything came from data/raw/
    assert count(dbs, Weather) == 4


def test_a_site_that_cant_be_reached_is_retried_on_the_next_run(setup: tuple[Config, Databases, FakeSites]) -> None:
    config, dbs, sites = setup
    sites.down.add("huggingface.co")
    with pytest.raises(ExtraIncompleteError, match=r"2025 odds_free: Couldn't reach huggingface\.co"):
        run_extra(config, dbs, TODAY)
    assert count(dbs, Weather) == 4 and count(dbs, OddsLine) == 0
    sites.down.clear()
    assert run_extra(config, dbs, TODAY).done == ["2025 odds_free"]


def test_paid_odds_download_the_snapshots_and_link_them(setup: tuple[Config, Databases, FakeSites]) -> None:
    config, dbs, sites = setup
    result = run_extra(config, dbs, TODAY, paid_odds=True)
    assert "2026 odds_api" in result.done
    assert sites.used == 20  # one regular-season day in 2026, one 20-credit snapshot
    with Session(dbs.history) as session:
        books = session.scalars(select(OddsLine.book).where(OddsLine.game_id == "NYA202604010").distinct()).all()
        detail = session.get(Load, (2026, "odds_api")).detail
    assert sorted(books) == ["draftkings", "pinnacle"]
    assert "1 of 2 odds_api games linked" in detail  # the sample's Cubs game isn't in this test's 2026
    report = result.report_path.read_text(encoding="utf-8")
    assert "| 2026 | 1 | 1 (100%) | 1 (100%) | none | none |" in report


def test_a_season_without_games_says_to_run_the_backfill_first(setup: tuple[Config, Databases, FakeSites]) -> None:
    config, dbs, _ = setup
    config = load_config(config.root, environ={**SETTINGS, "PS5_WEATHER_FIRST_SEASON": "2023"})
    with pytest.raises(ExtraIncompleteError, match=r"No 2023 games are stored yet\. Run python manage\.py backfill"):
        run_extra(config, dbs, TODAY)


def test_the_commands_run_and_are_recorded(setup: tuple[Config, Databases, FakeSites],
                                           monkeypatch: pytest.MonkeyPatch,
                                           capsys: pytest.CaptureFixture[str]) -> None:
    config, dbs, sites = setup
    monkeypatch.setattr(manage, "ROOT", config.root)
    monkeypatch.setenv("PS5_ODDS_API_HISTORY_SEASONS", "[2026]")
    assert manage.main(["backfill-extra", "--date", "2026-12-21"]) == 0
    assert manage.main(["odds-check"]) == 0
    out = capsys.readouterr().out
    assert "# The Odds API coverage check" in out and "| 2026-04-01 | 4 | 1 | 1 |" in out
    assert sites.used == 1  # one discovery call, 1 credit
    assert len(list((config.root / "reports").glob("odds_check_*.md"))) == 1
    with Session(dbs.live) as session:
        runs = {run.job: run for run in session.scalars(select(JobRun))}
    assert runs["backfill-extra"].status == "ok" and runs["odds-check"].message == "1 of 1 games listed"
