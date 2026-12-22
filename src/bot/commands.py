"""The bot's commands: what I can send it in Telegram, and its replies (Phase 7, step 3).

The listener (src/bot/listener.py) reads new messages and hands each one to answer(). Only my own
chat (telegram.chat_id in the secrets) gets an answer: a message from any other chat gets no reply
at all, so a stranger can't even tell the bot is there.

Pick numbers always mean the latest 3 PM message, until the next one.

    /today                  the latest 3 PM message's picks and price checks, with their status now
    /odds 4 2.15            my book's price for number 4 (src/pipeline/book_price.py)
    /placed 1 3.10 100      I bet number 1 at 3.10 for 100 PHP (src/pipeline/bet_log.py)
    /skip 1 price too low   I didn't bet number 1, and why
    /note 1 any text        a note on number 1
    /stats                  bankroll, record, CLV and the go-live gate so far
    /pause reason           stop picks (shadow leans are still logged); /resume starts them again
    /resume reviewed        after 5 losses in a row, once the self-review is done
    /resume restart         after the bankroll fell 25% below its start
    /help                   the list

Every command that writes (odds, placed, skip, note, pause, resume) first takes data/job.lock, like
the same commands in manage.py, so it never writes while a job is running. A rehearsal on a past
day (python manage.py bot --replay DATE) works on data/replay.db, and every reply says so.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.betting.odds import price_ok
from src.betting.stakes import daily_cap
from src.bot.messages import (
    HELP,
    REPLAY_LINE,
    TodayItem,
    short_names,
    shorten,
    stats_text,
    titles,
    today_text,
    why_no_picks,
)
from src.bot.notify import team_codes
from src.data.errors import DataError
from src.logs import get_logger
from src.pipeline.bet_log import log_note, log_placed, log_skip
from src.pipeline.book_price import bad_odds, log_book_price
from src.pipeline.ledger import add_event, ledger_now
from src.pipeline.lock import JobBusyError
from src.pipeline.paper_test import paper_stats
from src.pipeline.sources import Job, current_slate
from src.pipeline.tables import PLACED, SKIPPED, Bet, DayRun, LiveGame, Parlay, Pick

log = get_logger("bot")

Lock = Callable[[str], AbstractContextManager[object]]


class UsageError(Exception):
    """A command I couldn't read: the message says how to send it."""


@dataclass
class Context:
    """What a command works on: the job's databases, the US date its numbers mean, and the time."""

    job: Job
    day: date  # the US date of the latest 3 PM message when I sent the command (a rehearsal: the replayed day)
    now: datetime  # when the command counts as made: when I sent it
    lock: Lock  # data/job.lock for a command that writes (no lock in a rehearsal)
    read_at: datetime | None = None  # what /today and /stats show the state as of (default: `now`)

    @property
    def shown_at(self) -> datetime:
        return self.read_at or self.now

    @property
    def settings(self) -> Any:
        return self.job.settings

    @property
    def replay(self) -> bool:
        return bool(self.job.replay)


def latest_day(session: Session, now: datetime, settings: Any) -> date:
    """The US date of the latest 3 PM message: the current slate, else the last earlier day with games."""
    today = current_slate(now, settings)
    run = session.scalars(select(DayRun.us_date).where(DayRun.us_date <= today, DayRun.status != "no_games")
                          .order_by(DayRun.us_date.desc()).limit(1)).first()
    return run if run is not None else today


def is_mine(chat_id: int | str, my_chat: str) -> bool:
    return str(chat_id).strip() == str(my_chat).strip()


def answer(text: str, chat_id: int | str, my_chat: str, context: Callable[[], Context]) -> str | None:
    """The reply to one message, or None for a chat that isn't mine (no reply at all)."""
    if not is_mine(chat_id, my_chat):
        return None
    words = (text or "").split()
    if not words or not words[0].startswith("/"):
        return "Send a command, like /today. /help lists them all."
    name = words[0][1:].split("@", 1)[0].lower()  # "/odds@ps5_bot" in a group is /odds
    if name in ("help", "start"):
        return HELP
    handler = HANDLERS.get(name)
    if handler is None:
        return f"I don't know /{name}. Send /help for the list."
    try:
        ctx = context()
    except DataError as err:
        return str(err)
    except Exception:  # the database couldn't be read, say: still a plain reply, and the log has the details
        log.exception("Opening the data for %s failed", words[0])
        return f"Sorry, /{name} didn't work: something unexpected went wrong. It's in today's log file."
    try:
        reply = handler(ctx, words[1:])
    except JobBusyError:
        reply = (f"A Project PS5 job is running right now, so /{name} changed nothing. Send it again in a few "
                 "minutes.")
    except (UsageError, DataError) as err:  # bad input, a pick that doesn't exist: plain words
        reply = str(err)
    except Exception:  # never a traceback on my phone; the log has the details
        log.exception("The command %s failed", words[0])
        reply = f"Sorry, /{name} didn't work: something unexpected went wrong. It's in today's log file."
    reply = shorten(reply, team_codes(ctx.job))  # labels and warnings name teams in full
    return f"{REPLAY_LINE}\n{reply}" if ctx.replay else reply


