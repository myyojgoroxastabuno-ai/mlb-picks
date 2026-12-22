"""The paper test's own numbers, from live.db: how far along it is, the record so far, and the go-live
gate's four bars measured on its data (the Brief's success criterion 4).

- The span: paper_test.weeks weeks from paper_test.start_date, a US date (its 3 PM run is at 3 PM
  Manila on that same date). Day 1 is the start date.
- Bar (a): the CLV of every shadow lean saved in the span (its closing no-vig chance minus its 3 PM one).
- Bar (b): the CLV at my book's logged prices (the price x the closing no-vig chance - 1).
- Bar (c): over every finished game with a logged 3 PM prediction, the model's average chance for the
  side it favored, against how often that side won: the same measure as the backtest's.
- Bar (d): the game days whose 3 PM run (picks or "no picks") was saved by 3:30 PM, the finished games
  with a closing price, and the data incidents (a source that broke) in the last 14 days.

python manage.py gate judges these once the paper test has started, and /stats shows them so far.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from src.betting.backtest import Calibration
from src.betting.gate import GateData
from src.db import Incident, ModelPrediction, ShadowLean
from src.model.metrics import Range, bootstrap_mean
from src.pipeline.alerts import deadline
from src.pipeline.ledger import ledger_now
from src.pipeline.tables import (
    DROPPED,
    PICK,
    BookPrice,
    DayRun,
    LiveGame,
    Message,
    OddsCall,
    OddsQuote,
    Parlay,
    Pick,
)

FAIL = "fail"  # an incident that turned picks off; a warning (like low odds credits) isn't a data incident
CALLED_OFF = ("postponed", "cancelled")


@dataclass(frozen=True)
class Span:
    """The paper test's days: from its first US date, `weeks` weeks long, counted up to `upto`."""

    first: date
    weeks: int
    upto: date  # the last US date counted so far: the current slate, or the test's last day once it's over
    over: bool  # the test's last day has passed

    @property
    def days(self) -> int:
        return 7 * self.weeks

    @property
    def last(self) -> date:
        return self.first + timedelta(days=self.days - 1)

    @property
    def day(self) -> int:
        """Today's day of the test: 1 on the first day."""
        return (self.upto - self.first).days + 1


def paper_span(settings: Any, today: date) -> Span | None:
    """The paper test as of US date `today`, or None before it starts (or with no start date set)."""
    start = settings.paper_test.start_date
    if not start:
        return None
    first, weeks = date.fromisoformat(start), int(settings.paper_test.weeks)
    if today < first:
        return None
    last = first + timedelta(days=7 * weeks - 1)
    return Span(first, weeks, min(today, last), today > last)


def first_sent(session: Session, first: date, last: date) -> dict[date, datetime]:
    """When each US date's 3 PM message (its picks, or "no picks") first reached Telegram."""
    reached: dict[date, datetime] = {}
    for day, sent in session.execute(select(Message.us_date, Message.sent_at).where(
            Message.kind == "daily", Message.us_date.between(first, last), Message.sent_at.is_not(None))):
        if day not in reached or sent < reached[day]:
            reached[day] = sent
    return reached


def calibration(session: Session, finished: list[LiveGame], kinds: tuple[str, ...]) -> Calibration:
    """The model's favored side over finished games with a logged 3 PM prediction (as in backtest.py)."""
    games = {g.game_id: g for g in finished if g.home_score != g.away_score}
    chances: dict[str, float] = {}
    rows = session.scalars(select(ModelPrediction).where(
        ModelPrediction.game_id.in_(games), ModelPrediction.market == "moneyline",
        ModelPrediction.kind.in_(kinds)).order_by(ModelPrediction.made_at, ModelPrediction.id))
    for row in rows:
        chances[row.game_id] = float(row.home_chance)  # the latest one counts
    predicted, actual = [], []
    for game_id, home in chances.items():
        game = games[game_id]
        home_won = (game.home_score or 0) > (game.away_score or 0)
        favored_home = home >= 0.5
        predicted.append(home if favored_home else 1 - home)
        actual.append(1.0 if home_won == favored_home else 0.0)
    n = len(predicted)
    return Calibration(n, sum(predicted) / n if n else math.nan, sum(actual) / n if n else math.nan)


