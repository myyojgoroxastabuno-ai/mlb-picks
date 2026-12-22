"""python manage.py odds NUMBER PRICE: my book's price for a pick or price check (Phase 7's /odds does the same).

Every pick and price check shows the lowest odds worth taking. When I type in my book's price:

- the edge is worked out again at that price, with the latest blended chance (after any starter change);
- a strong pick stays strong at 3% or more; below that it's "dropped": I shouldn't bet it, and it's
  never graded;
- a price check becomes a strong pick at 3% or more, with the fixed stake, if picks aren't paused and
  the day's limits still allow one more (3 strong picks, 2 a game, stakes within 6% of the bankroll);
- every price is logged in book_prices, so the results job can measure its CLV (go-live bar 4b).

A price can't be logged after first pitch, or for a cancelled or graded pick.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.betting.behaviour import day_label
from src.betting.edge import edge, is_strong, shown_min_odds
from src.betting.odds import american_to_decimal, price_ok
from src.betting.stakes import daily_cap, single_stake
from src.data.errors import DataError
from src.pipeline.ledger import ledger_now
from src.pipeline.sources import Job
from src.pipeline.tables import (
    CANCELLED,
    CHANGED,
    DROPPED,
    OPEN,
    PICK,
    STILL_GOOD,
    BookPrice,
    Parlay,
    Pick,
    PickUpdate,
)


class BookPriceError(DataError):
    """A book price that can't be logged. The message says why, in plain words."""


@dataclass
class Logged:
    number: int
    label: str
    promoted: bool  # a price check became a strong pick
    kind: str  # pick or price_check, after this price
    state: str
    price: float
    edge: float
    min_odds: float
    stake: int
    text: str  # what to tell me


def bad_odds(price: float) -> str:
    """What to say about odds that aren't decimal odds a book could offer, with a hint for American odds."""
    text = "Odds must be decimal, from 1.01 to 50, like 2.50."
    if abs(price) >= 100:
        text += f" {price:+g} looks like American odds: that's {american_to_decimal(price):.2f} in decimal."
    return text


def find_pick(session: Session, day: date, number: int, error: type[DataError] | None = None) -> Pick:
    """Pick or price check `number` of US date `day`, as numbered in that day's 3 PM message."""
    pick = session.scalars(select(Pick).where(Pick.us_date == day, Pick.number == number)).one_or_none()
    if pick is None:
        numbers = sorted(session.scalars(select(Pick.number).where(Pick.us_date == day)))
        known = f"the numbers are {numbers[0]} to {numbers[-1]}" if numbers else "that day has no picks or price checks"
        raise (error or BookPriceError)(f"There's no number {number} for {day_label(day)}: {known}.")
    return pick


def latest_chance(session: Session, pick: Pick) -> float:
    """The pick's blended chance now: the last re-check's (after a starter change), else the 3 PM one."""
    update = session.scalars(select(PickUpdate).where(PickUpdate.pick_id == pick.id, PickUpdate.chance.is_not(None))
                             .order_by(PickUpdate.at.desc(), PickUpdate.id.desc())).first()
    return float(update.chance) if update is not None else float(pick.chance)


def room_for_one_more(session: Session, job: Job, pick: Pick, now: datetime) -> str | None:
    """Why the day can't take one more strong pick, or None when it can."""
    money = job.settings.money
    ledger = ledger_now(session, job.settings, until=now)
    if ledger.paused:
        return f"picks are paused ({ledger.paused})"
    strong = list(session.scalars(select(Pick).where(Pick.us_date == pick.us_date, Pick.kind == PICK,
                                                     Pick.state.not_in((DROPPED, CANCELLED)))))
    if len(strong) >= money.max_picks_per_day:
        return f"the day already has {money.max_picks_per_day} strong picks"
    if sum(1 for p in strong if p.game_id == pick.game_id) >= money.max_picks_per_game:
        return f"this game already has {money.max_picks_per_game} picks"
    parlay = session.scalars(select(Parlay).where(Parlay.us_date == pick.us_date)).one_or_none()
    staked = sum(p.stake for p in strong) + (parlay.stake if parlay is not None else 0)
    cap = daily_cap(job.settings, ledger.bankroll)
    if staked + single_stake(job.settings) > cap + 1e-9:
        return f"the day's stakes would pass {money.max_daily_stake_share:.0%} of the bankroll ({cap:,.0f} PHP)"
    return None


def log_book_price(job: Job, day: date, number: int, price: float, now: datetime) -> Logged:
    """Log my book's price for pick or price check `number` of US date `day`, and judge it again."""
    settings = job.settings
    min_edge = settings.money.min_edge
    if not price_ok(price):
        raise BookPriceError(bad_odds(price))
    with Session(job.dbs.live) as live, live.begin():
        pick = find_pick(live, day, number)
        if pick.state == CANCELLED:
            raise BookPriceError(f"Pick {number} was cancelled ({pick.state_note or 'its game was called off'}).")
        if pick.outcome is not None:
            raise BookPriceError(f"Pick {number} is already graded ({pick.outcome}).")
        if pick.first_pitch_utc is not None and pick.first_pitch_utc <= now:
            raise BookPriceError(f"Pick {number}'s game has started, so a price for it can't count any more.")
        chance = latest_chance(live, pick)
        new_edge = edge(chance, price)
        strong = is_strong(new_edge, min_edge)
        promoted, why_not = False, None
        if pick.kind == PICK:
            state = (STILL_GOOD if pick.state in (DROPPED, CHANGED) else pick.state) if strong else DROPPED
        else:
            state = pick.state
            if strong:
                why_not = room_for_one_more(live, job, pick, now)
                if why_not is None:
                    pick.kind, pick.stake, pick.promoted_at, promoted = PICK, single_stake(settings), now, True
                    state = OPEN if pick.state != CHANGED else STILL_GOOD
        shown = shown_min_odds(chance, min_edge)
        pick.book_price, pick.price, pick.edge, pick.min_odds = float(price), float(price), new_edge, shown
        pick.state, pick.updated_at = state, now
        text = _verdict(pick, price, new_edge, shown, strong, promoted, why_not)
        live.add(BookPrice(pick_id=pick.id, us_date=day, game_id=pick.game_id, market=pick.market, side=pick.side,
                           price=float(price), logged_at=now, edge=new_edge, promoted=promoted))
        live.add(PickUpdate(pick_id=pick.id, at=now, reason="price", state=state, detail=text, chance=chance,
                            edge=new_edge))
        return Logged(number, pick.label, promoted, pick.kind, state, float(price), new_edge, shown, pick.stake, text)


def _verdict(pick: Pick, price: float, new_edge: float, shown: float, strong: bool, promoted: bool,
             why_not: str | None) -> str:
    head = f"Pick {pick.number} ({pick.label}): at your book's {price:.2f} the edge is {new_edge:+.1%}"
    if pick.kind == PICK and promoted:
        return f"{head}, so it's now a strong pick. Stake {pick.stake:,} PHP. Logged for CLV."
    if pick.kind == PICK and strong:
        return f"{head}: still a strong pick. Stake {pick.stake:,} PHP. Logged for CLV."
    if pick.kind == PICK:
        return (f"{head}, below {shown:.2f}, the lowest odds worth taking: don't bet it. It's dropped and won't be "
                "graded. Logged for CLV.")
    if strong:
        return f"{head}, enough for a strong pick, but {why_not}, so it stays a price check. Logged for CLV."
    return f"{head}: not worth a bet (it needs {shown:.2f} or better). Logged for CLV."
