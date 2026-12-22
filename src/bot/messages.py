"""Every Telegram message in one place (Phase 7), as Myyo approved them in the mock-ups on Dec 22.

Plain text in English, with decimal odds, stakes in PHP and times in Manila. Emoji only on alerts
(a warning sign) and stop rules (a no-entry sign), so they stand out. Blocks are separated by blank
lines, and src/bot/send.py splits a long message between blocks, so a pick is never cut in two.

Each message comes in two parts: a "view" that reads what the jobs saved (src/pipeline/tables.py)
into plain values, and a function that turns the view into text. Tests build views by hand.

The 3 PM message: strong picks first (game and first pitch, bet type and side, reference odds and
books, the lowest odds worth taking, the model's, market's and blended chances, the edge,
confidence, stake and 2 or 3 reasons), then price checks with the /odds reply to send, then the
parlay. On a day with neither: "No strong picks today. Skipping is part of the plan." On a day
without games nothing is sent.

Confidence: Low for an edge under messages.medium_edge (5%) or any data gap, Medium from 5% with
full data, High from messages.high_edge (8%) with full data. A data gap is a starter with little
data (under 150 batters faced this season and last), an opener, a neutral-site game, the season's
first messages.early_season_days days, or, for totals, no weather forecast.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.betting.behaviour import day_label
from src.data.teams import TeamCodes
from src.pipeline.ledger import ledger_now
from src.pipeline.tables import PICK, PRICE_CHECK, DayRun, LiveGame, Parlay, Pick, Snapshot
from src.timeutil import format_manila

MONEYLINE = "moneyline"


# ---------------------------------------------------------------- views: what the messages need, as plain values


@dataclass
class PickView:
    """One strong pick or price check, ready to show."""

    number: int
    kind: str  # pick or price_check
    market: str
    title: str  # like "Rockies to win vs Astros" or "Nationals to win vs Tigers, game 2"
    short: str  # like "Rockies" or "Nationals game 2", for the parlay and results
    first_pitch: datetime | None
    reference_price: float
    books: int | None  # how many books the reference is the middle price of (None: unknown)
    min_odds: float
    model_chance: float
    market_chance: float
    chance: float  # blended
    edge: float
    price: float  # the price the edge is worked out at
    book_price: float | None  # my book's price, once typed in
    stake: int
    confidence: str = "Low"
    gap: str | None = None  # the data gap that made confidence Low, in a few words
    reasons: list[str] = field(default_factory=list)


@dataclass
class DayView:
    """A US date's 3 PM run, as saved."""

    day: date
    status: str  # picks, no_picks, no_games, paused or blocked
    games: int
    on_time: bool
    bankroll: float
    test_line: str  # like "Paper test, week 4 of 8."
    min_edge: float
    picks: list[PickView] = field(default_factory=list)
    checks: list[PickView] = field(default_factory=list)
    parlay: tuple[list[str], float, int] | None = None  # leg names, price, stake
    why_not: str | None = None  # why there are no picks (paused or blocked), in plain words


def paper_test_line(settings: Any, day: date) -> str:
    """Where the paper test is on a US date, like "Paper test, week 4 of 8."."""
    if settings.project.mode == "live":
        return "Live betting (the go-live gate passed)."
    start = settings.paper_test.start_date
    if not start:
        return "Paper test not started yet."
    first, weeks = date.fromisoformat(start), int(settings.paper_test.weeks)
    if day < first:
        return f"Paper test starts {day_label(first)}."
    week = (day - first).days // 7 + 1
    if week > weeks:
        return f"The {weeks}-week paper test is over: time for python manage.py gate."
    return f"Paper test, week {week} of {weeks}."


def confidence(edge: float, features: dict[str, Any] | None, market: str, has_weather: bool,
               settings: Any) -> tuple[str, str | None]:
    """Low, Medium or High, and the data gap behind a Low (None when the edge alone decided)."""
    gap = data_gap(features, market, has_weather, settings)
    if gap is not None:
        return "Low", gap
    m = settings.messages
    if edge >= m.high_edge - 1e-9:
        return "High", None
    if edge >= m.medium_edge - 1e-9:
        return "Medium", None
    return "Low", None


