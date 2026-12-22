"""Tests for src/bot/outbox.py: each message is saved, sent once, and retried when sending failed."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.bot.outbox import NOT_ASKED, OutboxError, deliver, flush, late_line, outbox_sender, unsent
from src.db import open_databases
from src.pipeline.tables import Message
from tests.pipeline_helpers import utc

DAY = date(2027, 4, 1)
AT = utc("2027-04-01T07:00")  # 3 PM Manila


class Phone:
    """A fake Telegram: records what it was sent, or fails while `down` is set."""

    def __init__(self):
        self.got: list[str] = []
        self.down: str | None = None

    def __call__(self, text: str) -> None:
        if self.down:
            raise RuntimeError(self.down)
        self.got.append(text)


@pytest.fixture
def live(config):
    dbs = open_databases(config)
    yield dbs.live
    dbs.dispose()


def saved(engine) -> list[Message]:
    with Session(engine) as session:
        return list(session.scalars(select(Message).order_by(Message.id)))


def test_a_message_is_sent_once(live):
    phone = Phone()
    first = deliver(live, "daily:2027-04-01", "daily", DAY, "Picks!", AT, phone)
    assert first.sent and not first.already and first.describe() == "Telegram: sent."
    again = deliver(live, "daily:2027-04-01", "daily", DAY, "Different text", AT + timedelta(minutes=5), phone)
    assert again.already and again.text == "Picks!" and again.describe() == "Telegram: already sent earlier."
    assert phone.got == ["Picks!"]
    [row] = saved(live)
    assert (row.key, row.kind, row.us_date, row.text, row.made_at, row.sent_at, row.error) == (
        "daily:2027-04-01", "daily", DAY, "Picks!", AT, AT, None)


def test_a_failed_send_is_saved_and_the_retry_sends_the_first_text_marked_late(live):
    phone = Phone()
    phone.down = "Couldn't reach Telegram (ConnectTimeout)."
    failed = deliver(live, "daily:2027-04-01", "daily", DAY, "Picks!", AT, phone)
    assert not failed.sent and failed.error == "Couldn't reach Telegram (ConnectTimeout)."
    assert failed.describe().endswith("The next job tries again.")
    assert [m.key for m in unsent(live)] == ["daily:2027-04-01"]
    phone.down = None
    soon = deliver(live, "daily:2027-04-01", "daily", DAY, "New text", AT + timedelta(minutes=5), phone)
    assert soon.sent and phone.got == ["Picks!"]  # within 10 minutes: not marked late
    assert saved(live)[0].sent_at == AT + timedelta(minutes=5) and saved(live)[0].error is None
    assert unsent(live) == []


def test_a_retry_long_after_says_when_it_was_written(live):
    phone = Phone()
    phone.down = "no internet"
    deliver(live, "daily:2027-04-01", "daily", DAY, "Picks!", AT, phone)
    phone.down = None
    deliver(live, "daily:2027-04-01", "daily", DAY, "Picks!", AT + timedelta(hours=6), phone)
    assert phone.got == [f"{late_line(AT)}\nPicks!"]
    assert late_line(AT).startswith("(Sent late: this was written at 3:00 PM Thu 1 Apr, Manila.")


def test_without_a_sender_it_is_only_saved(live):
    kept = deliver(live, "daily:2025-07-02", "daily", date(2025, 7, 2), "Replay", AT, None)
    assert not kept.sent and kept.error == NOT_ASKED
    assert kept.describe() == "Telegram: not sent (a replay sends only with --send)."
    [row] = saved(live)
    assert row.sent_at is None and row.error is None
    phone = Phone()
    sent = deliver(live, "daily:2025-07-02", "daily", date(2025, 7, 2), "Replay", AT, phone)  # now with --send
    assert sent.sent and phone.got == ["Replay"]


def test_flush_retries_recent_failures_oldest_first_and_stops_when_telegram_is_down(live):
    phone = Phone()
    phone.down = "down"
    deliver(live, "results:2027-04-01", "results", DAY, "Results", AT - timedelta(hours=20), phone)  # too old
    deliver(live, "daily:2027-04-01", "daily", DAY, "Picks", AT, phone)
    deliver(live, "update:1", "update", DAY, "Update", AT + timedelta(hours=1), phone)
    deliver(live, "replay:1", "daily", DAY, "Never asked", AT, None)  # not a failure: never tried
    later = AT + timedelta(hours=2)
    tried = flush(live, phone, later, timedelta(hours=12))
    assert [(d.key, d.sent) for d in tried] == [("daily:2027-04-01", False)]  # stops at the first failure
    phone.down = None
    tried = flush(live, phone, later, timedelta(hours=12))
    assert [(d.key, d.sent) for d in tried] == [("daily:2027-04-01", True), ("update:1", True)]
    assert phone.got == [f"{late_line(AT)}\nPicks", f"{late_line(AT + timedelta(hours=1))}\nUpdate"]
    assert flush(live, phone, later, timedelta(hours=12)) == []
    assert {m.key for m in unsent(live)} == {"results:2027-04-01", "replay:1"}


def test_long_errors_are_cut(live):
    phone = Phone()
    phone.down = "x" * 1000
    failed = deliver(live, "k", "alert", None, "Alert", AT, phone)
    assert len(failed.error) == 300 and len(saved(live)[0].error) == 300


def test_the_outbox_sender_saves_each_alert_and_says_when_telegram_failed(live):
    assert outbox_sender(live, None, AT) is None
    phone = Phone()
    send = outbox_sender(live, phone, AT)
    send("⚠️ PS5 alert: one")
    send("⚠️ PS5 alert: two")
    assert phone.got == ["⚠️ PS5 alert: one", "⚠️ PS5 alert: two"]
    phone.down = "no internet"
    with pytest.raises(OutboxError, match="no internet") as caught:
        outbox_sender(live, phone, AT + timedelta(hours=1))("⚠️ PS5 alert: three")
    assert caught.value.queued
    rows = saved(live)
    assert [r.kind for r in rows] == ["alert"] * 3 and len({r.key for r in rows}) == 3
    assert [r.text for r in unsent(live)] == ["⚠️ PS5 alert: three"]
