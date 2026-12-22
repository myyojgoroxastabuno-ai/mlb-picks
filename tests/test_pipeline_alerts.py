"""Tests for src/pipeline/alerts.py: the missed-run alert when the 3 PM picks weren't made by 3:30 PM."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import manage
from src.bot.outbox import flush
from src.data.fetch import FetchError
from src.data.starters_live import save_slate
from src.db import open_databases
from src.model.registry import Registry
from src.pipeline.alerts import check_missed_daily, deadline, failed_key, missed_key
from src.pipeline.sources import Job
from src.pipeline.tables import DayRun, Message
from tests.pipeline_helpers import REPLAY_DAY, FakeSources, slate_game, us_day, utc

DAY = us_day(REPLAY_DAY)
GAMES = [slate_game("NYA202606150", "2026-06-15T23:05"), slate_game("ATL202606150", "2026-06-15T23:20")]
NIGHT = utc("2026-06-15T13:00")  # 9 PM Manila: the first update run after the 3:30 PM deadline


@pytest.fixture
def job(project, config):
    dbs = open_databases(config)
    yield lambda sources: Job(config, project, dbs, Registry.load(project), sources)
    dbs.dispose()


class Outbox:
    def __init__(self, fail: Exception | None = None):
        self.sent: list[str] = []
        self.fail = fail

    def __call__(self, text: str) -> None:
        if self.fail is not None:
            raise self.fail
        self.sent.append(text)


def alerts(the_job) -> list[Message]:
    """The alerts in the outbox."""
    with Session(the_job.dbs.live) as session:
        found = list(session.scalars(select(Message).where(Message.kind == "alert")))
        session.expunge_all()
    return found


def test_the_deadline_is_3_30_pm_manila():
    from src.config import load_config
    from tests.conftest import REPO

    assert deadline(DAY, load_config(REPO, environ={}).settings) == utc("2026-06-15T07:30")


def test_no_alert_before_the_deadline(job):
    outbox = Outbox()
    assert check_missed_daily(job(FakeSources(GAMES, {})), utc("2026-06-15T07:29"), outbox) is None
    assert outbox.sent == []


def test_a_missed_day_is_alerted_once(job):
    the_job, outbox = job(FakeSources(GAMES, {})), Outbox()
    delivery = check_missed_daily(the_job, NIGHT, outbox)
    assert delivery is not None and delivery.sent
    text = delivery.text
    assert text.startswith("⚠️ PS5 alert: the 3 PM picks for US date Mon 15 Jun weren't made by 3:30 PM")
    assert "python manage.py daily" in text
    assert outbox.sent == [text]
    # the next update, the closing runs and next afternoon's results job stay quiet
    for later in ("2026-06-15T14:00", "2026-06-15T14:30", "2026-06-16T02:00", "2026-06-16T06:00"):
        assert check_missed_daily(the_job, utc(later), outbox) is None
    assert len(outbox.sent) == 1
    [alert] = alerts(the_job)
    assert alert.key == missed_key(DAY) and alert.us_date == DAY and alert.sent_at == NIGHT


def test_no_alert_when_the_daily_job_ran(job):
    the_job, outbox = job(FakeSources(GAMES, {})), Outbox()
    with Session(the_job.dbs.live) as session, session.begin():
        session.add(DayRun(us_date=DAY, made_at=utc("2026-06-15T07:01"), status="blocked", on_time=True))
    assert check_missed_daily(the_job, NIGHT, outbox) is None
    assert outbox.sent == [] and alerts(the_job) == []


@pytest.mark.parametrize("games", [[], [slate_game("NYA202606150", "2026-06-15T23:05", state="postponed")]],
                         ids=["no games", "all postponed"])
def test_no_alert_on_a_day_without_games(job, games):
    outbox = Outbox()
    assert check_missed_daily(job(FakeSources(games, {})), NIGHT, outbox) is None
    assert outbox.sent == []


def test_the_stored_slate_counts_without_asking_mlb(job):
    @dataclass
    class Unreachable(FakeSources):
        def slate(self, day, now):
            raise AssertionError("the stored games should be enough")

    the_job, outbox = job(Unreachable([], {})), Outbox()
    with Session(the_job.dbs.live) as session, session.begin():
        save_slate(session, GAMES, utc("2026-06-15T05:00"))
    assert check_missed_daily(the_job, NIGHT, outbox) is not None
    assert len(outbox.sent) == 1


def test_mlb_down_still_alerts(job):
    @dataclass
    class Down(FakeSources):
        def slate(self, day, now):
            raise FetchError("MLB didn't answer")

    outbox = Outbox()
    assert check_missed_daily(job(Down([], {})), NIGHT, outbox) is not None
    assert len(outbox.sent) == 1


def test_an_alert_that_fails_to_send_is_tried_again(job):
    the_job = job(FakeSources(GAMES, {}))
    delivery = check_missed_daily(the_job, NIGHT, Outbox(fail=RuntimeError("Telegram is down")))
    assert delivery is not None and not delivery.sent and "Telegram is down" in (delivery.error or "")
    # the next job doesn't make it again: the outbox tries the saved one, with a line saying it's late
    outbox = Outbox()
    assert check_missed_daily(the_job, utc("2026-06-15T14:00"), outbox) is None
    [retry] = flush(the_job.dbs.live, outbox, utc("2026-06-15T14:00"), timedelta(hours=12))
    assert retry.sent and outbox.sent[0].startswith("(Sent late") and "weren't made by 3:30 PM" in outbox.sent[0]
    [alert] = alerts(the_job)
    assert alert.sent_at == utc("2026-06-15T14:00")


def test_no_second_alert_after_the_daily_job_crashed(job):
    the_job, outbox = job(FakeSources(GAMES, {})), Outbox()
    with Session(the_job.dbs.live) as session, session.begin():
        session.add(Message(key=failed_key("daily", DAY), kind="alert", us_date=DAY, text="the daily job failed",
                            made_at=utc("2026-06-15T07:02"), sent_at=utc("2026-06-15T07:02")))
    assert check_missed_daily(the_job, NIGHT, outbox) is None
    assert outbox.sent == []


def test_a_replay_never_alerts(job):
    outbox = Outbox()
    assert check_missed_daily(job(FakeSources(GAMES, {}, replay=True)), NIGHT, outbox) is None
    assert outbox.sent == []


def test_the_command_helper_sends_through_telegram_and_logs(job, config, monkeypatch):
    sent, logged = [], []

    def fake_telegram(method, token, payload):
        sent.append(payload["text"])
        return {"ok": True, "result": {"message_id": 1}}

    monkeypatch.setattr("src.bot.send.requests_transport", fake_telegram)
    catch = logging.Handler()
    catch.emit = logged.append
    log = logging.getLogger("ps5.alerts")
    log.addHandler(catch)
    try:
        manage.missed_daily_alert(config, job(FakeSources(GAMES, {})), NIGHT)
    finally:
        log.removeHandler(catch)
    assert len(sent) == 1 and "PS5 alert" in sent[0]
    assert [r.levelname for r in logged] == ["WARNING"] and "weren't made by 3:30 PM" in logged[0].getMessage()
