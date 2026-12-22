"""python manage.py placed, skip and note: what I did with a pick (Phase 7's /placed, /skip and /note do the same).

- placed NUMBER PRICE STAKE: I bet pick or price check NUMBER at my book's decimal PRICE for STAKE
  PHP. It warns me if the price is below the lowest odds worth taking, and checks the overbetting
  warnings in src/betting/behaviour.py. If I haven't sent my book's price for that pick with /odds,
  the bet's price counts as my book's price too (once per pick, for go-live bar 4b), judged exactly
  as /odds judges it, while its game hasn't started.
- skip NUMBER REASON: I didn't bet it, and why. A skipped pick is still graded on paper, so we can
  see later whether skipping helped.
- note NUMBER TEXT: anything I want to remember about a pick.

Bets and skips can be logged until the pick is graded, so a result can never decide what gets
logged; a cancelled pick takes no bets. Notes can be added any time. Nothing here places a bet
anywhere: it's my own record of what I did.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.betting.behaviour import Limits, MyBet, PickNow, day_label, overbetting_warnings
from src.betting.edge import edge
from src.betting.odds import american_to_decimal, price_ok
from src.betting.stakes import daily_cap, single_stake
from src.data.errors import DataError
from src.pipeline.book_price import latest_chance, log_book_price
from src.pipeline.ledger import Ledger, ledger_now
from src.pipeline.sources import Job
from src.pipeline.tables import CANCELLED, CHANGED, DROPPED, PICK, PLACED, SKIPPED, Bet, BookPrice, Note, Pick

MAX_TEXT = 500  # the longest skip reason or note kept, in characters


class BetLogError(DataError):
    """A bet, skip or note that can't be logged. The message says why, in plain words."""


@dataclass
class BetLogged:
    number: int
    label: str
    action: str  # placed, skipped or note
    text: str  # what to tell me
    warnings: list[str] = field(default_factory=list)


def bad_odds(price: float) -> str:
    """What to say about odds that aren't decimal odds a book could offer, with a hint for American odds."""
    text = "Odds must be decimal, from 1.01 to 50, like 2.50."
    if abs(price) >= 100:
        text += f" {price:+g} looks like American odds: that's {american_to_decimal(price):.2f} in decimal."
    return text


def find_pick(session: Session, day: date, number: int) -> Pick:
    """Pick or price check `number` of US date `day`, as numbered in that day's 3 PM message."""
    pick = session.scalars(select(Pick).where(Pick.us_date == day, Pick.number == number)).one_or_none()
    if pick is None:
        numbers = sorted(session.scalars(select(Pick.number).where(Pick.us_date == day)))
        known = f"the numbers are {numbers[0]} to {numbers[-1]}" if numbers else "that day has no picks or price checks"
        raise BetLogError(f"There's no number {number} for {day_label(day)}: {known}.")
    return pick


def not_suggested(pick: Pick) -> str | None:
    """Why the plan doesn't suggest betting this pick now, or None when it does."""
    if pick.kind != PICK:
        return f"pick {pick.number} is a price check, not a strong pick"
    if pick.state == CHANGED:
        return f"pick {pick.number} isn't a strong pick any more (it changed after 3 PM)"
    if pick.state == DROPPED:
        return f"pick {pick.number} was dropped: your book's price was below the lowest odds worth taking"
    return None


def pause_reason(ledger: Ledger) -> str | None:
    """Why picks are paused, in a few words, or None when they aren't."""
    risk = ledger.risk
    if risk.stopped:
        return f"the bankroll fell {risk.max_drawdown:.0%} below its start"
    if risk.review_needed:
        return f"{risk.max_streak} losses in a row, self-review not done"
    return ledger.manual_pause


def my_bets(session: Session) -> list[MyBet]:
    """Every bet I placed, with its pick's first pitch and grade."""
    rows = session.execute(select(Bet, Pick).join(Pick, Pick.id == Bet.pick_id).where(Bet.action == PLACED)
                           .order_by(Bet.logged_at, Bet.id)).all()
    return [MyBet(pick.id, bet.us_date, pick.label, int(bet.stake or 0), bet.logged_at, pick.first_pitch_utc,
                  pick.outcome, pick.settled_at) for bet, pick in rows]


def _open(pick: Pick, what: str) -> None:
    """Refuse a bet or skip on a cancelled or already graded pick."""
    if pick.state == CANCELLED:
        note = pick.state_note or "its game was called off"
        raise BetLogError(f"Pick {pick.number} was cancelled ({note}), so there's no {what} to log. Most books void "
                          "bets on a called-off game.")
    if pick.outcome is not None:
        raise BetLogError(f"Pick {pick.number} is already graded ({pick.outcome}). Log a {what} before the results "
                          "come in.")


