"""The Telegram messages, as Myyo approved them in the mock-ups on Dec 22 (Phase 7).

Plain text in English, with decimal odds, stakes in PHP and times in Manila. Emoji only on
alerts and stop rules, so they stand out. Blocks are separated by blank lines, and
src/bot/send.py splits a long message between blocks, so a pick is never cut in two.

Each message comes in two parts: a "view" that reads what the jobs saved (src/pipeline/tables.py)
into plain values, and a function that turns the view into text. Tests build views by hand.

The 3 PM message lists the strong picks first (game and first pitch, bet type and side,
reference odds and how many books it's the middle of, the lowest odds worth taking, the
model's, market's and blended chances, the edge, confidence, stake and 2 or 3 reasons), then
the price checks with the /odds reply to send, then the parlay. A day without strong picks
says "Skipping is part of the plan."; a paused or blocked day says why there are no picks;
a day without games sends nothing.

Confidence on a strong pick: Low for an edge under messages.medium_edge (5%) or any data gap,
Medium from 5% with full data, High from messages.high_edge (8%) with full data. A data gap is
a starter with little data (under 150 batters faced this season and last), an opener, a
neutral-site game, the season's first messages.early_season_days days or, for totals, no
weather forecast for an open-air park.
"""

from __future__ import annotations

import json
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
REPLAY_LINE = "REPLAY of a past day, not real picks."


# ---------------------------------------------------------------- views: what a message needs, as plain values


@dataclass
class PickView:
    """One strong pick or price check, ready to show."""

    number: int
    kind: str  # pick or price_check
    market: str
    title: str  # like "Rockies to win vs Astros" or "Nationals to win vs Tigers, game 2"
    short: str  # like "Rockies" or "Nationals game 2", for the parlay and the results
    first_pitch: datetime | None
    reference_price: float
    min_odds: float
    model_chance: float
    market_chance: float
    chance: float  # the blended chance
    edge: float
    price: float  # the price the edge is worked out at
    stake: int
    books: int | None = None  # how many books the reference is the middle price of (None: unknown)
    book_price: float | None = None  # my book's price, once typed in
    time_tbd: bool = False  # a doubleheader's game 2 with no set time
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
    parlay: tuple[list[str], float, int] | None = None  # the legs' short names, the price and the stake
    why_not: str | None = None  # why a paused or blocked day has no picks, in plain words
    replay: bool = False


def paper_test_line(settings: Any, day: date, replay: bool = False) -> str:
    """Where the paper test is on a US date, like "Paper test, week 4 of 8."."""
    if replay:
        return "Replays keep their own bankroll."
    if settings.project.mode == "live":
        return "Real money: the go-live gate passed."
    start, weeks = settings.paper_test.start_date, int(settings.paper_test.weeks)
    if not start:
        return "Paper test not started yet."
    first = date.fromisoformat(start)
    if day < first:
        return f"Paper test starts {day_label(first)}."
    week = (day - first).days // 7 + 1
    if week > weeks:
        return f"The {weeks}-week paper test is over: time for python manage.py gate."
    return f"Paper test, week {week} of {weeks}."


def data_gap(features: dict[str, Any] | None, market: str, has_weather: bool, settings: Any) -> str | None:
    """The first gap in what a game's chance was worked out from, in a few words, or None with full data."""
    if not features:
        return "its inputs weren't saved"
    if any(features.get(f"{side}_sp_little_data") == 1 for side in ("away", "home")):
        return "little data on a starter"
    if any(features.get(f"{side}_sp_opener") == 1 for side in ("away", "home")):
        return "an opener starts"
    if features.get("neutral_site") == 1:
        return "a neutral-site game"
    early, season_day = int(settings.messages.early_season_days), features.get("season_day")
    if early and season_day is not None and season_day < early:
        return "early in the season"
    if market != MONEYLINE and not has_weather and features.get("park_dome") != 1:
        return "no weather forecast"
    return None


def confidence(edge: float, features: dict[str, Any] | None, market: str, has_weather: bool,
               settings: Any) -> tuple[str, str | None]:
    """Low, Medium or High, and the data gap behind a Low (None when the edge alone decided)."""
    gap = data_gap(features, market, has_weather, settings)
    if gap is not None:
        return "Low", gap
    if edge >= settings.messages.high_edge - 1e-9:
        return "High", None
    if edge >= settings.messages.medium_edge - 1e-9:
        return "Medium", None
    return "Low", None


def short_names(game: LiveGame | None, teams: TeamCodes | None) -> dict[str, str]:
    """The game's two short team names by side, like {"away": "Astros", "home": "Rockies"} (empty if unknown)."""
    if game is None or teams is None:
        return {}
    return {"away": teams.short_name(game.away_team_id, game.season),
            "home": teams.short_name(game.home_team_id, game.season)}


