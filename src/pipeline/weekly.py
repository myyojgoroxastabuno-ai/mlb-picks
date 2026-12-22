"""The weekly summary (Phase 7): one Telegram message each Monday, for the US dates Monday to Sunday.

    python manage.py weekly                    show the last full week's summary
    python manage.py weekly --date 2025-07-13  the week holding that past US date, from data/replay.db

The results job sends it on Mondays: its 2 PM run grades Sunday's games, which ends the week.
Everything comes from live.db (or replay.db), worked out again each time:

- strong picks: won, lost, profit, ROI with its likely range, and CLV with its likely range;
- shadow leans' CLV with its likely range (go-live bar 4a), price checks' CLV and the parlays;
- the same games bet flat at the same prices (the 3 PM reference made 3% worse): every home
  team and every favorite, so a good or bad week can be compared with doing the obvious;
- the best and worst CLV of the week's picks, what I placed and skipped, and how many of my
  book's prices are logged toward the 100 the gate needs (bar 4b).

"Likely between" is the 95% range from resampling (src/model/metrics.py bootstrap_mean), the
same luck check as the backtest. One week proves little, and the message says so.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.betting.stakes import single_stake
from src.db import ShadowLean
from src.model.metrics import Range, bootstrap_mean
from src.pipeline.ledger import ledger_now
from src.pipeline.results import LOSS, VOID, WIN, profit_for, side_outcome
from src.pipeline.tables import (
    DROPPED,
    PICK,
    PLACED,
    PRICE_CHECK,
    SKIPPED,
    Bet,
    BookPrice,
    DayRun,
    LiveGame,
    OddsCall,
    OddsQuote,
    Parlay,
    Pick,
)

MONEYLINE = "moneyline"


def week_of(day: date) -> date:
    """The Monday of the week (Monday to Sunday) that holds a US date."""
    return day - timedelta(days=day.weekday())


def last_full_week(today: date) -> date:
    """The Monday of the last week that has ended before `today` (a US date)."""
    return week_of(today) - timedelta(days=7)


@dataclass
class Extreme:
    """The pick with the best or worst CLV of the week."""

    title: str
    day: date
    clv: float
    outcome: str | None


@dataclass
class Week:
    first: date  # a Monday
    test_week: int | None  # the paper test's week number, if the week is inside it
    test_weeks: int
    games: int = 0  # games played that week
    strong: int = 0  # strong picks made (not dropped by my book's price), graded or not
    won: int = 0
    lost: int = 0
    pushed: int = 0
    void: int = 0
    staked: float = 0.0
    profit: float = 0.0
    roi: Range | None = None  # profit per peso staked
    pick_clv: Range | None = None
    leans: Range | None = None  # CLV in chance (close minus 3 PM no-vig chance)
    checks: int = 0
    checks_clv: float | None = None
    parlays: int = 0
    parlays_won: int = 0
    parlay_profit: float = 0.0
    baselines: dict[str, float] = field(default_factory=dict)  # every home team / every favorite: ROI
    best: Extreme | None = None
    worst: Extreme | None = None
    placed: int = 0
    skipped: int = 0
    skipped_low: int = 0  # skipped because my book's price was below the lowest odds worth taking
    book_prices: int = 0  # all my book's prices logged so far
    book_prices_needed: int = 100
    stake: int = 100  # the fixed stake, for the flat baselines' wording
    bankroll: float = 0.0
    start: float = 0.0
    streak: int = 0

    @property
    def last(self) -> date:
        return self.first + timedelta(days=6)

    @property
    def picks(self) -> int:
        return self.won + self.lost + self.pushed + self.void


def _baselines(session: Session, first: date, last: date, worse_by: float) -> tuple[dict[str, float], int]:
    """Every home team and every favorite, 1 unit each at the 3 PM price made worse, on the week's final games."""
    calls = {}
    for call in session.scalars(select(OddsCall).where(OddsCall.us_date.between(first, last), OddsCall.kind == "3pm")
                                .order_by(OddsCall.taken_at)):
        calls[call.us_date] = call.id  # the day's last 3 PM call
    games = {g.game_id: g for g in session.scalars(select(LiveGame).where(LiveGame.us_date.between(first, last)))}
    units: dict[str, list[float]] = {"home": [], "favorite": []}
    played = 0
    for quote in session.scalars(select(OddsQuote).where(OddsQuote.call_id.in_(calls.values()),
                                                          OddsQuote.market == MONEYLINE)):
        game = games.get(quote.game_id)
        if game is None or quote.home_price is None or quote.away_price is None:
            continue
        home = side_outcome(MONEYLINE, "home", None, game)  # type: ignore[arg-type]
        if home is None or home == VOID:
            continue
        played += 1
        away = LOSS if home == WIN else WIN
        units["home"].append(profit_for(home, 1.0, quote.home_price * (1 - worse_by)))
        if quote.home_price != quote.away_price:
            fav_home = quote.home_price < quote.away_price
            price = (quote.home_price if fav_home else quote.away_price) * (1 - worse_by)
            units["favorite"].append(profit_for(home if fav_home else away, 1.0, price))
    return {name: sum(v) / len(v) for name, v in units.items() if v}, played


