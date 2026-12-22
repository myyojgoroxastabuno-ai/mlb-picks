"""Hand the jobs' messages to the outbox (src/bot/outbox.py), which sends each one once.

The daily job calls send_daily() after the 3 PM run is saved, the update job send_update()
with its changes, and the results job send_results(), plus send_weekly() after Sunday's games
(Monday 2 PM in Manila). Every live job first calls send_waiting(), which tries again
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
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.bot.messages import (
    REPLAY_LINE,
    ResultLine,
    ResultsDay,
    ResultsView,
    UpdateView,
    daily_message,
    failed_text,
    gate_text,
    mlb_reason,
    results_text,
    short_names,
    stop_text,
    titles,
    update_text,
    weekly_text,
)
from src.bot.outbox import Delivery, Send, deliver, flush
from src.data.errors import DataError
from src.data.teams import TeamCodes
from src.db import ShadowLean
from src.pipeline.alerts import failed_key
from src.pipeline.ledger import Ledger
from src.pipeline.results import Results, profit_for, side_outcome
from src.pipeline.sources import Job
from src.pipeline.tables import (
    DROPPED,
    PICK,
    PLACED,
    PRICE_CHECK,
    Bet,
    DayRun,
    LiveGame,
    Message,
    OddsCall,
    OddsQuote,
    Parlay,
    Pick,
    RiskEvent,
)
from src.pipeline.update import Updated
from src.pipeline.weekly import PickNamer, weekly_summary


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


def gate_key(first: date) -> str:
    return f"gate:{first.isoformat()}"


def send_gate(job: Job, day: date, now: datetime, send: Send | None) -> Delivery | None:
    """The go-live gate's verdict, judged once the paper test's last US date has its results, and sent once.

    Live runs only: a replay can't judge the paper test, and in live mode the gate has already passed.
    """
    from src.pipeline.paper_test import paper_span

    settings = job.settings
    if job.replay or settings.project.mode == "live":
        return None
    span = paper_span(settings, day)
    if span is None or day < span.last:
        return None
    key = gate_key(span.first)
    with Session(job.dbs.live) as session:
        text = session.scalars(select(Message.text).where(Message.key == key)).one_or_none()
    if text is None:  # judged once; a later run only tries again to send it
        from src.betting.jobs import gate_job

        after = span.last + timedelta(days=1)
        judged = gate_job(job.config, job.dbs.history, job.registry, now, live=job.dbs.live, today=after)
        where = judged.report.relative_to(job.root) if judged.report.is_relative_to(job.root) else judged.report
        text = gate_text(judged.result, paper_span(settings, after), where.as_posix())
    return deliver(job.dbs.live, key, "gate", span.last, text, now, send)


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


def _result_day(session: Session, job: Job, teams: TeamCodes | None, day: date, main: bool,
                graded: set[int]) -> ResultsDay:
    """One date's part of the results message: on the main date everything, on an earlier one what was graded now."""
    picks = list(session.scalars(select(Pick).where(Pick.us_date == day).order_by(Pick.number)))
    games = {g.game_id: g for g in session.scalars(select(LiveGame).where(LiveGame.us_date == day))}
    mine: dict[int, list[Bet]] = {}
    for bet in session.scalars(select(Bet).where(Bet.us_date == day, Bet.action == PLACED).order_by(Bet.id)):
        mine.setdefault(bet.pick_id, []).append(bet)
    out = ResultsDay(day)
    for pick in picks:
        bets = mine.get(pick.id, [])
        if (pick.kind == PICK and not main and pick.id not in graded) or (pick.kind != PICK and not bets):
            continue
        game = games.get(pick.game_id)
        title, _ = titles(pick, game, short_names(game, teams))
        if game is not None and game.game_number:
            title = title.replace(f", game {game.game_number}", f" (game {game.game_number})")
        outcome = pick.outcome or side_outcome(pick.market, pick.side, pick.line, game)  # type: ignore[arg-type]
        own = [(int(b.stake or 0), float(b.price or 0), profit_for(outcome, b.stake or 0, b.price or 0)
                if outcome else None) for b in bets]
        out.lines.append(ResultLine(pick.number, title, pick.kind == PICK, pick.price,
                                    pick.outcome if pick.kind == PICK else outcome, pick.profit, pick.clv,
                                    dropped=pick.state == DROPPED, mine=own))
    parlay = session.scalars(select(Parlay).where(Parlay.us_date == day)).one_or_none()
    if parlay is not None and (main or parlay.outcome is not None):
        out.parlay = (len(json.loads(parlay.legs)), parlay.outcome, parlay.profit)
    if main:
        out.checks_clv = [p.clv for p in picks if p.kind == PRICE_CHECK and p.clv is not None and p.id not in mine]
        clvs = [x.clv for x in session.scalars(select(ShadowLean).where(ShadowLean.us_date == day))
                if x.clv is not None]
        out.leans, out.leans_clv = len(clvs), (sum(clvs) / len(clvs) if clvs else None)
        run = session.get(DayRun, day)
        if run is not None and run.status != "no_games":
            played = {g for g, x in games.items() if x.state not in ("postponed", "cancelled")}
            closed = set(session.scalars(select(OddsQuote.game_id).join(OddsCall, OddsQuote.call_id == OddsCall.id)
                                         .where(OddsCall.us_date == day, OddsCall.kind == "closing")))
            out.played, out.closed = len(played), len(played & closed)
    return out