def titles(pick: Pick, game: LiveGame | None, short: dict[str, str]) -> tuple[str, str]:
    """A pick's title and short name, with short team names (its saved label if the game or names are missing)."""
    if game is None or not short:
        return pick.label, pick.label
    home, away = short["home"], short["away"]
    number = game.game_number
    if pick.market == MONEYLINE:
        us, them = (home, away) if pick.side == "home" else (away, home)
        title = f"{us} to win {'vs' if pick.side == 'home' else 'at'} {them}" + (f", game {number}" if number else "")
        return title, us + (f" game {number}" if number else "")
    line = f" {pick.line:g}" if pick.line is not None else ""
    side = pick.side.capitalize()  # Over or Under
    title = f"{side}{line} runs, {away} at {home}" + (f", game {number}" if number else "")
    return title, f"{side}{line} {away}-{home}" + (f" game {number}" if number else "")


def shorten(text: str, teams: TeamCodes | None) -> str:
    """Every full team name in a text swapped for its short name: "Colorado Rockies to win" -> "Rockies to win"."""
    if teams is None:
        return text
    swaps = {r.name: r.short_name or r.name.split()[-1] for r in teams.rows}
    for full in sorted(swaps, key=len, reverse=True):
        if full in text:
            text = text.replace(full, swaps[full])
    return text


def tidy_reason(reason: str, swaps: list[tuple[str, str]]) -> str:
    """A reason with short team names and a full stop: "Colorado Rockies' bullpen faced ..." -> "The Rockies' ..."."""
    text = reason.strip()
    for full, short in swaps:
        if full and short and full != short:
            text = text.replace(full, short)
    if any(short and text.startswith(f"{short}'") for _, short in swaps):
        text = f"The {text}"
    return text if not text or text[-1] in ".!?" else f"{text}."


def quote_books(odds_json: str | None, market: str) -> int | None:
    """How many books a snapshot's reference price is the middle of."""
    try:
        quotes = json.loads(odds_json or "{}").get("quotes", [])
        return next((int(q["books"]) for q in quotes if q.get("market") == market and q.get("books")), None)
    except (ValueError, TypeError, AttributeError):
        return None


def pick_view(pick: Pick, game: LiveGame | None, snapshot: Snapshot | None, teams: TeamCodes | None,
              settings: Any) -> PickView:
    features = json.loads(snapshot.features) if snapshot is not None else None
    detail = json.loads(snapshot.detail) if snapshot is not None else {}
    names = short_names(game, teams)
    title, short = titles(pick, game, names)
    full = detail.get("teams") or {}  # the full names the model's reasons were written with
    swaps = [(full.get(side, ""), names.get(side, "")) for side in ("away", "home")]
    reasons = [tidy_reason(r, swaps) for r in json.loads(pick.reasons or "[]")]
    level, gap = confidence(pick.edge, features, pick.market, bool(detail.get("weather")), settings)
    return PickView(pick.number, pick.kind, pick.market, title, short, pick.first_pitch_utc, pick.reference_price,
                    pick.min_odds, pick.model_chance, pick.market_chance, pick.chance, pick.edge, pick.price,
                    pick.stake, books=quote_books(snapshot.odds if snapshot is not None else None, pick.market),
                    book_price=pick.book_price, time_tbd=bool(game is not None and game.time_tbd),
                    confidence=level, gap=gap, reasons=reasons)


def why_no_picks(run: DayRun) -> str | None:
    """Why a paused or blocked day has no picks, from the run's saved notes."""
    notes = (run.note or "").splitlines()
    if run.status == "paused":
        reason = next((n.split(":", 1)[1].strip() for n in notes if n.startswith("Picks are paused:")), None)
        return f"Why: {reason or 'a stop rule fired'}. Shadow leans are still logged for the go-live gate."
    if run.status != "blocked":
        return None
    off = next((n.split("picks are off:", 1)[1].strip() for n in notes if "picks are off:" in n), None)
    if off:
        return f"Why: a data source needs a look ({off}). No picks are made from bad data; the alert says what to do."
    if not run.model_version:
        return "Why: there's no saved model, so there are no chances to judge the games with."
    odds = next((n.split(":", 1)[1].strip() for n in notes if n.startswith("No odds:")), None)
    if odds:
        return f"Why: no 3 PM odds ({odds}). Without the market's prices there's no edge to judge."
    return "Why: the 3 PM odds had none of today's games, so there's no edge to judge."


def day_view(session: Session, settings: Any, teams: TeamCodes | None, day: date,
             replay: bool = False) -> DayView | None:
    """Everything the 3 PM message needs for US date `day`, or None if the daily job hasn't run for it."""
    run = session.get(DayRun, day)
    if run is None:
        return None
    picks = list(session.scalars(select(Pick).where(Pick.us_date == day).order_by(Pick.number)))
    ids = {p.game_id for p in picks}
    games = {g.game_id: g for g in session.scalars(select(LiveGame).where(LiveGame.game_id.in_(ids)))}
    snapshots = {(s.game_id, s.market): s for s in session.scalars(select(Snapshot).where(Snapshot.us_date == day))}
    views = {p.id: pick_view(p, games.get(p.game_id), snapshots.get((p.game_id, p.market)), teams, settings)
             for p in picks}
    parlay = session.scalars(select(Parlay).where(Parlay.us_date == day)).first()
    legs = None
    if parlay is not None:
        legs = ([views[i].short for i in json.loads(parlay.legs) if i in views], float(parlay.price), parlay.stake)
    ledger = ledger_now(session, settings, until=run.made_at)
    return DayView(day, run.status, run.games, run.on_time, ledger.bankroll, paper_test_line(settings, day, replay),
                   float(settings.money.min_edge), [v for v in views.values() if v.kind == PICK],
                   [v for v in views.values() if v.kind == PRICE_CHECK], legs, why_no_picks(run), replay)


