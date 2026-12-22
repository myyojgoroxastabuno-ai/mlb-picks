"""The outbox: every Telegram message a job makes is saved, sent once, and retried if sending failed.

A job calls deliver() with a key that names what the message is about ("daily:2027-04-01",
"update:42", ...). The first call saves the text and sends it; a later call with the same key
sends nothing, unless the earlier try failed (no internet, Telegram down). The next jobs also
call flush(), which tries every message that failed in the last messages.retry_hours hours
again, oldest first, with the text saved the first time and a "(Sent late ...)" line on top.
So a repeat run never sends a message twice, and a missed one isn't lost.

A replay (python manage.py daily --date ...) saves its messages in data/replay.db and sends them
only when asked to (--send), so rehearsals never reach my phone by accident.

Alerts from code that only knows a send(text) function (the health check) go through
outbox_sender(), which gives each alert a key of its own.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.pipeline.tables import Message
from src.timeutil import format_manila

MAX_ERROR = 300  # the longest error text kept
LATE_AFTER = timedelta(minutes=10)  # a retry this long after the message was made says it's late
NOT_ASKED = "a replay sends only with --send"

Send = Callable[[str], Any]


@dataclass
class Delivery:
    key: str
    text: str
    sent: bool  # Telegram took it (now or earlier)
    already: bool = False  # it had been sent before this call
    error: str | None = None  # why sending failed, or why it wasn't sent

    def describe(self) -> str:
        if self.already:
            return "Telegram: already sent earlier."
        if self.sent:
            return "Telegram: sent."
        if self.error == NOT_ASKED:
            return f"Telegram: not sent ({NOT_ASKED})."
        return f"Telegram: not sent ({self.error}). The next job tries again."


class OutboxError(Exception):
    """Telegram didn't take a message; it's saved, and the next job tries again."""

    queued = True  # the message waits in the outbox


def late_line(made_at: datetime) -> str:
    return f"(Sent late: this was written at {format_manila(made_at)}, Manila. Telegram couldn't be reached then.)"


def deliver(engine: Engine, key: str, kind: str, day: date | None, text: str, now: datetime,
            send: Send | None) -> Delivery:
    """Save `text` under `key` and send it once. With send=None it's only saved (a replay without --send)."""
    with Session(engine) as session, session.begin():
        row = session.scalars(select(Message).where(Message.key == key)).one_or_none()
        if row is not None and row.sent_at is not None:
            return Delivery(key, row.text, sent=True, already=True)
        if row is None:
            row = Message(key=key, kind=kind, us_date=day, text=text, made_at=now)
            session.add(row)
        text, made_at = row.text, row.made_at  # a retry sends what was saved the first time
    if send is None:
        return Delivery(key, text, sent=False, error=NOT_ASKED)
    return _send(engine, key, text, made_at, now, send)


def flush(engine: Engine, send: Send, now: datetime, within: timedelta) -> list[Delivery]:
    """Try again every message whose sending failed in the last `within`, oldest first.

    It stops at the first failure: if Telegram is down for one message, it's down for the rest.
    Older failed messages are left alone, since their news is stale (a pick whose game has started).
    """
    with Session(engine) as session:
        rows = [(m.key, m.text, m.made_at) for m in session.scalars(
            select(Message).where(Message.sent_at.is_(None), Message.error.is_not(None),
                                  Message.made_at >= now - within).order_by(Message.made_at, Message.id))]
    done = []
    for key, text, made_at in rows:
        delivery = _send(engine, key, text, made_at, now, send)
        done.append(delivery)
        if not delivery.sent:
            break
    return done


def outbox_sender(engine: Engine, send: Send | None, now: datetime, kind: str = "alert") -> Send | None:
    """A send(text) function that goes through the outbox: each text is saved, sent once and retried if
    it fails. It raises OutboxError when Telegram didn't take the text, so the caller can report it."""
    if send is None:
        return None

    def through_outbox(text: str) -> None:
        digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
        delivery = deliver(engine, f"{kind}:{now:%Y%m%dT%H%M%S}:{digest}", kind, None, text, now, send)
        if not delivery.sent:
            raise OutboxError(delivery.error or "not sent")

    return through_outbox


def unsent(engine: Engine) -> list[Message]:
    """Messages not sent (yet), oldest first."""
    with Session(engine) as session:
        return list(session.scalars(select(Message).where(Message.sent_at.is_(None)).order_by(Message.made_at)))


def _send(engine: Engine, key: str, text: str, made_at: datetime, now: datetime, send: Send) -> Delivery:
    late = now - made_at > LATE_AFTER
    try:
        send(f"{late_line(made_at)}\n{text}" if late else text)
    except Exception as err:  # any failure is saved, and the next job tries again
        error = (str(err) or type(err).__name__)[:MAX_ERROR]
        _finish(engine, key, None, error)
        return Delivery(key, text, sent=False, error=error)
    _finish(engine, key, now, None)
    return Delivery(key, text, sent=True)


def _finish(engine: Engine, key: str, sent_at: datetime | None, error: str | None) -> None:
    with Session(engine) as session, session.begin():
        row = session.scalars(select(Message).where(Message.key == key)).one()
        row.sent_at, row.error = sent_at, error
