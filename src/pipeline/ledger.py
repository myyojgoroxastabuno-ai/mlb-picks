"""The paper test's bankroll and stop rules, worked out again from every settled bet each time.

The bankroll is the start plus every settled single and parlay (src/betting/risk.py has the
rules). Nothing is stored as a running total, so a regraded bet or a replayed day can never
leave the bankroll out of step: each job reads the settled bets from live.db (or replay.db)
and replays them in the order the games started, with what I did in between:

- restart: I restarted picks after stop 1 (the bankroll fell 25% below its start);
- review_done: I finished the self-review after stop 2 (5 losses in a row);
- pause and resume: I paused or resumed picks myself (Phase 7's /pause and /resume).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.betting.risk import Risk, Settled
from src.betting.rules import DayState
from src.pipeline.tables import PICK, Parlay, Pick, RiskEvent
from src.timeutil import prediction_moment

EVENT_KINDS = ("restart", "review_done", "pause", "resume")


def settled_bets(session: Session) -> list[Settled]:
    """Every graded paper bet: strong picks (not a price check, not one my book's price dropped) and parlays."""
    bets = []
    for pick in session.scalars(select(Pick).where(Pick.kind == PICK, Pick.outcome.is_not(None))):
        bets.append(Settled(pick.us_date, pick.first_pitch_utc, pick.game_id, "single", pick.outcome,
                            float(pick.profit or 0.0)))
    for parlay in session.scalars(select(Parlay).where(Parlay.outcome.is_not(None))):
        bets.append(Settled(parlay.us_date, None, f"parlay {parlay.us_date}", "parlay", parlay.outcome,
                            float(parlay.profit or 0.0)))
    return bets


@dataclass
class Ledger:
    """The bankroll and stop rules now, plus a pause I set myself."""

    risk: Risk
    manual_pause: str | None = None  # why I paused picks myself, or None

    @property
    def bankroll(self) -> float:
        return self.risk.bankroll

    @property
    def paused(self) -> str | None:
        return self.risk.paused or self.manual_pause

    def state(self, blocked: Mapping[str, str] | None = None) -> DayState:
        return DayState(self.risk.bankroll, self.paused, dict(blocked or {}))


def _bet_time(bet: Settled) -> datetime:
    return bet.first_pitch or prediction_moment(bet.us_date)


def ledger_now(session: Session, settings: object, until: datetime | None = None) -> Ledger:
    """The bankroll and stop rules from every settled bet and what I did in between (up to `until`, if given)."""
    risk = Risk.from_settings(settings)
    events = list(session.scalars(select(RiskEvent).order_by(RiskEvent.at, RiskEvent.id)))
    if until is not None:
        events = [e for e in events if e.at <= until]
    bets = sorted(settled_bets(session), key=lambda b: (b.us_date, b.first_pitch is None,
                                                        b.first_pitch or datetime.min, b.game_id, b.kind))
    manual: str | None = None
    timeline: list[tuple[datetime, int, object]] = [(_bet_time(b), 0, b) for b in bets]
    timeline += [(e.at, 1, e) for e in events]
    for _, _, item in sorted(timeline, key=lambda t: (t[0], t[1])):
        if isinstance(item, Settled):
            risk.settle(item)
        elif item.kind == "restart":  # type: ignore[attr-defined]
            risk.restart()
        elif item.kind == "review_done":  # type: ignore[attr-defined]
            risk.finish_review()
        elif item.kind == "pause":  # type: ignore[attr-defined]
            manual = "you paused picks" + (f" ({item.note})" if item.note else "")  # type: ignore[attr-defined]
        elif item.kind == "resume":  # type: ignore[attr-defined]
            manual = None
    return Ledger(risk, manual)


def add_event(session: Session, kind: str, at: datetime, note: str | None = None) -> RiskEvent:
    """Record something I did to the stop rules: restart, review_done, pause or resume."""
    if kind not in EVENT_KINDS:
        raise ValueError(f"A risk event is one of {', '.join(EVENT_KINDS)}, not {kind!r}.")
    event = RiskEvent(at=at, kind=kind, note=note)
    session.add(event)
    return event
