"""Shadow leans: the sides the model likes more than the market does, kept to test the model, never sent.

For every game and market, the side where the model's chance (the model's own, not the blend's)
is at least 1 point above the market's no-vig chance at 3 PM is a lean. In a two-sided market
only one side can be that far ahead, so there is at most one lean a game and market.

Its CLV (closing line value) says whether the market later moved toward the model:

    lean CLV = the side's closing no-vig chance - its 3 PM no-vig chance
    example:   the model likes the Yankees at 56%, the market says 52% at 3 PM and 54% at the close:
               a lean with CLV +2 points

Go-live bar (a) asks for the leans' average CLV, with its 95% range, above zero. The daily job
(Phase 6) logs leans in live.db; backtests keep theirs in memory.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import Engine, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from src.betting.edge import TOLERANCE, Offer
from src.db import ShadowLean


@dataclass(frozen=True)
class Lean:
    game_id: str
    us_date: date
    market: str
    side: str
    model_chance: float  # the model's chance for this side
    market_3pm: float  # the market's no-vig chance for this side at 3 PM
    market_close: float | None = None  # the same at the close, once known

    @property
    def gap(self) -> float:
        return self.model_chance - self.market_3pm

    @property
    def clv(self) -> float | None:
        return None if self.market_close is None else self.market_close - self.market_3pm


def find_leans(offers: Iterable[Offer], min_gap: float) -> list[Lean]:
    """At most one lean a game and market: the side whose model chance beats the market's by min_gap or more."""
    best: dict[tuple[str, str], Lean] = {}
    for o in offers:
        if o.model_chance - o.market_chance < min_gap - TOLERANCE:
            continue
        lean = Lean(o.game_id, o.us_date, o.market, o.side, o.model_chance, o.market_chance, o.close_chance)
        key = (o.game_id, o.market)
        if key not in best or lean.gap > best[key].gap:
            best[key] = lean
    return sorted(best.values(), key=lambda lean: (lean.us_date, lean.game_id, lean.market))


def log_leans(engine: Engine, leans: Sequence[Lean], model_version: str, made_at: datetime) -> int:
    """Save the day's leans in live.db; a lean already saved for its game and market stays as it was."""
    if not leans:
        return 0
    rows = [{"game_id": x.game_id, "us_date": x.us_date, "market": x.market, "side": x.side,
             "model_version": model_version, "model_chance": x.model_chance, "market_3pm": x.market_3pm,
             "market_close": None, "clv": None, "made_at": made_at, "closed_at": None} for x in leans]
    with Session(engine) as session, session.begin():
        result = session.execute(insert(ShadowLean).values(rows).on_conflict_do_nothing())
    return max(result.rowcount or 0, 0)


def close_leans(engine: Engine, market: str, home_close: Mapping[str, float], closed_at: datetime) -> int:
    """Add the closing no-vig chance and the CLV to saved leans that don't have them yet.

    home_close holds the home team's (or the over's) closing no-vig chance by game; the other
    side's is 1 minus it.
    """
    count = 0
    with Session(engine) as session, session.begin():
        open_leans = session.scalars(select(ShadowLean).where(ShadowLean.market == market,
                                                              ShadowLean.market_close.is_(None)))
        for row in open_leans:
            if row.game_id not in home_close:
                continue
            close = home_close[row.game_id] if row.side in ("home", "over") else 1 - home_close[row.game_id]
            row.market_close = close
            row.clv = close - row.market_3pm
            row.closed_at = closed_at
            count += 1
    return count


def saved_leans(engine: Engine, first: date, last: date) -> list[Lean]:
    """The leans saved for US dates first to last, with their closes where known."""
    with Session(engine) as session:
        rows = session.scalars(select(ShadowLean).where(ShadowLean.us_date >= first, ShadowLean.us_date <= last)
                               .order_by(ShadowLean.us_date, ShadowLean.game_id, ShadowLean.market))
        return [Lean(r.game_id, r.us_date, r.market, r.side, r.model_chance, r.market_3pm, r.market_close)
                for r in rows]
