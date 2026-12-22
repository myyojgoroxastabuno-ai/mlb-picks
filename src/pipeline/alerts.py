"""The missed-run alert: if the 3 PM picks haven't been made by 3:30 PM Manila, the next job says so.

The update, closing and results jobs each call check_missed_daily() first. On a day MLB has
games and no daily run is saved by the deadline (go-live bar 4d), the first of them to run sends
one Telegram alert and notes it in the alerts table, so it goes out once a day, not every hour.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.data.fetch import FetchError
from src.data.starters_live import stored_slate
from src.pipeline.sources import Job, current_slate
from src.pipeline.tables import Alert, DayRun
from src.timeutil import MANILA, UTC, format_manila

MISSED_DAILY = "missed_daily"


def deadline(day: date, settings: Any) -> datetime:
    """The picks deadline for a US date: 3:30 PM Manila that day (go-live bar 4d), in UTC."""
    clock = time.fromisoformat(settings.success.picks_deadline_manila)
    return datetime.combine(day, clock, tzinfo=MANILA).astimezone(UTC)


def missed_text(day: date, due: datetime) -> str:
    return (f"⚠️ PS5 alert: the 3 PM picks for US date {day:%a %d %b} weren't made by {format_manila(due, False)} "
            "Manila.\nWhat it means: no picks or price checks today unless the job runs.\n"
            "What to do: run python manage.py daily now (it still works while games haven't started), and check "
            "that the laptop was on, awake and plugged in at 3 PM.")


def check_missed_daily(job: Job, now: datetime, send: Callable[[str], Any] | None = None) -> str | None:
    """Send the missed-run alert once, if the current slate's daily run is late. Returns the alert's text, if sent."""
    if job.replay:
        return None
    day = current_slate(now, job.settings)
    due = deadline(day, job.settings)
    if now <= due:
        return None
    with Session(job.dbs.live) as live:
        if live.get(DayRun, day) is not None:
            return None
        if live.scalars(select(Alert).where(Alert.kind == MISSED_DAILY, Alert.us_date == day)).first() is not None:
            return None
        games = stored_slate(live, day)
    if not games:
        try:
            games, _ = job.sources.slate(day, now)
        except FetchError:
            games = None  # MLB didn't answer: better one alert too many than a silent missed day
    if games is not None and not any(g.played for g in games):
        return None  # no games that day: nothing was missed
    text = missed_text(day, due)
    if send is not None:
        try:
            send(text)
        except Exception as err:  # Telegram down: the job carries on, and the next job tries the alert again
            return f"{text}\n(Not sent: {err})"
    with Session(job.dbs.live) as live, live.begin():
        live.add(Alert(kind=MISSED_DAILY, us_date=day, sent_at=now, text=text))
    return text
