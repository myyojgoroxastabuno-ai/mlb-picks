"""The overbetting warnings: tell me when I bet more, or more often, than the plan suggests.

The Brief says: "Warn me if I bet more, or more often, than suggested, or raise stakes right after
a loss." Each bet I log with /placed (or python manage.py placed) is checked for six warnings:

1. stake        my stakes on one pick add up to more than its suggested stake;
2. not a pick   the plan doesn't suggest the bet: it's a price check, or a starter change or my
                book's price took the pick off the list;
3. too many     it's my 4th pick (or more) bet on one US date, past the 3 strong picks a day;
4. over the cap my stakes on one US date add up to more than 6% of the bankroll;
5. paused       picks are paused (a stop rule, or my own /pause) and I bet anyway;
6. chasing      I raised my stake right after a loss.

A warning never blocks a bet. It's shown to me at once and saved with the bet, so a weekly review
can look back. The limits are the same settings the picks use ([money]). Nothing here reads the
database: src/pipeline/bet_log.py gathers my bets and calls overbetting_warnings().
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

GRADED = ("win", "loss", "push")  # a void bet neither won nor lost, so it can't start a chase


@dataclass(frozen=True)
class MyBet:
    """One bet I placed, with what the warnings need from its pick."""

    pick_id: int
    us_date: date
    label: str  # the pick, like "New York Yankees to win vs Boston Red Sox"
    stake: int  # PHP
    logged_at: datetime
    first_pitch: datetime | None = None
    outcome: str | None = None  # the pick's grade once its game is over: win, loss, push or void
    settled_at: datetime | None = None  # when the results job graded it


@dataclass(frozen=True)
class PickNow:
    """The pick being bet, as it stands when I log the bet."""

    number: int
    suggested: int  # its suggested stake in PHP (0 for a price check)
    not_suggested: str | None = None  # why the plan doesn't suggest betting it now, or None when it does


@dataclass(frozen=True)
class Limits:
    """The plan's limits, from the settings."""

    max_bets_per_day: int  # money.max_picks_per_day: 3
    daily_cap: float  # PHP: money.max_daily_stake_share of the bankroll now
    cap_share: float  # money.max_daily_stake_share: 0.06, for the message
    plan_stake: int  # the fixed stake: 1% of the starting bankroll


def day_label(day: date) -> str:
    """A US date as the messages show it: Wed 2 Jul."""
    return f"{day:%a} {day.day} {day:%b}"


def ordinal(n: int) -> str:
    """1st, 2nd, 3rd, 4th, ... 11th, 12th, 13th, ... 21st."""
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def last_settled(bets: Sequence[MyBet], before: datetime) -> MyBet | None:
    """My latest bet whose game was graded before `before`, by first pitch (a void one doesn't count)."""
    done = [b for b in bets if b.outcome in GRADED and b.settled_at is not None and b.settled_at <= before]
    if not done:
        return None
    return max(done, key=lambda b: (b.first_pitch or b.logged_at, b.logged_at))


def overbetting_warnings(new: MyBet, pick: PickNow, earlier: Sequence[MyBet], limits: Limits,
                         paused: str | None = None) -> list[str]:
    """The warnings for a bet I just logged (`new`), given my bets before it, in the order above."""
    warnings = []
    on_pick = [b for b in earlier if b.pick_id == new.pick_id]
    pick_total = new.stake + sum(b.stake for b in on_pick)
    if pick.suggested > 0 and pick_total > pick.suggested:
        mine = f"your bets on it now add up to {pick_total:,}" if on_pick else f"you bet {pick_total:,}"
        warnings.append(f"Warning: the suggested stake is {pick.suggested:,} PHP and {mine}. A bigger stake doesn't "
                        "add edge; it only makes the swings bigger.")
    if pick.not_suggested:
        warnings.append(f"Warning: {pick.not_suggested}, so the plan didn't suggest this bet.")
    same_day = [b for b in earlier if b.us_date == new.us_date]
    picks_bet = {b.pick_id for b in same_day}
    if new.pick_id not in picks_bet and len(picks_bet) + 1 > limits.max_bets_per_day:
        warnings.append(f"Warning: this is your {ordinal(len(picks_bet) + 1)} bet for {day_label(new.us_date)}. The "
                        f"plan allows at most {limits.max_bets_per_day} strong picks a day.")
    day_total = new.stake + sum(b.stake for b in same_day)
    if day_total > limits.daily_cap + 1e-9:
        warnings.append(f"Warning: your stakes for {day_label(new.us_date)} are now {day_total:,} PHP, above the "
                        f"daily cap of {limits.daily_cap:,.0f} PHP ({limits.cap_share:.0%} of the bankroll).")
    if paused:
        warnings.append(f"Warning: you logged a bet while picks are paused: {paused}.")
    last = last_settled(earlier, new.logged_at)
    if last is not None and last.outcome == "loss" and new.stake > last.stake:
        warnings.append(f"Warning: you raised your stake to {new.stake:,} PHP right after a loss ({last.label}, "
                        f"{last.stake:,} PHP). That's chasing. The plan's stake stays {limits.plan_stake:,} PHP.")
    return warnings