# ---------------------------------------------------------------- the 3 PM message


def plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _pick_block(p: PickView) -> str:
    if p.time_tbd:
        first = "First pitch after game 1 ends (no set time)."
    elif p.first_pitch is not None:
        first = f"First pitch {format_manila(p.first_pitch)}, Manila."
    else:
        first = "First pitch time not set yet."
    books = f" (middle price of {plural(p.books, 'book')})" if p.books and p.books > 1 else (
        " (1 book)" if p.books == 1 else "")
    at = f"your book's {p.price:.2f}" if p.book_price is not None else f"{p.price:.2f}"
    level = f"{p.confidence} ({p.gap})" if p.gap else p.confidence
    lines = [f"{p.number}) {p.title} ({'moneyline' if p.market == MONEYLINE else 'total'})",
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
    top = [REPLAY_LINE] if view.replay else []
    when = f"MLB for {day_label(view.day)} (US date)"
    late = [] if view.on_time else ["(Made after the 3:30 PM deadline.)"]
    money = f"Bankroll {view.bankroll:,.0f} PHP. {view.test_line}"
    if view.why_not is not None:  # paused, or a source failed
        return "\n".join([*top, f"{when}: no picks today", view.why_not, money, *late])
    checks = f"{plural(len(view.checks), 'price check')}" if view.checks else ""
    blocks = []
    if view.picks:
        head = f"{when}: {plural(len(view.picks), 'strong pick')}" + (f", {checks}" if checks else "")
        blocks += ["\n".join([*top, head, money, *late]), "STRONG PICKS"]
        blocks += [_pick_block(p) for p in view.picks]
    else:
        head = f"{when}: no strong picks" + (f", {checks}" if checks else " today")
        looked = f"{plural(view.games, 'game')} looked at"
        if view.checks:
            best = max(view.checks, key=lambda c: c.edge)
            looked += f". The closest was {best.title}, edge {best.edge:.1%} (a pick needs {view.min_edge:.0%})."
        else:
            looked += f", and none came close to the {view.min_edge:.0%} edge a pick needs."
        blocks.append("\n".join([*top, head, f"Skipping is part of the plan. {money}", *late, looked]))
    if view.checks:
        blocks.append("\n".join(["PRICE CHECKS (worth a bet only at these odds or better)",
                                 *[_check_line(c) for c in view.checks]]))
    if view.parlay is not None:
        legs, price, stake = view.parlay
        blocks.append(f"PARLAY (tracked separately)\n{' + '.join(legs)} at {price:.2f}.\nStake {stake:,} PHP.")
    if view.picks:
        first = view.picks[0]
        blocks.append(f"After you bet, reply: /placed {first.number} <your price> {first.stake}\n"
                      f"Not betting one? /skip {first.number} <reason>")
    return "\n\n".join(blocks)


def daily_message(session: Session, settings: Any, teams: TeamCodes | None, day: date,
                  replay: bool = False) -> str | None:
    """The 3 PM message for US date `day` as saved, or None (the daily job hasn't run, or there are no games)."""
    view = day_view(session, settings, teams, day, replay)
    return daily_text(view) if view is not None else None


# ---------------------------------------------------------------- updates and postponements (the update job)


@dataclass
class UpdateView:
    """One change to a pick or price check after 3 PM, ready to show."""

    number: int
    kind: str  # starter, tbd, no_model, postponed, cancelled, suspended or time
    strong: bool  # a strong pick (else a price check)
    state: str  # still_good, changed, cancelled, ...
    game_id: str
    short: str  # like "Nationals game 2"
    away: str  # the game's short team names
    home: str
    game_number: int
    us_date: date
    reason: str | None = None  # MLB's reason for a postponement or suspension, like "rain"
    starters: list[tuple[str, str, str]] = field(default_factory=list)  # (team, before, after) per new starter
    model_chance: float | None = None
    chance: float | None = None
    edge: float | None = None
    price: float | None = None
    min_odds: float | None = None
    old_min_odds: float | None = None  # the 3 PM lowest odds worth taking
    first_pitch: datetime | None = None
    in_parlay: bool = False


def mlb_reason(status: str | None) -> str | None:
    """MLB's reason in a status like "Suspended: Rain" -> "rain" (None when it gives none)."""
    if not status or ":" not in status:
        return None
    reason = status.split(":", 1)[1].strip().lower()
    return reason or None


def _item(v: UpdateView) -> str:
    return f"{'pick' if v.strong else 'price check'} {v.number}"


def _items(views: list[UpdateView]) -> str:
    """ "Pick 2", "Pick 2 and price check 5" or "Picks 1, 2 and 3"."""
    names = [_item(v) for v in views]
    if all(v.strong for v in views) and len(views) > 1:
        names = [f"picks {views[0].number}"] + [str(v.number) for v in views[1:]]
    text = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    return text[0].upper() + text[1:]


def _starter_sentence(v: UpdateView) -> str:
    parts = [f"the {team}' starter changed ({before} out, {after} in)" for team, before, after in v.starters]
    return " and ".join(parts) if parts else "a starter changed"


def _game_name(v: UpdateView) -> str:
    return f"{v.away} at {v.home}" + (f", game {v.game_number}" if v.game_number else "")


def _change_block(v: UpdateView, min_edge: float) -> str:
    who = _item(v)[0].upper() + _item(v)[1:]
    if v.kind == "time":
        when = format_manila(v.first_pitch) if v.first_pitch else "a time not set yet"
        return f"{who}: first pitch moved to {when}, Manila. Nothing else changed."
    if v.kind == "tbd":
        team = next((t for t, _, after in v.starters if after in (None, "", "TBD")), "a team")
        game = f" for game {v.game_number}" if v.game_number else ""
        return (f"{who} changed: the {team}' starter{game} is now \"to be decided\", and the model can't judge the "
                "game without one. If you haven't bet, skip it.")
    if v.kind == "no_model":
        return (f"{who} changed: {_starter_sentence(v)}, and the model couldn't judge the game again. If you "
                "haven't bet, skip it.")
    numbers = f"{v.short} now: model {v.model_chance:.0%}, blend {v.chance:.0%}."
    good = v.edge is not None and v.edge >= min_edge - 1e-9
    if not v.strong:
        was = f" (it was {v.old_min_odds:.2f})" if v.old_min_odds else ""
        verdict = (f"Worth a bet only at {v.min_odds:.2f} or better now{was}. Reply /odds {v.number} <your price>"
                   if good else f"It now needs {v.min_odds:.2f} or better{was}.")
        return f"{who}: {_starter_sentence(v)}.\n{numbers}\n{verdict}"
    if good:
        return (f"{who} still good: {_starter_sentence(v)}.\n{numbers}\n"
                f"Edge {v.edge:.1%} at {v.price:.2f}: still worth it at {v.min_odds:.2f} or better.")
    return (f"{who} changed: {_starter_sentence(v)}.\n{numbers}\n"
            f"New edge {v.edge:.1%} at {v.price:.2f}, so it's no longer a strong pick.\n"
            "If you haven't bet, skip it. If you already bet, nothing to do: it still counts as made.")


def _called_off_block(views: list[UpdateView]) -> str:
    v = views[0]
    reason = f" ({v.reason})" if v.reason else ""
    verb = "is" if len(views) == 1 else "are"
    lines = [f"Game {v.kind}: {_game_name(v)}, {day_label(v.us_date)}{reason}.",
             f"{_items(views)} {verb} cancelled. If you already bet, check your book's rules; most void the bet."]
    if any(x.in_parlay for x in views):
        lines.append("The parlay drops that leg; its other legs still count.")
    return "\n".join(lines)


def _suspended_block(views: list[UpdateView]) -> str:
    v = views[0]
    reason = f" ({v.reason})" if v.reason else ""
    verb = "waits" if len(views) == 1 else "wait"
    return (f"Game suspended: {_game_name(v)}, {day_label(v.us_date)}{reason}.\n"
            f"{_items(views)} {verb} for the game to finish and {'is' if len(views) == 1 else 'are'} graded then.")


def update_text(at: datetime, views: list[UpdateView], min_edge: float, replay: bool = False) -> str | None:
    """One message for an update run's changes, game by game. None when nothing changed."""
    if not views:
        return None
    blocks = [("\n".join([REPLAY_LINE, f"Update, {format_manila(at)} (Manila)"]) if replay
               else f"Update, {format_manila(at)} (Manila)")]
    games = list(dict.fromkeys(v.game_id for v in views))  # in the order they came
    for game_id in games:
        group = sorted((v for v in views if v.game_id == game_id), key=lambda v: v.number)
        if group[0].kind in ("postponed", "cancelled"):
            blocks.append(_called_off_block(group))
        elif group[0].kind == "suspended":
            blocks.append(_suspended_block(group))
        else:
            blocks += [_change_block(v, min_edge) for v in group]
    return "\n\n".join(blocks)


# ---------------------------------------------------------------- results (the results job, 2 PM)


@dataclass
class ResultLine:
    """A strong pick's result (or a price check I bet on), with my own bets on it."""

    number: int
    title: str  # like "Nationals to win vs Tigers (game 2)"
    strong: bool
    price: float
    outcome: str | None  # win, loss, push or void; None while its game isn't over
    profit: float | None
    clv: float | None
    dropped: bool = False  # my book's price was below the minimum, so it wasn't bet
    mine: list[tuple[int, float, float | None]] = field(default_factory=list)  # my bets: stake, price, profit


@dataclass
class ResultsDay:
    day: date
    lines: list[ResultLine] = field(default_factory=list)
    parlay: tuple[int, str | None, float | None] | None = None  # legs, outcome, profit
    checks_clv: list[float] = field(default_factory=list)  # price checks I didn't bet, in number order
    leans: int = 0  # shadow leans with a closing price
    leans_clv: float | None = None  # their average CLV (close minus 3 PM no-vig chance)
    played: int = 0  # games played that date (the main date only)
    closed: int = 0  # of those, games with a closing price


@dataclass
class ResultsView:
    days: list[ResultsDay]
    bankroll: float
    start: float
    streak: int
    paused: str | None
    replay: bool = False


OUTCOME_WORDS = {"win": "WON", "loss": "LOST", "push": "PUSH", "void": "VOID"}


def _php(value: float) -> str:
    return f"{value:+,.0f} PHP"


def _result_line(r: ResultLine) -> str:
    head = f"{r.number}) {r.title}" + ("" if r.strong else " (price check)")
    if not r.strong:
        state = "not a strong pick"
    elif r.dropped:
        state = "not bet: your book's price was below the minimum"
    elif r.outcome is None:
        state = "waiting for the game to finish"
    else:
        state = f"{OUTCOME_WORDS[r.outcome]}, {_php(r.profit or 0)}"
    notes = [f"CLV {r.clv:+.1%}"] if r.clv is not None else []
    for stake, price, profit in r.mine:
        notes.append(f"You placed {stake:,} at {price:.2f}" + (f": {_php(profit)}" if profit is not None else ""))
    return f"{head} at {r.price:.2f}: {state}" + (f"\n   {'. '.join(notes)}." if notes else "")


def _checks_line(clvs: list[float]) -> str:
    n = len(clvs)
    toward = sum(c > 0 for c in clvs)
    if toward == 0:
        how = f"the market moved against {'it' if n == 1 else f'all {n}'}"
    elif toward == n:
        how = f"the market moved our way on {'it' if n == 1 else f'all {n}'}"
    else:
        how = f"the market moved our way on {toward} of {n}"
    return f"Price checks not bet: {how} (CLV {', '.join(f'{c:+.1%}' for c in clvs)})."


def _leans_line(day: ResultsDay) -> str | None:
    if not day.leans or day.leans_clv is None:
        return None
    return f"Shadow leans: {day.leans}, average CLV {day.leans_clv * 100:+.2f} points."


def _day_line(d: ResultsDay) -> str:
    graded = [r for r in d.lines if r.strong and r.outcome is not None]
    words = (("win", "won"), ("loss", "lost"), ("push", "pushed"), ("void", "void"))
    counts = ", ".join(f"{n} {word}" for n, word in ((sum(r.outcome == o for r in graded), w) for o, w in words) if n)
    parlay = d.parlay is not None and d.parlay[1] is not None
    total = sum(r.profit or 0 for r in graded) + ((d.parlay[2] or 0) if parlay and d.parlay else 0)
    return f"Day: {counts or 'nothing graded yet'}, {_php(total)}{' with the parlay' if parlay else ''}."


def results_text(view: ResultsView) -> str | None:
    """The 2 PM results message, or None when there's nothing to report (a day without games)."""
    days = [d for d in view.days if d.lines or d.parlay or d.leans or d.checks_clv or d.played]
    if not days:
        return None
    change = (view.bankroll - view.start) / view.start if view.start else 0.0
    money = f"Bankroll {view.bankroll:,.0f} PHP (start {view.start:,.0f}, {change:+.1%})."
    stops = f"Stop rules: picks are paused ({view.paused})." if view.paused else "Stop rules: none."
    streak = f"Losses in a row: {view.streak}. {stops}"
    blocks = []
    for i, d in enumerate(days):
        top = [REPLAY_LINE] if view.replay and i == 0 else []
        last = i == len(days) - 1
        head = f"Results for {day_label(d.day)} (US date)"
        closing = (f"Closing prices: {d.closed} of {d.played} games, so some CLV is missing."
                   if d.closed < d.played else None)
        extras = [x for x in (_checks_line(d.checks_clv) if d.checks_clv else None, _leans_line(d), closing) if x]
        if not d.lines and d.parlay is None:
            blocks.append("\n".join([*top, f"{head}: no strong picks.", *([money, streak] if last else []), *extras]))
            continue
        body = [_result_line(r) for r in d.lines]
        if d.parlay is not None:
            legs, outcome, profit = d.parlay
            state = f"{OUTCOME_WORDS[outcome]}, {_php(profit or 0)}" if outcome else "waiting for its games"
            body.append(f"Parlay ({legs} legs): {state}")
        blocks += ["\n".join([*top, head]), "\n".join(body)]
        if last:
            blocks.append("\n".join([_day_line(d), money, streak, *extras,
                                     "CLV above 0 means we beat the closing price.", "Today's picks come at 3:00 PM."]))
        else:
            blocks.append("\n".join([_day_line(d), *extras]))
    return "\n\n".join(blocks)


# ---------------------------------------------------------------- the weekly summary (Mondays)


def _week_span(first: date, last: date) -> str:
    if first.month == last.month:
        return f"{first:%a} {first.day} to {day_label(last)}"
    return f"{day_label(first)} to {day_label(last)}"


def _range(r: Any, scale: float = 100.0, unit: str = "%", digits: int = 1) -> str:
    return f"{r.low * scale:+.{digits}f}{unit} to {r.high * scale:+.{digits}f}{unit}"


def weekly_text(week: Any, replay: bool = False) -> str:
    """The Monday summary of a week of US dates (src/pipeline/weekly.py Week), as in the approved mock-up."""
    span = _week_span(week.first, week.last)
    head = (f"Week {week.test_week} of {week.test_weeks}: {span} (US dates)" if week.test_week
            else f"Week of {span} (US dates)")
    picks = []
    if week.strong:
        counts = ", ".join(f"{n} {word}" for n, word in ((week.won, "won"), (week.lost, "lost"),
                                                        (week.pushed, "pushed"), (week.void, "void"),
                                                        (week.strong - week.picks, "not graded yet")) if n)
        picks.append(f"Strong picks: {week.strong} ({counts}).")
        if week.roi is not None:
            picks.append(f"Profit {week.profit:+,.0f} PHP on {week.staked:,.0f} staked: ROI {week.roi.mean:+.1%}, "
                         f"likely between {week.roi.low:+.0%} and {week.roi.high:+.0%}. One week proves little.")
    else:
        picks.append("No strong picks this week. Skipping is part of the plan.")
    if week.pick_clv is not None:
        picks.append(f"CLV of picks: {week.pick_clv.mean:+.1%} (likely {_range(week.pick_clv)}).")
    if week.leans is not None:
        picks.append(f"Shadow leans: {week.leans.count}, CLV {week.leans.mean * 100:+.2f} points (likely "
                     f"{_range(week.leans, unit='', digits=2)}). This feeds the go-live gate.")
    if week.checks:
        clv = f", CLV {week.checks_clv:+.1%}" if week.checks_clv is not None else ""
        picks.append(f"Price checks: {week.checks}{clv}.")
    if week.parlays:
        picks.append(f"Parlays: {week.parlays_won} of {week.parlays} won, {week.parlay_profit:+,.0f} PHP "
                     "(tracked separately).")
    blocks = ["\n".join((["REPLAY of a past week, not real picks."] if replay else []) + [head]), "\n".join(picks)]
    if week.baselines:
        names = {"home": "every home team", "favorite": "every favorite"}
        flat = ", ".join(f"{names[k]} {v:+.1%}" for k, v in week.baselines.items())
        blocks.append(f"Same {week.games} games, {week.stake:,} PHP each at the same prices: {flat}.")
    extremes = []
    words = {"win": "won", "loss": "lost", "push": "push", "void": "void", None: "not graded yet"}
    for label, x in (("Best", week.best), ("Worst", week.worst)):
        if x is not None:
            extremes.append(f"{label} CLV: {x.title}, {day_label(x.day)}, {x.clv:+.1%} ({words[x.outcome]}).")
    if extremes:
        blocks.append("\n".join(extremes))
    low = f" ({week.skipped_low} because the price was below the minimum)" if week.skipped_low else ""
    blocks.append("\n".join([
        f"You placed {week.placed} and skipped {week.skipped}{low}. Book prices logged: {week.book_prices} of the "
        f"{week.book_prices_needed} the gate needs.",
        f"Bankroll {week.bankroll:,.0f} PHP (start {week.start:,.0f}). Losses in a row: {week.streak}."]))
    return "\n\n".join(blocks)


# ---------------------------------------------------------------- alerts: a stop rule, a job that failed


SELF_REVIEW = (
    "1. Did you bet only the suggested picks, at the suggested stakes?",
    "2. Were your prices at or above the lowest odds shown?",
    "3. Do the {n} losses share a cause: the same team, the same kind of pick, a data problem or a late starter "
    "change?",
    "4. Was their CLV above 0? If yes, the market agreed with us and the losses are likely bad luck. If no, the "
    "model may be off: tell Claude.",
)


def stop_text(kind: str, streak: int, bankroll: float, start: float) -> str:
    """The stop-rule alert: 5 losses in a row (with the self-review) or the bankroll 25% below its start."""
    if kind == "review":
        return "\n".join([f"⛔ PS5: picks are paused after {streak} losses in a row.",
                          "Shadow leans are still logged. Picks restart when you finish this self-review:",
                          *[q.format(n=streak) for q in SELF_REVIEW],
                          "When you're done, send /resume reviewed"])
    drop = (start - bankroll) / start if start else 0.0
    return (f"⛔ PS5: all picks are paused. The bankroll is {bankroll:,.0f} PHP, {drop:.0%} below its start of "
            f"{start:,.0f} PHP.\nThis is the stop rule from the Brief: read the checklist in Part C of "
            "docs/master-prompt.md before anything else.\nPicks restart only when you send /resume restart")


JOB_MEANING = {
    "daily": "no picks or price checks yet for this US date",
    "update": "a starter change or a postponement may not be checked until the next hourly run",
    "closing": "closing prices may be missing, so some CLV can't be measured (the gate needs 90% of games)",
    "results": "the picks aren't graded and the bankroll isn't updated until it runs",
}


def failed_text(job: str, day: date, error: str) -> str:
    """The alert when a scheduled job stops with an error."""
    error = error.strip().rstrip(".") or "an unknown error"
    return "\n".join([f"⚠️ PS5 alert: the {job} job failed for US date {day_label(day)}",
                      f"What broke: {error[:300]}.",
                      f"What it means: {JOB_MEANING.get(job, 'its work for the day is not done')}.",
                      f"What to do: run python manage.py {job} again on the laptop (repeating it is safe). If it "
                      "fails again, show Claude the message and today's file in logs/."])


# ---------------------------------------------------------------- /stats


def _lean_line(r: Any) -> str:
    if r is None:
        return "a) Shadow leans: none with a closing price yet."
    verdict = ("Above 0 so far." if r.low > 0 and r.mean > 0 else
               "Above 0, but its range isn't yet." if r.mean > 0 else "Not above 0.")
    return (f"a) Shadow leans: {r.count:,}, CLV {r.mean * 100:+.2f} points (likely {r.low * 100:+.2f} to "
            f"{r.high * 100:+.2f}). {verdict}")


def stats_text(s: Any, settings: Any) -> str:
    """The /stats reply: the paper test's day, bankroll, record and CLV, then the go-live gate so far."""
    span = s.span
    if span is None:
        head = "The paper test hasn't started (paper_test.start_date in the settings). Everything logged so far:"
    elif span.over:
        head = f"Paper test: over, {span.days} days from {day_label(span.first)} to {day_label(span.last)}."
    else:
        head = f"Paper test: day {span.day} of {span.days} (started {day_label(span.first)})."
    change = (s.bankroll - s.start) / s.start if s.start else 0.0
    lines = [head, f"Bankroll {s.bankroll:,.0f} PHP (start {s.start:,.0f}, {change:+.1%})."]
    if s.graded:
        counts = [f"{s.graded} graded", f"{s.won} won", f"{s.lost} lost"]
        counts += [f"{n} {word}" for n, word in ((s.pushed, "pushed"), (s.void, "void")) if n]
        record = f"Strong picks: {', '.join(counts)}, {_php(s.profit)}"
        if s.roi is not None:
            record += f" (ROI {s.roi.mean:+.1%}, likely {s.roi.low:+.0%} to {s.roi.high:+.0%})"
        lines.append(record + ".")
    else:
        lines.append("Strong picks: none graded yet.")
    if s.parlays:
        lines.append(f"Parlays: {s.parlays_won} of {s.parlays} won, {_php(s.parlay_profit)}.")
    clv = "none yet" if s.pick_clv is None else f"{s.pick_clv:+.1%}"
    lines.append(f"CLV of picks: {clv}. Losses in a row: {s.streak}.")
    lines.append(f"Stop rules: picks are paused ({s.paused})." if s.paused else "Stop rules: none.")
    gate = s.gate
    if gate is None:
        lines += ["", "The go-live gate starts counting on the paper test's first day."]
        return "\n".join(lines)
    success = settings.success
    lines += ["", f"Go-live gate{'' if span.over else ' so far'} (all four must pass at week {span.weeks}):",
              _lean_line(s.leans)]
    book = f"b) Your book's prices: {s.book_prices:,} of {int(success.min_logged_prices)} logged"
    if s.books is not None:
        book += f", CLV {s.books.mean:+.1%} (likely {s.books.low:+.1%} to {s.books.high:+.1%})"
    lines.append(book + ".")
    cal = gate.calibration
    if cal.games:
        lines.append(f"c) The model's favored side: predicted {cal.predicted:.1%}, won {cal.actual:.1%} of "
                     f"{cal.games:,} games, {cal.gap * 100:.1f} points apart (it needs "
                     f"{float(success.max_calibration_gap) * 100:.0f} or less).")
    else:
        lines.append("c) The model's chances: no finished games yet.")
    incidents = ("No data incidents." if not gate.incidents else
                 f"{plural(gate.incidents, 'data incident')} in the last {int(success.incident_free_days)} days.")
    lines.append(f"d) On time {gate.on_time_days} of {plural(gate.game_days, 'day')}. Closing prices for "
                 f"{gate.games_with_close:,} of {plural(gate.games, 'game')}. {incidents}")
    if span.over:
        lines.append("The test is over: python manage.py gate gives the verdict and its report.")
    return "\n".join(lines)


# ---------------------------------------------------------------- the go-live gate's verdict


def gate_text(result: Any, span: Any, report: str) -> str:
    """The go-live gate's verdict, sent once, with the results after the paper test's last day."""
    from src.betting.gate import DASH, PASS, RETHINK

    lines = [f"🏁 PS5: the {span.weeks}-week paper test is over ({day_label(span.first)} to {day_label(span.last)}).",
             f"Go-live gate: {result.verdict}."]
    for bar in result.bars:
        mark = "PASS" if bar.passed else ("CAN'T MEASURE" if bar.passed is None else "FAIL")
        line = f"{bar.key}) {bar.name[:1].upper()}{bar.name[1:]}: {mark}. {bar.number[:1].upper()}{bar.number[1:]}"
        line += "." if bar.spread == DASH else f" (likely {bar.spread})."
        if not bar.passed:
            line += f" It needs {bar.bar}."
        lines.append(line)
    profit = result.profit
    if profit.count:
        lines.append(f"Profit (never decides): ROI {profit.mean:+.1%} over {plural(profit.count, 'pick')}, likely "
                     f"{profit.low:+.0%} to {profit.high:+.0%}.")
    lines.append("")
    if result.verdict == PASS:
        lines.append("Every bar passed. Real money starts only if you agree: read the report first, then tell Claude "
                     "to switch project.mode to live. Stakes stay fixed at 1% until version 2.")
    else:
        lines.append(f"What now: {RETHINK} A changed model starts a fresh {span.weeks}-week paper test.")
    lines.append(f"The full report: {report}")
    return "\n".join(lines)


# ---------------------------------------------------------------- /today


@dataclass
class TodayItem:
    """One pick or price check as /today shows it, with what happened to it since 3 PM."""

    number: int
    title: str
    kind: str  # pick or price_check
    state: str
    state_note: str | None
    stake: int
    min_odds: float
    book_price: float | None
    first_pitch: datetime | None
    started: bool
    outcome: str | None
    profit: float | None
    placed: tuple[int, float] | None = None  # my bet: stake and price
    skipped: bool = False


def _today_line(i: TodayItem) -> str:
    head = f"{i.number}) {i.title}"
    if i.outcome is not None and i.kind == PICK:
        return f"{head}: {OUTCOME_WORDS.get(i.outcome, i.outcome.upper())}, {_php(i.profit or 0)}."
    if i.state == "cancelled":
        return f"{head}: cancelled ({i.state_note or 'its game was called off'})."
    if i.placed is not None:
        return f"{head}: you placed {i.placed[0]:,} at {i.placed[1]:.2f}."
    if i.skipped:
        return f"{head}: you skipped it."
    if i.state == "dropped":
        price = f" your book's {i.book_price:.2f} is" if i.book_price is not None else " the price is"
        return f"{head}: dropped ({price.strip()} below {i.min_odds:.2f})."
    if i.kind == PICK and i.state == "changed":
        return f"{head}: no longer a strong pick (it changed after 3 PM)."
    if i.kind == PICK:
        when = "under way" if i.started else (
            f"First pitch {format_manila(i.first_pitch)}" if i.first_pitch is not None else "First pitch not set")
        return f"{head}: strong pick, {i.stake:,} PHP.\n   Bet only at {i.min_odds:.2f} or better. {when}."
    if i.started:
        return f"{head}: price check, game under way."
    book = f" Your book: {i.book_price:.2f}." if i.book_price is not None else ""
    return f"{head}: price check, needs {i.min_odds:.2f}.{book}"


def today_text(day: date, at: datetime, items: list[TodayItem], parlay: Parlay | None, staked: int,
               cap: float, why: str | None = None, ran: bool = True) -> str:
    """The /today reply: each number of the latest 3 PM message with its latest status."""
    head = f"{day_label(day)} (US date), as of {format_manila(at)} Manila"
    if not ran:
        return f"{head}: no 3 PM message for this date yet."
    if not items:
        lines = [f"{head}: no strong picks or price checks."]
        return "\n".join([*lines, why] if why else lines)
    lines = [head, *(_today_line(i) for i in items)]
    if parlay is not None:
        legs = len(json.loads(parlay.legs or "[]"))
        line = f"Parlay: {legs} legs at {parlay.price:.2f}, {parlay.stake:,} PHP"
        if parlay.outcome is not None:
            line += f": {OUTCOME_WORDS.get(parlay.outcome, parlay.outcome.upper())}, {_php(parlay.profit or 0)}"
        lines.append(line + ".")
    lines.append(f"Your bets so far: {staked:,} PHP. The daily cap is {cap:,.0f} PHP.")
    return "\n".join(lines)


# ---------------------------------------------------------------- the commands' fixed replies


HELP = "\n".join([
    "Commands (numbers are from the 3 PM message):",
    "/today  today's picks and price checks, latest status",
    "/odds 4 2.15  your book's price for number 4",
    "/placed 1 3.10 100  you bet number 1 at 3.10, 100 PHP",
    "/skip 1 price too low  you didn't bet number 1, and why",
    "/note 1 any text  a note on number 1",
    "/stats  bankroll, record, CLV and the go-live gate",
    "/pause reason  stop picks (leans are still logged)",
    "/resume  start again (after a stop rule, see the alert)",
    "/help  this list",
])
