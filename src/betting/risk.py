"""The bankroll, its drop from the start, the losing streak, and the two stop rules.

    Stop 1: the bankroll at or below 75% of its start (25% below; 7,500 PHP for 10,000)
            pauses all picks until I restart them.
    Stop 2: 5 lost picks in a row pause picks until I finish a self-review.

The bankroll is the start plus every settled bet, singles and parlays. The losing streak counts
lost single picks in the order the games started: a win resets it to 0, a void or push leaves
it as it was, and parlays don't count (they're tracked separately).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

OUTCOMES = ("win", "loss", "push", "void")
TOLERANCE = 1e-9


@dataclass(frozen=True)
class Settled:
    """One settled bet."""

    us_date: date
    first_pitch: datetime | None
    game_id: str
    kind: str  # single or parlay
    outcome: str  # win, loss, push or void
    profit: float  # PHP: stake x (price - 1) on a win, -stake on a loss, 0 on a push or void

    def __post_init__(self) -> None:
        if self.outcome not in OUTCOMES:
            raise ValueError(f"A bet's outcome is one of {', '.join(OUTCOMES)}, not {self.outcome!r}.")


@dataclass
class Risk:
    start: float  # the starting bankroll, PHP
    max_drawdown: float  # 0.25
    max_streak: int  # 5
    bankroll: float = field(init=False)
    peak: float = field(init=False)
    biggest_drop: float = 0.0  # the largest fall from a high point, PHP
    streak: int = 0  # lost single picks in a row, now
    longest_streak: int = 0
    stopped: bool = False  # stop 1 fired: all picks paused until I restart them
    review_needed: bool = False  # stop 2 fired: picks paused until my self-review
    events: list[str] = field(default_factory=list)  # when each stop fired, in plain words

    def __post_init__(self) -> None:
        self.bankroll = float(self.start)
        self.peak = float(self.start)

    @classmethod
    def from_settings(cls, settings: Any) -> Risk:
        stops = settings.money.stops
        return cls(float(settings.bankroll.starting_php), float(stops.max_drawdown), int(stops.max_losing_streak))

    @property
    def stop_level(self) -> float:
        """The bankroll at which stop 1 fires: 75% of the start."""
        return self.start * (1 - self.max_drawdown)

    @property
    def drop_from_start(self) -> float:
        """How far below the start the bankroll is, as a share: 0.25 means 25% below."""
        return (self.start - self.bankroll) / self.start

    @property
    def paused(self) -> str | None:
        """Why picks are paused, in plain words, or None when they aren't."""
        if self.stopped:
            return (f"the bankroll fell {self.max_drawdown:.0%} below its start (to {self.bankroll:,.0f} PHP); picks "
                    "stay paused until you restart them")
        if self.review_needed:
            return f"{self.max_streak} losses in a row; picks are paused until you finish the self-review"
        return None

    def settle(self, bet: Settled) -> None:
        self.bankroll += bet.profit
        self.peak = max(self.peak, self.bankroll)
        self.biggest_drop = max(self.biggest_drop, self.peak - self.bankroll)
        if bet.kind == "single":
            if bet.outcome == "loss":
                self.streak += 1
                self.longest_streak = max(self.longest_streak, self.streak)
                if self.streak >= self.max_streak and not self.review_needed:
                    self.review_needed = True
                    self.events.append(f"{bet.us_date}: {self.streak} losses in a row, picks paused for a "
                                       "self-review")
            elif bet.outcome == "win":
                self.streak = 0
        if not self.stopped and self.bankroll <= self.stop_level + TOLERANCE:
            self.stopped = True
            self.events.append(f"{bet.us_date}: the bankroll fell to {self.bankroll:,.0f} PHP, "
                               f"{self.drop_from_start:.1%} below its start; all picks paused")

    def settle_all(self, bets: Iterable[Settled]) -> None:
        """Settle bets in the order their games started (then by game ID), as the losing streak needs."""
        for bet in sorted(bets, key=lambda b: (b.us_date, b.first_pitch is None, b.first_pitch or datetime.min,
                                               b.game_id, b.kind)):
            self.settle(bet)

    def finish_review(self) -> None:
        """The self-review is done: picks may start again, and the streak starts again at 0."""
        self.review_needed = False
        self.streak = 0

    def restart(self) -> None:
        """I restarted picks after stop 1 (the backtest never does)."""
        self.stopped = False