def gate_data(session: Session, settings: Any, span: Span, now: datetime, replay: bool = False) -> GateData:
    """The gate's inputs from the paper test's days so far."""
    first, upto = span.first, span.upto
    leans = [float(x) for x in session.scalars(select(ShadowLean.clv).where(
        ShadowLean.us_date.between(first, upto), ShadowLean.clv.is_not(None)))]
    books = [float(x) for x in session.scalars(select(BookPrice.clv).where(
        BookPrice.us_date.between(first, upto), BookPrice.clv.is_not(None)))]
    games = list(session.scalars(select(LiveGame).where(LiveGame.us_date.between(first, upto))))
    finished = [g for g in games if g.state == "final" and g.home_score is not None and g.away_score is not None]
    kinds = ("3pm", "replay") if replay else ("3pm",)

    game_days = sorted({g.us_date for g in games if g.state not in CALLED_OFF})
    due = [d for d in game_days if deadline(d, settings) <= now]  # a day counts once its 3:30 PM has passed
    runs = {r.us_date: r for r in session.scalars(select(DayRun).where(DayRun.us_date.between(first, upto)))}
    reached = first_sent(session, first, upto)
    # on time: the day's run was saved by 3:30 PM and (live) its 3 PM message reached Telegram by then too;
    # a replay sends nothing unless asked, so there the saved run alone counts
    on_time = sum(1 for d in due if d in runs and runs[d].on_time
                  and (replay or (d in reached and reached[d] <= deadline(d, settings))))

    closed = set(session.scalars(select(OddsQuote.game_id).join(OddsCall, OddsQuote.call_id == OddsCall.id).where(
        OddsCall.kind == "closing", OddsQuote.game_id.in_([g.game_id for g in finished]))))
    since = now - timedelta(days=int(settings.success.incident_free_days))
    incidents = len(session.scalars(select(Incident.id).where(
        Incident.severity == FAIL, Incident.opened_at <= now,
        or_(Incident.closed_at.is_(None), Incident.closed_at >= since))).all())

    graded = session.scalars(select(Pick).where(Pick.us_date.between(first, upto), Pick.kind == PICK,
                                                Pick.state != DROPPED, Pick.outcome.is_not(None)))
    units = [float(p.profit or 0) / p.stake for p in graded if p.outcome != "void" and p.stake]
    if span.over:
        source = f"the paper test, {first:%a %d %b %Y} to {span.last:%a %d %b %Y}"
    else:
        source = f"the paper test so far (day {span.day} of {span.days}; only its end can pass the gate)"
    return GateData(source=source, lean_clvs=leans, book_clvs=books, calibration=calibration(session, finished, kinds),
                    game_days=len(due), on_time_days=on_time, games=len(finished), games_with_close=len(closed),
                    incidents=incidents, units=units)


@dataclass
class Stats:
    """What /stats shows: the bankroll, the record and the gate so far."""

    span: Span | None
    bankroll: float
    start: float
    streak: int
    paused: str | None  # why picks are paused, or None
    graded: int = 0
    won: int = 0
    lost: int = 0
    pushed: int = 0
    void: int = 0
    profit: float = 0.0
    roi: Range | None = None
    parlays: int = 0
    parlays_won: int = 0
    parlay_profit: float = 0.0
    pick_clv: float | None = None
    gate: GateData | None = None
    leans: Range | None = None
    books: Range | None = None
    book_prices: int = 0  # my book's prices logged (with or without a closing price yet)


def paper_stats(session: Session, settings: Any, today: date, now: datetime, replay: bool = False) -> Stats:
    """The numbers for /stats: over the paper test so far, or over everything logged before it starts."""
    ledger = ledger_now(session, settings, until=now)
    span = paper_span(settings, today)
    out = Stats(span, ledger.bankroll, float(ledger.risk.start), int(ledger.risk.streak), ledger.paused)
    level = float(settings.success.confidence_level)
    first, upto = (span.first, span.upto) if span is not None else (date.min, today)

    strong = list(session.scalars(select(Pick).where(Pick.us_date.between(first, upto), Pick.kind == PICK,
                                                     Pick.state != DROPPED)))
    graded = [p for p in strong if p.outcome is not None]
    out.graded = len(graded)
    for name, outcome in (("won", "win"), ("lost", "loss"), ("pushed", "push"), ("void", "void")):
        setattr(out, name, sum(p.outcome == outcome for p in graded))
    out.profit = float(sum(p.profit or 0 for p in graded))
    counted = [p for p in graded if p.outcome != "void" and p.stake]
    if counted:
        out.roi = bootstrap_mean([float(p.profit or 0) / p.stake for p in counted], level)
    clvs = [float(p.clv) for p in strong if p.clv is not None]
    out.pick_clv = sum(clvs) / len(clvs) if clvs else None
    for parlay in session.scalars(select(Parlay).where(Parlay.us_date.between(first, upto),
                                                       Parlay.outcome.is_not(None))):
        out.parlays += 1
        out.parlays_won += parlay.outcome == "win"
        out.parlay_profit += float(parlay.profit or 0)
    out.book_prices = len(session.scalars(select(BookPrice.id).where(BookPrice.us_date.between(first, upto))).all())
    if span is not None:
        out.gate = gate_data(session, settings, span, now, replay)
        if out.gate.lean_clvs:
            out.leans = bootstrap_mean(out.gate.lean_clvs, level)
        if out.gate.book_clvs:
            out.books = bootstrap_mean(out.gate.book_clvs, level)
    return out