def data_gap(features: dict[str, Any] | None, market: str, has_weather: bool, settings: Any) -> str | None:
    """The first data gap in a game's features, in a few words, or None with full data."""
    if not features:
        return "its inputs weren't saved"
    if any(features.get(f"{side}_sp_little_data") == 1 for side in ("away", "home")):
        return "little data on a starter"
    if any(features.get(f"{side}_sp_opener") == 1 for side in ("away", "home")):
        return "an opener starts"
    if features.get("neutral_site") == 1:
        return "a neutral-site game"
    early = int(settings.messages.early_season_days)
    season_day = features.get("season_day")
    if early and season_day is not None and season_day < early:
        return "early in the season"
    if market != MONEYLINE and not has_weather and not features.get("park_dome"):
        return "no weather forecast"
    return None


def _titles(pick: Pick, game: LiveGame | None, teams: TeamCodes) -> tuple[str, str]:
    """A pick's title and short name, with short team names (the saved label if its game is missing)."""
    if game is None:
        return pick.label, pick.label
    home = teams.short_name(game.home_team_id, game.season)
    away = teams.short_name(game.away_team_id, game.season)
    number = f", game {game.game_number}" if game.game_number else ""
    if pick.market == MONEYLINE:
        us, them = (home, away) if pick.side == "home" else (away, home)
        title = f"{us} to win {'vs' if pick.side == 'home' else 'at'} {them}{number}"
        short = us + (f" game {game.game_number}" if game.game_number else "")
        return title, short
    line = f"{pick.line:g} " if pick.line is not None else ""
    side = pick.side.capitalize()
    return f"{side} {line}runs, {away} at {home}{number}", f"{side} {line}{away}-{home}".strip()


def _books(odds_json: str | None, market: str) -> int | None:
    try:
        quotes = json.loads(odds_json or "{}").get("quotes", [])
    except (ValueError, AttributeError):
        return None
    return next((int(q["books"]) for q in quotes if q.get("market") == market and q.get("books")), None)


def pick_view(pick: Pick, game: LiveGame | None, snapshot: Snapshot | None, teams: TeamCodes,
              settings: Any) -> PickView:
    features = json.loads(snapshot.features) if snapshot is not None else None
    detail = json.loads(snapshot.detail) if snapshot is not None else {}
    title, short = _titles(pick, game, teams)
    level, gap = confidence(pick.edge, features, pick.market, bool(detail.get("weather")), settings)
    return PickView(pick.number, pick.kind, pick.market, title, short, pick.first_pitch_utc, pick.reference_price,
                    _books(snapshot.odds if snapshot is not None else None, pick.market), pick.min_odds,
                    pick.model_chance, pick.market_chance, pick.chance, pick.edge, pick.price, pick.book_price,
                    pick.stake, level, gap, list(json.loads(pick.reasons or "[]")))


def _why_not(run: DayRun) -> str | None:
    """Why a paused or blocked day has no picks, from the run's saved notes."""
    notes = (run.note or "").splitlines()
    if run.status == "paused":
        found = next((n.split(":", 1)[1].strip() for n in notes if n.startswith("Picks are paused:")), None)
        return f"Picks are paused: {found or 'a stop rule fired'}. Shadow leans are still logged."
    if run.status != "blocked":
        return None
    off = next((n.split("picks are off:", 1)[1].strip() for n in notes if "picks are off:" in n), None)
    if off:
        return f"A data source failed ({off}), so no picks are made from bad data. The alert says what to do."
    odds = next((n.split(":", 1)[1].strip() for n in notes if n.startswith("No odds:")), None)
    if odds:
        return f"The 3 PM odds didn't come ({odds}), so no picks are made today."
    if not run.model_version:
        return "No live model is saved, so no picks can be made. python manage.py models lists them."
    return "Something the picks need failed, so no picks are made today. The daily report in logs/ says what."


def day_view(session: Session, settings: Any, teams: TeamCodes, day: date) -> DayView | None:
    """Everything the 3 PM message needs for US date `day`, or None if the daily job hasn't run for it."""
    run = session.get(DayRun, day)
    if run is None:
        return None
    picks = list(session.scalars(select(Pick).where(Pick.us_date == day).order_by(Pick.number)))
    ids = {p.game_id for p in picks}
    games = {g.game_id: g for g in session.scalars(select(LiveGame).where(LiveGame.game_id.in_(ids)))}
    snapshots = {(s.game_id, s.market): s for s in session.scalars(select(Snapshot).where(Snapshot.us_date == day))}
    views = [pick_view(p, games.get(p.game_id), snapshots.get((p.game_id, p.market)), teams, settings)
             for p in picks]
    by_id = {p.id: v for p, v in zip(picks, views, strict=True)}
    parlay = session.scalars(select(Parlay).where(Parlay.us_date == day)).first()
    legs = None
    if parlay is not None:
        legs = ([by_id[i].short for i in json.loads(parlay.legs) if i in by_id], float(parlay.price), parlay.stake)
    ledger = ledger_now(session, settings, until=run.made_at)
    return DayView(day, run.status, run.games, run.on_time, ledger.bankroll, paper_test_line(settings, day),
                   float(settings.money.min_edge), [v for v in views if v.kind == PICK],
                   [v for v in views if v.kind == PRICE_CHECK], legs, _why_not(run))