def log_placed(job: Job, day: date, number: int, price: float, stake: float, now: datetime) -> BetLogged:
    """Log my bet on pick or price check `number` of US date `day`, with its warnings."""
    settings = job.settings
    if not price_ok(price):
        raise BetLogError(bad_odds(price))
    if not (stake >= 1 and float(stake).is_integer()):
        raise BetLogError(f"A stake is a whole number of pesos, like 100, not {stake:g}.")
    stake = int(stake)
    with Session(job.dbs.live) as live:
        pick = find_pick(live, day, number)
        _open(pick, "bet")
        before_pitch = pick.first_pitch_utc is None or pick.first_pitch_utc > now
        priced = live.scalars(select(BookPrice.id).where(BookPrice.pick_id == pick.id)).first() is not None
    promoted = False
    if before_pitch and not priced:  # the bet's price is my book's price: judge it as /odds would
        promoted = log_book_price(job, day, number, price, now).promoted
    with Session(job.dbs.live) as live, live.begin():
        pick = find_pick(live, day, number)
        shown = float(pick.min_odds)
        below = price < shown - 1e-9
        lines = []
        if below:
            lines.append(f"Warning: that's below {shown:.2f}, the lowest odds worth taking. At {price:.2f} the edge "
                         f"is {edge(latest_chance(live, pick), price):+.1%}, under the "
                         f"{settings.money.min_edge:.0%} a pick needs.")
        ledger = ledger_now(live, settings, until=now)
        limits = Limits(int(settings.money.max_picks_per_day), daily_cap(settings, ledger.bankroll),
                        float(settings.money.max_daily_stake_share), single_stake(settings))
        why_not = None if below and pick.state == DROPPED else not_suggested(pick)  # the price warning says it
        this = MyBet(pick.id, day, pick.label, stake, now, pick.first_pitch_utc)
        lines += overbetting_warnings(this, PickNow(number, pick.stake if pick.kind == PICK else 0, why_not),
                                      my_bets(live), limits, pause_reason(ledger))
        skipped = live.scalars(select(Bet.id).where(Bet.pick_id == pick.id, Bet.action == SKIPPED)).first()
        live.add(Bet(pick_id=pick.id, us_date=day, action=PLACED, price=float(price), stake=stake,
                     warnings=json.dumps(lines) if lines else None, logged_at=now))
        head = f"Logged: {stake:,} PHP on pick {number} ({pick.label}) at {price:.2f}"
        if not below:
            head += f", {'above' if price > shown + 1e-9 else 'at'} the {shown:.2f} minimum"
        head += "."
        if before_pitch and not priced:
            head += " It's now a strong pick. Logged for CLV." if promoted else " Logged for CLV."
        if skipped is not None:
            head += " This replaces your skip."
        return BetLogged(number, pick.label, PLACED, "\n".join([head, *lines]), lines)


def log_skip(job: Job, day: date, number: int, reason: str, now: datetime) -> BetLogged:
    """Log that I didn't bet pick or price check `number` of US date `day`, and why."""
    reason = " ".join(reason.split())[:MAX_TEXT]
    if not reason:
        raise BetLogError("A skip needs a reason after the number, like: price too low.")
    with Session(job.dbs.live) as live, live.begin():
        pick = find_pick(live, day, number)
        _open(pick, "skip")
        placed = live.scalars(select(Bet).where(Bet.pick_id == pick.id, Bet.action == PLACED)
                              .order_by(Bet.logged_at)).first()
        if placed is not None:
            raise BetLogError(f"You logged a bet on pick {number} ({placed.stake:,} PHP at {placed.price:.2f}), so "
                              "it can't be skipped too.")
        live.add(Bet(pick_id=pick.id, us_date=day, action=SKIPPED, reason=reason, logged_at=now))
        text = f"Logged: you skipped pick {number} ({pick.label}): {reason.rstrip('.!?')}."
        if pick.kind == PICK:
            text += " It's still graded on paper, so we can see later whether your skips helped."
        return BetLogged(number, pick.label, SKIPPED, text)


def log_note(job: Job, day: date, number: int, text: str, now: datetime) -> BetLogged:
    """Save a note on pick or price check `number` of US date `day`."""
    text = " ".join(text.split())[:MAX_TEXT]
    if not text:
        raise BetLogError("A note needs some text after the number.")
    with Session(job.dbs.live) as live, live.begin():
        pick = find_pick(live, day, number)
        live.add(Note(pick_id=pick.id, us_date=day, text=text, logged_at=now))
        return BetLogged(number, pick.label, "note", f"Note saved on pick {number} ({pick.label}).")
