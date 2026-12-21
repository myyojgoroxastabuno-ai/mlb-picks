"""Tests for src/data/odds_api.py: credits, the coverage check and the resumable past-odds download.

Every call goes to a fake Odds API that counts credits the way the real one does, so no
test spends a credit or needs a real key.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime

import pytest
from sqlalchemy.orm import Session

from src.config import Config
from src.data.fetch import Fetcher, Reply
from src.data.odds_api import (
    CreditCounter,
    CreditLimitError,
    OddsApi,
    OddsApiError,
    Snapshot,
    call_cost,
    check_dates,
    coverage_check,
    download_season,
    read_snapshot,
    render_check,
)
from src.data.teams import TeamNames
from src.db import Databases, open_databases
from tests.helpers import REPO, SAMPLES, game_row, save_games

ODDS = json.loads((SAMPLES / "odds_api" / "historical_odds_2026-04-01.json").read_text(encoding="utf-8"))
EVENTS = (SAMPLES / "odds_api" / "historical_events_2026-04-01.json").read_bytes()
BOOKS = ["pinnacle", "draftkings"]
NYA, BOS, CHN, SLN = 147, 111, 112, 138
KEY = "fake-odds-api-key-for-tests"


class FakeOddsApi:
    """Answers like The Odds API: the free sports list, events (1 credit) and odds (20 credits a call)."""

    def __init__(self, used: int = 0, limit: int = 20_000) -> None:
        self.used = used
        self.limit = limit
        self.asked: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, params: Mapping[str, str] | None, timeout: float) -> Reply:
        params = dict(params or {})
        assert params.get("apiKey") == KEY
        self.asked.append((url, params))
        if url.endswith("/sports"):
            cost, body = 0, b'[{"key": "baseball_mlb", "title": "MLB"}]'
        elif url.endswith("/events"):
            cost, body = 1, EVENTS
        else:
            cost = 10 * len(params["markets"].split(",")) * 1
            day = params["date"][:10]
            body = json.dumps({**ODDS, "timestamp": f"{day}T06:55:39Z"}).encode()
        self.used += cost
        headers = {"x-requests-used": str(self.used), "x-requests-remaining": str(self.limit - self.used),
                   "x-requests-last": str(cost)}
        return Reply(200, body, headers)

    def odds_calls(self) -> list[str]:
        return [params["date"] for url, params in self.asked if url.endswith("/odds")]


@pytest.fixture
def dbs(config: Config) -> Iterator[Databases]:
    databases = open_databases(config)
    yield databases
    databases.dispose()


@pytest.fixture(scope="module")
def names() -> TeamNames:
    return TeamNames.load(REPO)


def make_api(config: Config, fake: FakeOddsApi, limit: int = 20_000) -> OddsApi:
    fetcher = Fetcher(config.path("data/raw"), transport=fake, sleep=lambda _: None)
    return OddsApi(fetcher, config.settings.sources.odds_api_url, KEY, "baseball_mlb", CreditCounter(limit))


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


# ---------------------------------------------------------------- credits


def test_a_call_costs_markets_times_regions_and_ten_times_that_for_the_past() -> None:
    assert call_cost(2, 10) == 20  # moneyline and totals from 10 named books: one region
    assert call_cost(2, 11) == 40  # an 11th book makes it two regions
    assert call_cost(2, 10, historical=False) == 2


def test_the_credit_counter_stops_before_the_limit() -> None:
    counter = CreditCounter(limit=20_000)
    with pytest.raises(OddsApiError, match="isn't known yet"):
        counter.check(20)
    counter.read({"x-requests-used": "19960", "x-requests-remaining": "40", "x-requests-last": "20"})
    counter.check(20)  # 19,980 after this call: still under the limit
    counter.read({"x-requests-used": "19980", "x-requests-remaining": "20", "x-requests-last": "20"})
    with pytest.raises(CreditLimitError, match="19,980 of 20,000 credits used"):
        counter.check(20)  # it would reach 20,000
    assert counter.spent == 40


def test_the_counter_also_stops_when_the_plan_has_too_few_credits_left() -> None:
    counter = CreditCounter(limit=20_000, used=480, remaining=20)
    with pytest.raises(CreditLimitError, match="Only 20 credits are left"):
        counter.check(21)


def test_the_key_never_shows_in_a_file_name_or_a_printout(config: Config) -> None:
    fake = FakeOddsApi()
    api = make_api(config, fake)
    api.sports()  # free: reads the credit counter first
    api.historical_odds(utc("2026-04-01T07:00"), BOOKS, "odds_api/history/2026/2026-04-01.json")
    assert KEY not in repr(api)
    saved = list(config.path("data/raw").rglob("*"))
    assert saved and all(KEY not in str(path) for path in saved)
    assert api.counter.used == 20 and api.counter.spent == 20


# ---------------------------------------------------------------- reading a snapshot


def test_a_snapshot_becomes_3pm_rows_for_that_days_games_only(names: TeamNames) -> None:
    snapshot = Snapshot(utc("2026-04-01T06:55:39"), ODDS["data"])
    odds = read_snapshot(snapshot, date(2026, 4, 1), 2026, names)
    assert {row["event_id"] for row in odds.rows} == {"ev0001", "ev0002"}  # not April 2, not the started game
    rows = {(r["event_id"], r["book"], r["market"], r["outcome"]): r for r in odds.rows}
    yankees = rows[("ev0001", "pinnacle", "moneyline", "home")]
    assert (yankees["team_id"], yankees["price"], yankees["kind"], yankees["fair"]) == (NYA, 1.66, "3pm", False)
    assert yankees["taken_at_utc"] == utc("2026-04-01T06:55:39")
    assert rows[("ev0001", "draftkings", "moneyline", "away")]["team_id"] == BOS
    over = rows[("ev0001", "pinnacle", "total", "over")]
    assert (over["line"], over["price"]) == (8.5, 1.95)
    assert ("ev0002", "pinnacle", "total", "over") not in rows  # the 0.9 price was impossible
    assert rows[("ev0002", "pinnacle", "moneyline", "away")]["team_id"] == SLN
    notes = "\n".join(odds.notes)
    assert "ev0005 (Boston Red Sox at Springfield Isotopes) left out: unknown team name" in notes
    assert "ev0002, pinnacle total: odd prices or sides left out" in notes


def test_a_reply_without_a_list_of_games_is_refused(config: Config) -> None:
    class Broken(FakeOddsApi):
        def __call__(self, url, params, timeout):
            return Reply(200, b'{"message": "something else"}', {"x-requests-used": "1"})

    api = make_api(config, Broken())
    api.counter.used = 0
    with pytest.raises(OddsApiError, match="no list of games"):
        api.historical_events(utc("2026-04-01T07:00"))


# ---------------------------------------------------------------- which days, and the check


@pytest.fixture
def april(dbs: Databases) -> Databases:
    save_games(dbs.history, 2026, [
        game_row("NYA202604010", date(2026, 4, 1), away_team_id=BOS, home_team_id=NYA),
        game_row("CHN202604010", date(2026, 4, 1), away_team_id=SLN, home_team_id=CHN),
        game_row("SEA202604010", date(2026, 4, 1), away_team_id=136, home_team_id=133),  # not listed by the API
        game_row("BOS202604020", date(2026, 4, 2), away_team_id=NYA, home_team_id=BOS),
        game_row("BOS202610200", date(2026, 10, 20), away_team_id=NYA, home_team_id=BOS, game_type="L"),
    ])
    return dbs


def test_the_check_picks_each_seasons_busiest_day_nearest_july_1(dbs: Databases) -> None:
    save_games(dbs.history, 2024, [
        game_row("NYA202406300", date(2024, 6, 30)), game_row("BOS202406300", date(2024, 6, 30), home_team_id=111,
                                                               away_team_id=147),
        game_row("NYA202407100", date(2024, 7, 10)), game_row("BOS202407100", date(2024, 7, 10), home_team_id=111,
                                                               away_team_id=147),
        game_row("NYA202407020", date(2024, 7, 2)),
    ])
    with Session(dbs.history) as session:
        assert check_dates(session, [2024, 2025], 5) == [date(2024, 6, 30)]  # 2025 has no games stored


def test_the_coverage_check_compares_the_listed_games_with_ours(
    config: Config, april: Databases, names: TeamNames
) -> None:
    fake = FakeOddsApi(used=100)
    api = make_api(config, fake)
    with Session(april.history) as session:
        lines = coverage_check(api, session, names, [date(2026, 4, 1)])
    (line,) = lines
    assert (line.listed, line.ours, line.matched) == (4, 3, 2)  # 4 games that ET day; Seattle isn't listed
    assert fake.asked[1][1]["date"] == "2026-04-01T07:00:00Z"  # 07:00 UTC: 3 PM Manila
    assert api.counter.used == 101  # the sports list is free, each date costs 1
    text = render_check(lines, api.counter.describe())
    assert "| 2026-04-01 | 4 | 3 | 2 | 2026-04-01 06:55 |" in text
    assert "It lists 2 of our 3 games" in text


# ---------------------------------------------------------------- the paid download


def test_the_download_resumes_and_never_pays_twice(config: Config, april: Databases, names: TeamNames) -> None:
    fake = FakeOddsApi(used=19_960)  # room for one 20-credit snapshot before 20,000
    api = make_api(config, fake)
    with Session(april.history) as session, pytest.raises(CreditLimitError):
        download_season(api, session, names, 2026, BOOKS)
    assert fake.odds_calls() == ["2026-04-01T07:00:00Z"]  # stopped before the second day's call

    fake.used = 0  # the plan's credits reset
    api = make_api(config, fake)
    with Session(april.history) as session:
        result = download_season(api, session, names, 2026, BOOKS)
    assert fake.odds_calls() == ["2026-04-01T07:00:00Z", "2026-04-02T07:00:00Z"]  # April 1 came from data/raw/
    assert (result.days, result.downloaded) == (2, 1)  # the October playoff game isn't a regular-season day
    assert result.rows is not None
    assert {row["us_date"] for row in result.rows.rows} == {date(2026, 4, 1), date(2026, 4, 2)}


def test_the_download_refuses_to_start_on_a_plan_without_enough_credits(
    config: Config, april: Databases, names: TeamNames
) -> None:
    fake = FakeOddsApi(used=470, limit=500)  # the free plan: 30 credits left, two days need 40
    api = make_api(config, fake)
    with Session(april.history) as session, pytest.raises(CreditLimitError, match="Only 30 credits are left"):
        download_season(api, session, names, 2026, BOOKS)
    assert fake.odds_calls() == []
