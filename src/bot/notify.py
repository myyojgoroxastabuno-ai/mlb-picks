"""Hand the jobs' messages to the outbox (src/bot/outbox.py), which sends each one once.

The daily job calls send_daily() after the 3 PM run is saved, and the update job calls
send_update() with its changes. Every live job first calls send_waiting(), which tries again
the messages Telegram didn't take in the last messages.retry_hours hours (no internet at 3 PM,
say).

A blocked day (a broken source, no odds) is tried again by the next daily run, so its
"no picks today" message has a key of its own: the picks of a later, successful run still go
out under the day's usual key.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.bot.messages import UpdateView, daily_message, mlb_reason, short_names, titles, update_text
from src.bot.outbox import Delivery, Send, deliver, flush
from src.data.errors import DataError
from src.data.teams import TeamCodes
from src.pipeline.sources import Job
from src.pipeline.tables import PICK, DayRun, LiveGame, Parlay, Pick
from src.pipeline.update import Updated


def daily_key(day: date, status: str) -> str:
    return f"daily-blocked:{day.isoformat()}" if status == "blocked" else f"daily:{day.isoformat()}"


def team_codes(job: Job) -> TeamCodes | None:
    """The teams file for short names, or None (the messages then use the saved labels) if it's missing."""
    try:
        return TeamCodes.load(job.root)
    except (DataError, OSError, KeyError, ValueError):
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


def _pitcher(name: Any) -> str:
    if name is None or name == "":
        return "TBD"
    return f"pitcher {name}" if isinstance(name, int) else str(name)


def update_views(job: Job, result: Updated) -> list[UpdateView]:
    """The update run's changes, with short team names, ready for the message."""
    updates = [u for u in result.updates if u.update_id is not None and u.pick_id is not None]
    if not updates:
        return []
    teams = team_codes(job)
    with Session(job.dbs.live) as session:
        picks = {p.id: p for p in session.scalars(select(Pick).where(Pick.id.in_([u.pick_id for u in updates])))}
        games = {g.game_id: g for g in session.scalars(
            select(LiveGame).where(LiveGame.game_id.in_({p.game_id for p in picks.values()})))}
        legs: set[int] = set()
        for parlay in session.scalars(select(Parlay).where(Parlay.us_date.in_({p.us_date for p in picks.values()}))):
            legs |= set(json.loads(parlay.legs))
        session.expunge_all()
    views = []
    for u in updates:
        pick = picks[u.pick_id]
        game = games.get(pick.game_id)
        names = short_names(game, teams)
        _, short = titles(pick, game, names)
        views.append(UpdateView(
            u.number, u.kind, pick.kind == PICK, u.state, pick.game_id, short, names.get("away", "the away team"),
            names.get("home", "the home team"), game.game_number if game else 0, pick.us_date,
            reason=mlb_reason(game.status if game else None),
            starters=[(names.get(side, f"{side} team"), _pitcher(before), _pitcher(after))
                      for side, before, after in u.starters],
            model_chance=u.model_chance, chance=u.chance, edge=u.edge, price=u.price, min_odds=u.min_odds,
            old_min_odds=pick.min_odds, first_pitch=u.first_pitch, in_parlay=pick.id in legs))
    return views


def send_update(job: Job, result: Updated, at: datetime, send: Send | None) -> Delivery | None:
    """Send one message for an update run's changes, once. None when nothing changed for a pick."""
    views = update_views(job, result)
    text = update_text(at, views, float(job.settings.money.min_edge), job.replay)
    if text is None:
        return None
    first = min(u.update_id for u in result.updates if u.update_id is not None)
    return deliver(job.dbs.live, f"update:{first}", "update", result.day, text, at, send)