def results_view(job: Job, result: Results) -> ResultsView:
    """The results run's dates: the main one in full, earlier ones (a suspended game, say) for what was graded now."""
    teams = team_codes(job)
    graded = set(result.graded.picks)
    days = []
    with Session(job.dbs.live) as session:
        for day in sorted(set(result.graded.dates)):
            main = day == result.day
            if main or day in result.graded.parlays or session.scalars(
                    select(Pick.id).where(Pick.us_date == day, Pick.id.in_(graded))).first() is not None:
                days.append(_result_day(session, job, teams, day, main, graded))
    risk = result.ledger.risk
    return ResultsView(days, result.ledger.bankroll, float(risk.start), int(risk.streak), result.ledger.paused,
                       job.replay)


def send_results(job: Job, result: Results, at: datetime, send: Send | None) -> Delivery | None:
    """Send the results message once. None on a day with nothing to report."""
    text = results_text(results_view(job, result))
    if text is None:
        return None
    return deliver(job.dbs.live, f"results:{result.day.isoformat()}", "results", result.day, text, at, send)


def pick_namer(teams: TeamCodes | None) -> PickNamer:
    """A pick's title with short team names, for the weekly summary."""
    def name(pick: Pick, game: LiveGame | None) -> str:
        return titles(pick, game, short_names(game, teams))[0]
    return name


def weekly_message(job: Job, first: date, at: datetime | None = None) -> str | None:
    """The summary of the week from Monday `first`, or None if the week had no games."""
    with Session(job.dbs.live) as session:
        week = weekly_summary(session, job.settings, first, pick_namer(team_codes(job)), at)
    return None if week is None else weekly_text(week, job.replay)


def send_weekly(job: Job, first: date, at: datetime, send: Send | None) -> Delivery | None:
    """Send the week's summary once. None for a week without games."""
    text = weekly_message(job, first, at)
    if text is None:
        return None
    return deliver(job.dbs.live, f"weekly:{first.isoformat()}", "weekly", first, text, at, send)


# ---------------------------------------------------------------- alerts


def send_stop_alert(job: Job, ledger: Ledger, at: datetime, send: Send | None) -> list[Delivery]:
    """The stop-rule alerts: one each time a stop rule fires (the 25% drop, or 5 losses in a row with the
    self-review). A stop fires again only after I cleared it (/resume restart or /resume reviewed)."""
    risk = ledger.risk
    stops = [kind for kind, holds in (("drawdown", risk.stopped), ("review", risk.review_needed)) if holds]
    deliveries = []
    for kind in stops:
        clears = "restart" if kind == "drawdown" else "review_done"
        with Session(job.dbs.live) as session:
            cleared = len(session.scalars(select(RiskEvent.id).where(RiskEvent.kind == clears,
                                                                     RiskEvent.at <= at)).all())
        text = stop_text(kind, risk.streak, risk.bankroll, risk.start)
        if job.replay:
            text = f"{REPLAY_LINE}\n{text}"
        deliveries.append(deliver(job.dbs.live, f"alert:stop:{kind}:{cleared}", "alert", None, text, at, send))
    return deliveries


def send_failure_alert(engine: Engine, job_name: str, day: date, error: str, at: datetime,
                       send: Send | None) -> Delivery:
    """The alert when a scheduled job stops with an error (its text already cleaned of secrets): once a job
    and US date, so an hourly job that keeps failing doesn't send it every hour."""
    return deliver(engine, failed_key(job_name, day), "alert", day, failed_text(job_name, day, error), at, send)