PickNamer = Callable[[Pick, LiveGame | None], str]


def weekly_summary(session: Session, settings: Any, first: date, name: PickNamer,
                   at: datetime | None = None) -> Week | None:
    """The week from Monday `first` to Sunday, or None if it had no games the daily job looked at.

    `name` gives a pick's title for the best and worst CLV (the messages' short team names).
    """
    last = first + timedelta(days=6)
    runs = list(session.scalars(select(DayRun).where(DayRun.us_date.between(first, last),
                                                     DayRun.status != "no_games")))
    if not runs:
        return None
    level = float(settings.success.confidence_level)
    start = settings.paper_test.start_date
    test_week = None
    if start:  # the paper test's week that holds the Sunday, counted from its first day like the 3 PM message
        week = (last - date.fromisoformat(start)).days // 7 + 1
        test_week = week if 1 <= week <= int(settings.paper_test.weeks) else None
    out = Week(first, test_week, int(settings.paper_test.weeks),
               book_prices_needed=int(settings.success.min_logged_prices), stake=single_stake(settings))

    picks = list(session.scalars(select(Pick).where(Pick.us_date.between(first, last)).order_by(Pick.us_date,
                                                                                                  Pick.number)))
    strong = [p for p in picks if p.kind == PICK and p.state != DROPPED]
    graded = [p for p in strong if p.outcome is not None]
    out.strong = len(strong)
    for count, outcome in (("won", "win"), ("lost", "loss"), ("pushed", "push"), ("void", "void")):
        setattr(out, count, sum(p.outcome == outcome for p in graded))
    counted = [p for p in graded if p.outcome != VOID and p.stake]
    out.staked = float(sum(p.stake for p in counted))
    out.profit = float(sum(p.profit or 0 for p in graded))
    if counted:
        out.roi = bootstrap_mean([float(p.profit or 0) / p.stake for p in counted], level)
    clvs = [p for p in strong if p.clv is not None]
    if clvs:
        out.pick_clv = bootstrap_mean([float(p.clv) for p in clvs], level)
        games = {g.game_id: g for g in session.scalars(select(LiveGame).where(
            LiveGame.game_id.in_({p.game_id for p in clvs})))}

        def extreme(pick: Pick) -> Extreme:
            return Extreme(name(pick, games.get(pick.game_id)), pick.us_date, float(pick.clv or 0), pick.outcome)

        out.best = extreme(max(clvs, key=lambda p: p.clv or 0))
        out.worst = extreme(min(clvs, key=lambda p: p.clv or 0)) if len(clvs) > 1 else None

    leans = [float(x.clv) for x in session.scalars(select(ShadowLean).where(ShadowLean.us_date.between(first, last)))
             if x.clv is not None]
    if leans:
        out.leans = bootstrap_mean(leans, level)
    checks = [p for p in picks if p.kind == PRICE_CHECK]
    out.checks = len(checks)
    check_clvs = [float(p.clv) for p in checks if p.clv is not None]
    out.checks_clv = sum(check_clvs) / len(check_clvs) if check_clvs else None

    for parlay in session.scalars(select(Parlay).where(Parlay.us_date.between(first, last),
                                                       Parlay.outcome.is_not(None))):
        out.parlays += 1
        out.parlays_won += parlay.outcome == WIN
        out.parlay_profit += float(parlay.profit or 0)

    out.baselines, out.games = _baselines(session, first, last, float(settings.money.reference_odds_worse_by))

    bets = list(session.scalars(select(Bet).where(Bet.us_date.between(first, last))))
    out.placed = sum(b.action == PLACED for b in bets)
    skipped = {b.pick_id for b in bets if b.action == SKIPPED}
    out.skipped = len(skipped)
    by_id = {p.id: p for p in picks}
    low = set()
    for price in session.scalars(select(BookPrice).where(BookPrice.pick_id.in_(skipped))):
        pick = by_id.get(price.pick_id)
        if pick is not None and price.price < pick.min_odds - 1e-9:
            low.add(price.pick_id)
    low |= {i for i in skipped if i in by_id and by_id[i].state == DROPPED}
    out.skipped_low = len(low)
    out.book_prices = int(session.scalar(select(func.count()).select_from(BookPrice)) or 0)

    ledger = ledger_now(session, settings, until=at)
    out.bankroll, out.start, out.streak = ledger.bankroll, float(ledger.risk.start), int(ledger.risk.streak)
    return out
