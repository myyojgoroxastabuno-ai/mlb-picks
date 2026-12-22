"""Hand the jobs' messages to the outbox (src/bot/outbox.py), which sends each one once.

The daily job calls send_daily() after the 3 PM run is saved. Every live job first calls
send_waiting(), which tries again the messages Telegram didn't take in the last
messages.retry_hours hours (no internet at 3 PM, say).

A blocked day (a broken source, no odds) is tried again by the next daily run, so its
"no picks today" message has a key of its own: the picks of a later, successful run still go
out under the day's usual key.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from src.bot.messages import daily_message
from src.bot.outbox import Delivery, Send, deliver, flush
from src.data.errors import DataError
from src.data.teams import TeamCodes
from src.pipeline.sources import Job
from src.pipeline.tables import DayRun


def daily_key(day: date, status: str) -> str:
    return f"daily-blocked:{day.isoformat()}" if status == "blocked" else f"daily:{day.isoformat()}"


def team_codes(job: Job) -> TeamCodes | None:
    """The teams file for short names, or None (the messages then use the saved labels) if it's missing."""
    try:
        return TeamCodes.load(job.root)
    except DataError:
        return None


def send_daily(job: Job, day: date, now: datetime, send: Send | None) -> Delivery | None:
    """Send the 3 PM message for `day` once. None when there's nothing to send (no run saved, or no games)."""
    with Session(job.dbs.live) as session:
        run = session.get(DayRun, day)
        status = run.status if run is not None else None
        text = daily_message(session, job.settings, team_codes(job), day, job.replay)
    if status is None or text is None:
        return None
    return deliver(job.dbs.live, daily_key(day, status), "daily", day, text, now, send)


def send_waiting(job: Job, now: datetime, send: Send | None) -> list[Delivery]:
    """Try again the live messages that failed in the last messages.retry_hours hours."""
    if job.replay or send is None:
        return []
    return flush(job.dbs.live, send, now, timedelta(hours=float(job.settings.messages.retry_hours)))
