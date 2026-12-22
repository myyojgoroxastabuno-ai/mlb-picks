"""Tests for src/data/health.py and `python manage.py health`, with every source faked."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import manage
from src.config import Config, load_config
from src.data import health
from src.data.fetch import Fetcher, FetchNetworkError, Reply
from src.data.health import FAIL, OK, WARN, SourceCheck, picks_blocked, run_health
from src.data.mlb_api import MlbApi
from src.data.tables import OddsLine, Weather
from src.db import Databases, Incident, open_databases
from src.timeutil import now_utc
from tests.helpers import game_row, save_games, save_venues

DAY = date(2027, 4, 2)
NOW = datetime(2027, 4, 2, 7, 0, tzinfo=UTC)


@pytest.fixture
def dbs(config: Config) -> Iterator[Databases]:
    databases = open_databases(config)
    yield databases
    databases.dispose()


class Phone:
    """Stands in for my Telegram chat: keeps every message sent to it."""

    def __init__(self, broken: bool = False) -> None:
        self.messages: list[str] = []
        self.broken = broken

    def __call__(self, text: str) -> None:
        if self.broken:
            raise RuntimeError("Telegram is down")
        self.messages.append(text)


def broken(source: str, detail: str = "it didn't answer: HTTP 401") -> tuple[str, Any]:
    return source, lambda: SourceCheck(source, FAIL, detail)


def working(source: str) -> tuple[str, Any]:
    return source, lambda: SourceCheck(source, OK, "answers")


def blocked(dbs: Databases, market: str) -> list[str]:
    with Session(dbs.live) as session:
        return [i.source for i in picks_blocked(session, market)]


# ---------------------------------------------------------------- incidents and alerts


def test_a_broken_source_sends_an_alert_and_blocks_picks_until_it_works(dbs: Databases) -> None:
    phone = Phone()
    run = run_health(dbs.live, [broken("odds"), working("mlb")], phone, NOW)
    assert run.failed and run.opened == ["odds"]
    (alert,) = phone.messages
    assert alert.startswith("⚠️ PS5 alert: The Odds API needs a look")
    assert "What broke: it didn't answer: HTTP 401." in alert
    assert "What it means: no reference odds, so no picks until it's fixed." in alert
    assert "What to do: Check odds_api.key in config/secrets.toml" in alert
    assert "Moneyline and totals picks are off until a health check finds it working." in alert
    assert blocked(dbs, "moneyline") == ["odds"] and blocked(dbs, "total") == ["odds"]

    run_health(dbs.live, [broken("odds")], phone, NOW + timedelta(hours=1))
    assert len(phone.messages) == 1  # still broken: no second alert
    assert blocked(dbs, "moneyline") == ["odds"]

    fixed = run_health(dbs.live, [working("odds")], phone, NOW + timedelta(hours=2))
    assert fixed.closed == ["odds"]
    assert phone.messages[-1] == "✅ PS5: The Odds API works again. Picks are back on."
    assert blocked(dbs, "moneyline") == [] and blocked(dbs, "total") == []
    with Session(dbs.live) as session:
        incident = session.scalars(select(Incident)).one()
    assert (incident.opened_at, incident.closed_at) == (NOW, NOW + timedelta(hours=2))


def test_broken_weather_stops_totals_picks_only(dbs: Databases) -> None:
    run_health(dbs.live, [broken("weather")], Phone(), NOW)
    assert blocked(dbs, "total") == ["weather"] and blocked(dbs, "moneyline") == []


def test_a_warning_alerts_without_stopping_picks(dbs: Databases) -> None:
    phone = Phone()
    run_health(dbs.live, [("odds", lambda: SourceCheck("odds", WARN, "only 30 credits left this month"))], phone, NOW)
    assert phone.messages[0].startswith("⚠️ PS5 warning: The Odds API needs a look")
    assert "picks are off" not in phone.messages[0]
    assert blocked(dbs, "moneyline") == []
    run_health(dbs.live, [working("odds")], phone, NOW)
    assert phone.messages[-1] == "✅ PS5: The Odds API looks normal again."


def test_a_warning_that_becomes_a_failure_stops_picks(dbs: Databases) -> None:
    phone = Phone()
    run_health(dbs.live, [("odds", lambda: SourceCheck("odds", WARN, "only 30 credits left this month"))], phone, NOW)
    later = NOW + timedelta(hours=1)
    run_health(dbs.live, [broken("odds", "no credits left this month")], phone, later)
    assert blocked(dbs, "moneyline") == ["odds"]  # the failure turns picks off, though a warning was already open
    assert phone.messages[-1].startswith("⚠️ PS5 alert: The Odds API needs a look")
    with Session(dbs.live) as session:
        rows = list(session.scalars(select(Incident).order_by(Incident.id)))
    assert [(i.severity, i.closed_at) for i in rows] == [(WARN, later), (FAIL, None)]
    assert rows[1].opened_at == later  # the gate sees when the failure itself began
    run_health(dbs.live, [("odds", lambda: SourceCheck("odds", WARN, "only 30 credits left"))], phone, later)
    assert blocked(dbs, "moneyline") == []  # back to a warning: picks go again, the warning stays open


def test_a_fix_names_what_is_still_broken(dbs: Databases) -> None:
    phone = Phone()
    run_health(dbs.live, [broken("odds"), broken("mlb")], phone, NOW)
    run_health(dbs.live, [working("odds"), broken("mlb")], phone, NOW)
    assert phone.messages[-1] == "✅ PS5: The Odds API works again. Still broken: MLB Stats API."
    assert blocked(dbs, "moneyline") == ["mlb"]


def test_a_check_that_crashes_counts_as_broken(dbs: Databases) -> None:
    def crash() -> SourceCheck:
        raise ValueError("surprise")

    run = run_health(dbs.live, [("mlb", crash)], Phone(), NOW)
    assert run.checks[0].status == FAIL and "the check itself crashed (ValueError: surprise)" in run.checks[0].detail
    assert blocked(dbs, "moneyline") == ["mlb"]


def test_picks_stop_even_when_the_alert_cant_reach_telegram(dbs: Databases) -> None:
    run = run_health(dbs.live, [broken("mlb")], Phone(broken=True), NOW)
    assert len(run.unsent) == 1 and run.sent == []
    assert blocked(dbs, "moneyline") == ["mlb"]
    assert "1 message(s) couldn't reach Telegram; they're in today's log." in health.render(run)
    assert "tries again" not in health.render(run)


def test_an_alert_through_the_outbox_is_tried_again_by_the_next_job(dbs: Databases) -> None:
    from src.bot.outbox import flush, outbox_sender, unsent

    run = run_health(dbs.live, [broken("mlb")], outbox_sender(dbs.live, Phone(broken=True), NOW), NOW)
    assert len(run.unsent) == 1 and run.queued
    assert health.render(run).endswith("they're in today's log. The next job tries again.")
    [waiting] = unsent(dbs.live)
    assert waiting.kind == "alert" and waiting.text.startswith("⚠️ PS5 alert: MLB Stats API needs a look")
    phone = Phone()
    [retry] = flush(dbs.live, phone, NOW + timedelta(hours=1), timedelta(hours=12))
    assert retry.sent and "MLB Stats API needs a look" in phone.messages[0]


# ---------------------------------------------------------------- the MLB check


def schedule(*games: Mapping[str, Any]) -> bytes:
    by_day: dict[str, list[Mapping[str, Any]]] = {}
    for game in games:
        by_day.setdefault(game["officialDate"], []).append(game)
    return json.dumps({"dates": [{"date": d, "games": g} for d, g in sorted(by_day.items())]}).encode()


def listing(pk: int, day: date, state: str = "Final", away: int | None = 3, home: int | None = 4) -> dict[str, Any]:
    code = {"Final": "F", "Scheduled": "S", "In Progress": "I"}[state]
    abstract = {"Final": "Final", "Scheduled": "Preview", "In Progress": "Live"}[state]
    return {
        "gamePk": pk, "gameType": "R", "season": str(day.year), "gameDate": f"{day}T23:05:00Z",
        "officialDate": day.isoformat(),
        "status": {"abstractGameState": abstract, "codedGameState": code, "detailedState": state},
        "teams": {"away": {"team": {"id": 111}, "score": away}, "home": {"team": {"id": 147}, "score": home}},
        "venue": {"id": 3, "name": "Fenway Park"}, "doubleHeader": "N", "gameNumber": 1, "dayNight": "night",
        "scheduledInnings": 9,
    }


def mlb_with(tmp_path: Path, body: bytes | Exception) -> MlbApi:
    def site(url: str, params: Mapping[str, str] | None, timeout: float) -> Reply:
        if isinstance(body, Exception):
            raise body
        return Reply(200, body)

    return MlbApi(Fetcher(tmp_path, transport=site, sleep=lambda _: None, retries=0), "https://statsapi.mlb.com/api/v1")


def test_the_mlb_check_passes_a_normal_schedule(tmp_path: Path) -> None:
    body = schedule(listing(1, DAY - timedelta(days=1)), listing(2, DAY, "Scheduled", None, None))
    check = health.check_mlb(mlb_with(tmp_path, body), DAY, 2)
    assert (check.status, check.detail) == (OK, "answers; 1 games on Apr 02")


@pytest.mark.parametrize("games, complaint", [
    ([listing(1, DAY - timedelta(days=1), away=-1)], "negative runs in games 1"),
    ([listing(1, DAY - timedelta(days=1), away=None)], "finished games without a score: 1"),
    ([listing(n, DAY - timedelta(days=1), "In Progress") for n in range(3)], "3 of yesterday's games still aren't"),
])
def test_the_mlb_check_catches_strange_or_stale_data(tmp_path: Path, games: list[dict[str, Any]],
                                                    complaint: str) -> None:
    check = health.check_mlb(mlb_with(tmp_path, schedule(*games)), DAY, 2)
    assert check.status == FAIL and complaint in check.detail


def test_the_mlb_check_fails_when_mlb_doesnt_answer(tmp_path: Path) -> None:
    check = health.check_mlb(mlb_with(tmp_path, FetchNetworkError("Couldn't reach statsapi.mlb.com")), DAY, 2)
    assert check.status == FAIL and check.detail.startswith("it didn't answer")


# ---------------------------------------------------------------- the weather check


def forecast(temperature: float | None = 18.0, hours: int = 24) -> bytes:
    return json.dumps({"hourly": {
        "time": [f"2027-04-02T{h:02d}:00" for h in range(hours)],
        "temperature_2m_previous_day1": [temperature] * hours, "relative_humidity_2m_previous_day1": [60] * hours,
        "wind_speed_10m_previous_day1": [12.0] * hours, "precipitation_previous_day1": [0.0] * hours,
    }}).encode()


def weather_check(tmp_path: Path, body: bytes, asked: list[dict[str, Any]] | None = None) -> SourceCheck:
    def transport(url: str, params: dict[str, Any], timeout: float) -> Reply:
        (asked if asked is not None else []).append(params)
        return Reply(200, body)

    fetcher = Fetcher(tmp_path, transport=transport, sleep=lambda _: None)
    return health.check_weather(fetcher, "https://previous-runs-api.open-meteo.com/v1/forecast", 42.3, -71.1, DAY)


def test_the_weather_check_passes_a_normal_forecast_and_catches_impossible_values(tmp_path: Path) -> None:
    asked: list[dict[str, Any]] = []
    assert weather_check(tmp_path, forecast(), asked).status == OK
    assert "temperature_2m_previous_day1" in asked[0]["hourly"]  # the same day-1 values the history uses
    hot = weather_check(tmp_path, forecast(temperature=99.0))
    assert hot.status == FAIL and hot.detail == "its temperature values are impossible, like 99.0"
    gone = weather_check(tmp_path, forecast(temperature=None))
    assert gone.status == FAIL and gone.detail == "most of today's temperature values are missing"
    assert weather_check(tmp_path, b'{"hourly": {}}').status == FAIL


# ---------------------------------------------------------------- the odds check


def odds_check(config: Config, tmp_path: Path, reply: Reply, budget: Any = None) -> SourceCheck:
    fetcher = Fetcher(tmp_path, transport=lambda url, params, timeout: reply, sleep=lambda _: None)
    return health.check_odds(config, fetcher, 50, budget)


def test_the_odds_check_reads_the_credits_left(config: Config, tmp_path: Path) -> None:
    fine = odds_check(config, tmp_path, Reply(200, b"[]", {"x-requests-remaining": "480", "x-requests-used": "20"}))
    assert (fine.status, fine.detail) == (OK, "answers; 480 credits left this month")
    low = odds_check(config, tmp_path, Reply(200, b"[]", {"x-requests-remaining": "30", "x-requests-used": "470"}))
    assert (low.status, low.detail) == (WARN, "30 credits left this month (warning below 50)")
    refused = odds_check(config, tmp_path, Reply(401, b'{"message": "API key is not valid."}'))
    assert refused.status == FAIL and "API key is not valid" in refused.detail


def test_low_credits_count_our_own_budget_and_alert_in_the_approved_words(config: Config, tmp_path: Path) -> None:
    @dataclass
    class Budget:
        left: int
        monthly: int = 400

    plenty = Reply(200, b"[]", {"x-requests-remaining": "480", "x-requests-used": "20"})
    fine = odds_check(config, tmp_path, plenty, Budget(left=300))
    assert (fine.status, fine.detail) == (OK, "answers; 300 credits left in this month's budget of 400")
    low = odds_check(config, tmp_path, plenty, Budget(left=45))
    assert (low.status, low.detail) == (WARN, "45 credits left in this month's budget of 400 (warning below 50)")
    assert health.alert_text(low).split("\n") == [
        "⚠️ PS5 warning: The Odds API needs a look",
        "What broke: 45 credits left in this month's budget of 400 (warning below 50).",
        "What it means: closing prices for picks and leans come first; other closing waves may be skipped.",
        "What to do: nothing if the month ends within a few days. Otherwise check your plan at the-odds-api.com.",
    ]
    # the plan's own count wins when it's lower (credits spent outside this program)
    short = odds_check(config, tmp_path, Reply(200, b"[]", {"x-requests-remaining": "20", "x-requests-used": "480"}),
                       Budget(left=300))
    assert short.detail == "20 credits left this month (warning below 50)"
    overspent = odds_check(config, tmp_path, plenty, Budget(left=-4))
    assert overspent.detail.startswith("0 credits left in this month's budget")


def test_the_odds_budget_comes_from_live_db(dbs: Databases, config: Config) -> None:
    from src.pipeline.tables import OddsCall

    assert health.odds_budget(None, config.settings) is None
    with Session(dbs.live) as session, session.begin():
        session.add(OddsCall(us_date=now_utc().date(), source="odds_api", kind="3pm", taken_at=now_utc(), cost=2,
                             remaining=478))
    budget = health.odds_budget(dbs.live, config.settings)
    assert (budget.monthly, budget.spent, budget.plan_remaining) == (400, 2, 478)


def test_the_odds_check_fails_without_a_key(project: Path, tmp_path: Path) -> None:
    (project / "config" / "secrets.toml").unlink()
    config = load_config(project, environ={})
    check = odds_check(config, tmp_path, Reply(200, b"[]"))
    assert check.status == FAIL and "odds_api.key" in check.detail


# ---------------------------------------------------------------- the stored data


def test_the_history_check(dbs: Databases, config: Config) -> None:
    last = config.settings.history.last_season
    assert "no games stored yet" in health.check_history(dbs.history, last).detail
    save_games(dbs.history, last - 1, [game_row("NYA202504010", date(last - 1, 4, 1))])
    assert f"the newest stored season is {last - 1}" in health.check_history(dbs.history, last).detail
    save_games(dbs.history, last, [game_row("NYA202604010", date(last, 4, 1))])
    good = health.check_history(dbs.history, last)
    assert good.status == OK and "runs, odds and weather look normal" in good.detail
    save_games(dbs.history, last, [game_row("NYA202604010", date(last, 4, 1), home_runs=-2)])
    assert "1 stored rows have negative runs" in health.check_history(dbs.history, last).detail


def test_the_history_check_needs_the_registers_mlb_ids(dbs: Databases, config: Config) -> None:
    from src.data.tables import save_players

    last = config.settings.history.last_season
    save_games(dbs.history, last, [game_row("NYA202604010", date(last, 4, 1))])
    with Session(dbs.history) as session, session.begin():
        save_players(session, [{"player_id": n, "retro_id": f"p{n:07d}", "name_first": "A", "name_last": "B"}
                               for n in range(1, 20)] + [{"player_id": -5, "retro_id": "newbi001"}])
    assert health.check_history(dbs.history, last).status == OK  # 1 new player of 20: normal
    with Session(dbs.history) as session, session.begin():
        save_players(session, [{"player_id": -n, "retro_id": f"temp{n:04d}"} for n in range(6, 12)])
    check = health.check_history(dbs.history, last)
    assert check.status == FAIL and "7 of 26 players have a temporary ID" in check.detail


def test_the_history_check_catches_impossible_odds_and_weather(dbs: Databases, config: Config) -> None:
    last = config.settings.history.last_season
    save_venues(dbs.history, [{"venue_id": 3, "name": "Fenway Park"}])
    save_games(dbs.history, last, [game_row("NYA202604010", date(last, 4, 1), venue_id=3)])
    with Session(dbs.history) as session, session.begin():
        session.add(OddsLine(source="odds_api", event_id="e1", season=last, us_date=date(last, 4, 1), home_team="A",
                             away_team="B", market="moneyline", outcome="home", book="pinnacle", price=75.0,
                             fair=False, kind="3pm"))
    assert "1 stored odds are outside 1.01 to 50" in health.check_history(dbs.history, last).detail
    with Session(dbs.history) as session, session.begin():
        session.query(OddsLine).delete()
        session.add(Weather(game_id="NYA202604010", venue_id=3, roof="open", forecast_for_utc=NOW, lead_hours=24,
                            temperature_c=80.0, source="open-meteo"))
    assert "1 weather rows have impossible temperature_c values" in health.check_history(dbs.history, last).detail


def test_the_live_database_check(tmp_path: Path) -> None:
    path = tmp_path / "live.db"
    path.write_bytes(b"x" * 1_000_000)
    assert health.check_live(path, 50).status == OK
    assert health.check_live(path, 1.1).status == WARN  # close to the limit
    assert "over the 0.5 MB limit" in health.check_live(path, 0.5).detail


# ---------------------------------------------------------------- the command


class FakeTelegram:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def __call__(self, method: str, token: str, payload: dict[str, Any]) -> dict[str, Any]:
        if method == "sendMessage":
            self.sent.append(payload["text"])
            return {"ok": True, "result": {"message_id": len(self.sent)}}
        return {"ok": True, "result": {"id": 1, "username": "ps5_bot"}}


def test_the_health_command_alerts_and_the_practice_alert_works(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    telegram = FakeTelegram()

    def nothing_answers(url: str, params: Mapping[str, str] | None, timeout: float) -> Reply:
        raise FetchNetworkError(f"Couldn't reach {url.split('/')[2]} (ConnectionError).")

    monkeypatch.setattr("src.bot.send.requests_transport", telegram)
    monkeypatch.setattr("src.data.fetch.requests_transport", nothing_answers)
    monkeypatch.setattr("src.data.fetch.time.sleep", lambda seconds: None)
    monkeypatch.setattr(manage, "ROOT", project)
    assert manage.main(["health"]) == 1
    out = capsys.readouterr().out
    assert "FAIL  MLB Stats API" in out and "FAIL  History database" in out and "OK    Telegram" in out
    assert any(text.startswith("⚠️ PS5 alert: MLB Stats API needs a look") for text in telegram.sent)

    assert manage.main(["health", "--test-alert"]) == 0
    assert telegram.sent[-1].startswith("⚠️ PS5 practice alert: The Odds API needs a look")
    assert "this is a practice alert; nothing is broken" in telegram.sent[-1]
