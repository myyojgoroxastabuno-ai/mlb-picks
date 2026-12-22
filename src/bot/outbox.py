"""The outbox: every Telegram message a job makes is saved, sent once, and retried if sending failed.

A job calls deliver() with a key that names what the message is about ("daily:2027-04-01",
"update:42", ...). The first call saves the text and sends it; later calls with the same key send
nothing, unless the earlier try failed (no internet, Telegram down), in which case they try again
with the saved text. So a repeat run never sends a message twice, and a missed one isn't lost.

A replay (python manage.py daily --date ...) saves its messages in data/replay.db and sends them
only when asked to (--send), so rehearsals never reach my phone by accident.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.pipeline.tables import Message

MAX_ERROR = 300  # the longest error text kept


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
        return f"Telegram: not sent ({self.error})."


def deliver(engine: Engine, key: str, kind: str, day: date | None, text: str, now: datetime,
            send: Callable[[str], Any] | None) -> Delivery:
    """Save `text` under `key` and send it once. With send=None it's only saved (a replay without --send)."""
    with Session(engine) as session, session.begin():
        row = session.scalars(select(Message).where(Message.key == key)).one_or_none()
        if row is not None and row.sent_at is not None:
            return Delivery(key, row.text, sent=True, already=True)
        if row is None:
            row = Message(key=key, kind=kind, us_date=day, text=text, made_at=now)
            session.add(row)
        text = row.text  # a retry sends what was saved the first time
    if send is None:
        return Delivery(key, text, sent=False, error="a replay sends only with --send")
    try:
        send(text)
    except Exception as err:  # any failure is saved, and the next run tries again
        error = (str(err) or type(err).__name__)[:MAX_ERROR]
        _finish(engine, key, None, error)
        return Delivery(key, text, sent=False, error=error)
    _finish(engine, key, now, None)
    return Delivery(key, text, sent=True)


def unsent(engine: Engine) -> list[Message]:
    """Messages whose sending failed, oldest first, for the next run to try again."""
    with Session(engine) as session:
        return list(session.scalars(select(Message).where(Message.sent_at.is_(None)).order_by(Message.made_at)))


def _finish(engine: Engine, key: str, sent_at: datetime | None, error: str | None) -> None:
    with Session(engine) as session, session.begin():
        row = session.scalars(select(Message).where(Message.key == key)).one()
        row.sent_at, row.error = sent_at, error