# ---------------------------------------------------------------- the 3 PM message


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _pick_block(p: PickView) -> str:
    first = f"First pitch {format_manila(p.first_pitch)}, Manila." if p.first_pitch else "First pitch time not set."
    books = f" (middle price of {_plural(p.books, 'book')})" if p.books and p.books > 1 else (
        " (1 book)" if p.books == 1 else "")
    at = f"your book's {p.price:.2f}" if p.book_price is not None else f"{p.price:.2f}"
    level = f"{p.confidence} ({p.gap})" if p.gap else p.confidence
    kind = "moneyline" if p.market == MONEYLINE else "total runs"
    lines = [f"{p.number}) {p.title} ({kind})",
             f"   {first}",
             f"   Reference {p.reference_price:.2f}{books}.",
             f"   Bet only at {p.min_odds:.2f} or better.",
             f"   Model {p.model_chance:.0%}, market {p.market_chance:.0%}, blend {p.chance:.0%}. "
             f"Edge {p.edge:.1%} at {at}.",
             f"   Confidence: {level}. Stake {p.stake:,} PHP."]
    for i, reason in enumerate(p.reasons[:3]):
        lines.append(f"   {'Why: ' if i == 0 else '     '}{reason}")
    return "\n".join(lines)


def _check_line(p: PickView) -> str:
    return f"{p.number}) {p.title}: {p.min_odds:.2f}. Reply /odds {p.number} <your price>"


def daily_text(view: DayView) -> str | None:
    """The 3 PM message for a day, or None when there's nothing to send (no games)."""
    if view.status == "no_games":
        return None
    when = f"MLB for {day_label(view.day)} (US date)"
    late = [] if view.on_time else ["(Made after the 3:30 PM deadline.)"]
    money = f"Bankroll {view.bankroll:,.0f} PHP. {view.test_line}"
    if view.why_not is not None:  # paused, or a source failed
        return "\n".join([f"{when}: no picks today", view.why_not, money, *late])
    blocks = []
    if view.picks:
        counts = _plural(len(view.picks), "strong pick")
        if view.checks:
            counts += f", {_plural(len(view.checks), 'price check')}"
        blocks.append("\n".join([f"{when}: {counts}", money, *late]))
        blocks.append("STRONG PICKS")
        blocks += [_pick_block(p) for p in view.picks]
    else:
        head = f"{when}: no strong picks" + (f", {_plural(len(view.checks), 'price check')}" if view.checks
                                             else " today")
        lines = [head, f"Skipping is part of the plan. {money}", *late]
        looked = f"{_plural(view.games, 'game')} looked at."
        if view.checks:
            best = max(view.checks, key=lambda c: c.edge)
            looked += (f" The closest was {best.title}, edge {best.edge:.1%} (a pick needs "
                       f"{view.min_edge:.0%}).")
        blocks.append("\n".join([*lines, looked]))
    if view.checks:
        blocks.append("\n".join(["PRICE CHECKS (worth a bet only at these odds or better)",
                                 *[_check_line(c) for c in view.checks]]))
    if view.parlay is not None:
        legs, price, stake = view.parlay
        blocks.append(f"PARLAY (tracked separately)\n{' + '.join(legs)} at {price:.2f}.\nStake {stake:,} PHP.")
    if view.picks:
        first = view.picks[0]
        blocks.append(f"After you bet, reply: /placed {first.number} {first.price:.2f} {first.stake}\n"
                      f"Not betting one? /skip {first.number} <reason>")
    return "\n\n".join(blocks)


def daily_message(session: Session, settings: Any, teams: TeamCodes, day: date) -> str | None:
    """The 3 PM message for US date `day` as saved, or None (no run yet, or no games)."""
    view = day_view(session, settings, teams, day)
    return daily_text(view) if view is not None else None


def numbers(views: Sequence[PickView]) -> list[int]:
    return [v.number for v in views]