# ---------------------------------------------------------------- reading what I typed


def _number(word: str, usage: str) -> int:
    if not re.fullmatch(r"\d{1,3}", word):
        raise UsageError(usage)
    return int(word)


def _odds(word: str, usage: str) -> float:
    try:
        price = float(word.replace(",", "."))
    except ValueError:
        raise UsageError(usage) from None
    if not price_ok(price):
        raise UsageError(bad_odds(price))
    return price


def _stake(word: str, usage: str) -> float:
    cleaned = re.sub(r"(?i)php|₱|,", "", word)
    try:
        return float(cleaned)
    except ValueError:
        raise UsageError(usage) from None


ODDS_USAGE = "I couldn't read that. Send the number, then your book's decimal odds, like this: /odds 4 2.15"
PLACED_USAGE = ("I couldn't read that. Send the number, your book's decimal odds and your stake in PHP, like this: "
                "/placed 1 3.10 100")
SKIP_USAGE = "I couldn't read that. Send the number, then why you didn't bet it, like this: /skip 1 price too low"
NOTE_USAGE = "I couldn't read that. Send the number, then your note, like this: /note 1 ArenaPlus only had 3.00"
RESUME_USAGE = ("Send /resume to undo your own /pause, /resume reviewed after the self-review (5 losses in a row), "
                "or /resume restart after the 25% drop.")


# ---------------------------------------------------------------- the commands


def cmd_today(ctx: Context, args: Sequence[str]) -> str:
    teams = team_codes(ctx.job)
    with Session(ctx.job.dbs.live) as session:
        run = session.get(DayRun, ctx.day)
        if run is None:
            return today_text(ctx.day, ctx.shown_at, [], None, 0, 0, ran=False)
        picks = list(session.scalars(select(Pick).where(Pick.us_date == ctx.day).order_by(Pick.number)))
        games = {g.game_id: g for g in session.scalars(select(LiveGame).where(
            LiveGame.game_id.in_({p.game_id for p in picks})))}
        bets = list(session.scalars(select(Bet).where(Bet.us_date == ctx.day).order_by(Bet.logged_at, Bet.id)))
        placed = {b.pick_id: (int(b.stake or 0), float(b.price or 0)) for b in bets if b.action == PLACED}
        skipped = {b.pick_id for b in bets if b.action == SKIPPED}
        items = []
        for pick in picks:
            game = games.get(pick.game_id)
            title, _ = titles(pick, game, short_names(game, teams))
            started = pick.first_pitch_utc is not None and pick.first_pitch_utc <= ctx.shown_at
            items.append(TodayItem(pick.number, title, pick.kind, pick.state, pick.state_note, int(pick.stake or 0),
                                   float(pick.min_odds), pick.book_price, pick.first_pitch_utc, started, pick.outcome,
                                   pick.profit, placed.get(pick.id), pick.id in skipped and pick.id not in placed))
        parlay = session.scalars(select(Parlay).where(Parlay.us_date == ctx.day)).one_or_none()
        ledger = ledger_now(session, ctx.settings, until=ctx.shown_at)
        staked = sum(stake for stake, _ in placed.values())
        return today_text(ctx.day, ctx.shown_at, items, parlay, staked, daily_cap(ctx.settings, ledger.bankroll),
                          why_no_picks(run))


def cmd_odds(ctx: Context, args: Sequence[str]) -> str:
    if len(args) != 2:
        raise UsageError(ODDS_USAGE)
    number, price = _number(args[0], ODDS_USAGE), _odds(args[1], ODDS_USAGE)
    with ctx.lock("odds"):
        logged = log_book_price(ctx.job, ctx.day, number, price, ctx.now)
    return logged.text


def cmd_placed(ctx: Context, args: Sequence[str]) -> str:
    if len(args) != 3:
        raise UsageError(PLACED_USAGE)
    number, price = _number(args[0], PLACED_USAGE), _odds(args[1], PLACED_USAGE)
    stake = _stake(args[2], PLACED_USAGE)
    with ctx.lock("placed"):
        logged = log_placed(ctx.job, ctx.day, number, price, stake, ctx.now)
    return logged.text


