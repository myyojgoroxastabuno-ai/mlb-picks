"""The missed-run alert: if the 3 PM picks haven't been made by 3:30 PM Manila, the next job says so.

The update, closing and results jobs each call check_missed_daily() first. On a day MLB has
games and no daily run is saved by the deadline (go-live bar 4d), the first of them to run hands
one alert to the outbox (src/bot/outbox.py) under the key "alert:missed-daily:<US date>", so it
goes out once a day, not every hour, and is tried again if Telegram can't be reached. If the
daily job itself crashed that day, its own alert has said so already, and this one stays quiet.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.bot.outbox import Delivery, deliver
from src.data.fetch import FetchError
from src.data.starters_live import stored_slate
from src.pipeline.sources import Job, current_slate
from src.pipeline.tables import DayRun, Message
from src.timeutil import MANILA, UTC, format_manila


def missed_key(day: date) -> str:
    return f"alert:missed-daily:{day.isoformat()}"


def failed_key(job: str, day: date) -> str:
    """The key of the alert sent when a job stops with an error (src/bot/notify.py)."""
    return f"alert:{job}-failed:{day.isoformat()}"


def deadline(day: date, settings: Any) -> datetime:
    """The picks deadline for a US date: 3:30 PM Manila that day (go-live bar 4d), in UTC."""
    clock = time.fromisoformat(settings.success.picks_deadline_manila)
    return datetime.combine(day, clock, tzinfo=MANILA).astimezone(UTC)


def missed_text(day: date, due: datetime) -> str:
    return (f"⚠️ PS5 alert: the 3 PM picks for US date {day:%a} {day.day} {day:%b} weren't made by "
            f"{format_manila(due, False)} "
            "Manila.\nWhat it means: no picks or price checks today unless the job runs.\n"
            "What to do: run python manage.py daily now (it still works while games haven't started), and check "
            "that the laptop was on, awake and plugged in at 3 PM.")


def check_missed_daily(job: Job, now: datetime, send: Callable[[str], Any] | None = None) -> Delivery | None:
    """Hand the missed-run alert to the outbox once, if the current slate's daily run is late. Returns the
    delivery when the alert was made now, else None."""
    if job.replay:
        return None
    day = current_slate(now, job.settings)
    due = deadline(day, job.settings)
    if now <= due:
        return None
    with Session(job.dbs.live) as live:
        if live.get(DayRun, day) is not None:
            return None
        made = live.scalars(select(Message.key).where(Message.key.in_([missed_key(day), failed_key("daily", day)])))
        if made.first() is not None:
            return None  # said already (sent, or waiting in the outbox for the next try)
        games = stored_slate(live, day)
    if not games:
        try:
            games, _ = job.sources.slate(day, now)
        except FetchError:
            games = None  # MLB didn't answer: better one alert too many than a silent missed day
    if games is not None and not any(g.played for g in games):
        return None  # no games that day: nothing was missed
    return deliver(job.dbs.live, missed_key(day), "alert", day, missed_text(day, due), now, send)