def cmd_skip(ctx: Context, args: Sequence[str]) -> str:
    if len(args) < 2:
        raise UsageError(SKIP_USAGE)
    number = _number(args[0], SKIP_USAGE)
    with ctx.lock("skip"):
        logged = log_skip(ctx.job, ctx.day, number, " ".join(args[1:]), ctx.now)
    return logged.text


def cmd_note(ctx: Context, args: Sequence[str]) -> str:
    if len(args) < 2:
        raise UsageError(NOTE_USAGE)
    number = _number(args[0], NOTE_USAGE)
    with ctx.lock("note"):
        logged = log_note(ctx.job, ctx.day, number, " ".join(args[1:]), ctx.now)
    return logged.text


def cmd_stats(ctx: Context, args: Sequence[str]) -> str:
    today = ctx.day if ctx.replay else current_slate(ctx.shown_at, ctx.settings)
    with Session(ctx.job.dbs.live) as session:
        return stats_text(paper_stats(session, ctx.settings, today, ctx.shown_at, ctx.replay), ctx.settings)


REVIEW_WORDS = "{n} losses in a row. Answer the self-review questions in the alert, then send /resume reviewed"
RESTART_WORDS = ("the bankroll fell {drop:.0%} below its start. Read the checklist in Part C of docs/master-prompt.md, "
                 "then send /resume restart")
OWN_PAUSE_WORDS = "your own /pause is still on. Send /resume to end it"


def _stop_words(risk: Any) -> str | None:
    """Which stop rule holds picks, and how to clear it, or None."""
    if risk.stopped:
        return RESTART_WORDS.format(drop=risk.max_drawdown)
    if risk.review_needed:
        return REVIEW_WORDS.format(n=risk.max_streak)
    return None


def cmd_pause(ctx: Context, args: Sequence[str]) -> str:
    reason = " ".join(" ".join(args).split())[:200]
    with ctx.lock("pause"), Session(ctx.job.dbs.live) as session, session.begin():
        ledger = ledger_now(session, ctx.settings, until=ctx.now)
        if ledger.manual_pause:
            return f"Picks are already paused ({ledger.manual_pause}). Send /resume to start again."
        add_event(session, "pause", ctx.now, reason or None)
    why = f" ({reason})" if reason else ""
    return (f"Picks are paused{why}. The 3 PM message will say \"no picks today\" and why; shadow leans are still "
            "logged for the gate. Send /resume to start again.")


def cmd_resume(ctx: Context, args: Sequence[str]) -> str:
    """/resume undoes my own /pause; /resume reviewed and /resume restart clear the two stop rules."""
    what = args[0].lower() if args else ""
    if len(args) > 1 or what not in ("", "reviewed", "restart"):
        raise UsageError(RESUME_USAGE)
    with ctx.lock("resume"), Session(ctx.job.dbs.live) as session, session.begin():
        ledger = ledger_now(session, ctx.settings, until=ctx.now)
        risk = ledger.risk
        own = [OWN_PAUSE_WORDS] if ledger.manual_pause else []
        if what == "":
            stop = _stop_words(risk)
            if ledger.manual_pause is None:
                return f"Picks are paused by a stop rule: {stop}" if stop else "Picks aren't paused."
            add_event(session, "resume", ctx.now)
            if stop:
                return f"Your pause is over, but picks are still paused by a stop rule: {stop}"
            return "Picks are back on from the next 3 PM run."
        if what == "reviewed":
            if not risk.review_needed:
                return "There's no self-review waiting: picks aren't paused for losses in a row."
            add_event(session, "review_done", ctx.now)
            others = ([RESTART_WORDS.format(drop=risk.max_drawdown)] if risk.stopped else []) + own
            if not others:
                return ("Self-review noted. Picks are back on from the next 3 PM run, and the losing streak starts "
                        "at 0.")
            return f"Self-review noted, and the losing streak starts at 0. But picks stay paused: {others[0]}"
        if not risk.stopped:
            return "Picks weren't stopped by the 25% drop, so there's nothing to restart."
        add_event(session, "restart", ctx.now)
        others = ([REVIEW_WORDS.format(n=risk.max_streak)] if risk.review_needed else []) + own
        reply = "Restarted." if others else "Restarted: picks are back on from the next 3 PM run."
        if risk.bankroll <= risk.stop_level + 1e-9:
            reply += (f" The bankroll is still {risk.drop_from_start:.0%} below its start, so the next graded pick "
                      "stops picks again. The usual way back is the Part C checklist and a fresh 8-week paper test.")
        return f"{reply} But picks stay paused: {others[0]}" if others else reply


HANDLERS: dict[str, Callable[[Context, Sequence[str]], str]] = {
    "today": cmd_today, "odds": cmd_odds, "placed": cmd_placed, "skip": cmd_skip, "note": cmd_note,
    "stats": cmd_stats, "pause": cmd_pause, "resume": cmd_resume,
}
