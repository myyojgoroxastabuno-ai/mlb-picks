"""python manage.py update: every hour from 9 PM to 10 AM Manila, the day's picks are checked again.

    python manage.py update                    Task Scheduler runs it hourly overnight
    python manage.py update --date 2026-06-15  replay: the postponements MLB's past schedule shows

Each run:

1. Reads the day's games from MLB again and saves them, noting what changed since the last look.
2. A postponed or cancelled game cancels its picks and price checks ("cancelled": void when graded).
3. A new starting pitcher re-runs that game: the frozen model's chance with the new starters, a
   fresh odds check for that game alone (2 credits, only if the budget allows; else the 3 PM
   market), the blend and the edge. A pick is "still good" if its edge is still at least 3%, else
   "changed". A starter now TBD makes it "changed".
4. A new first-pitch time is reported; the closing job follows it by itself.

Only games with a pick or price check are re-run, and nothing new is picked after 3 PM. Lineup
checks wait for version 2. Phase 7 sends each update to Telegram.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.betting.blend import BlendWeights
from src.betting.edge import Offer, is_strong
from src.config import ConfigError
from src.data.errors import DataError
from src.data.fetch import FetchError
from src.data.odds_live import LiveOddsError, Quote, stored_quotes
from src.data.starters_live import Change, SlateGame, save_slate
from src.model.dataset import MONEYLINE
from src.model.registry import RegistryError
from src.pipeline.daily import Predictor, model_predictions
from src.pipeline.sources import Job, stored_forecast_infos
from src.pipeline.tables import CANCELLED, CHANGED, STILL_GOOD, ClosingWave, OddsCall, Pick, PickUpdate
from src.timeutil import MANILA, UTC, format_manila

RECHECK = "recheck"


def update_moment(day: date, settings: Any) -> datetime:
    """The last scheduled update for a US date: 10 AM Manila the next day (setting pipeline.update_to), in UTC."""
    clock = datetime.strptime(settings.pipeline.update_to, "%H:%M").time()
    return datetime.combine(day + timedelta(days=1), clock, tzinfo=MANILA).astimezone(UTC)


@dataclass
class Update:
    """One message-worthy change to a pick."""

    number: int
    label: str
    state: str  # still_good, changed or cancelled (or the state it keeps, for a time change)
    detail: str


@dataclass
class Updated:
    day: date
    updates: list[Update] = field(default_factory=list)
    changes: int = 0  # changes MLB's listing showed this run, with or without a pick
    notes: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return f"{self.day}: {self.changes} changes in MLB's listing, {len(self.updates)} pick updates"


def open_picks(session: Session, day: date) -> list[Pick]:
    """Picks and price checks of the day that a change can still affect."""
    return list(session.scalars(select(Pick).where(Pick.us_date == day, Pick.state != CANCELLED,
                                                   Pick.outcome.is_(None)).order_by(Pick.number)))


def run_update(job: Job, day: date, now: datetime, predict: Predictor = model_predictions) -> Updated:
    result = Updated(day)
    games, notes = job.sources.slate(day, now)
    result.notes += notes
    with Session(job.dbs.live) as live, live.begin():
        changes = save_slate(live, games, now)
    result.changes = len(changes)
    by_game: dict[str, list[Change]] = defaultdict(list)
    for change in changes:
        by_game[change.game_id].append(change)
    current = {g.game_id: g for g in games}
    with Session(job.dbs.live) as live:
        picks = open_picks(live, day)
        live.expunge_all()
    for game_id, game_changes in by_game.items():
        affected = [p for p in picks if p.game_id == game_id]
        game = current.get(game_id)
        if not affected or game is None:
            continue
        kinds = {c.kind for c in game_changes}
        if kinds & {"postponed", "cancelled"}:
            why = "postponed" if "postponed" in kinds else "cancelled"
            result.updates += _set_state(job, affected, CANCELLED, why, f"the game was {why}: void", now)
        elif "starter" in kinds:
            if game.first_pitch_utc is not None and game.first_pitch_utc <= now:
                result.notes.append(f"{game_id}: a starter changed after first pitch; the pick stands")
                continue
            result.updates += recheck(job, day, now, game, affected, game_changes, predict)
        elif "time" in kinds and game.first_pitch_utc is not None:
            when = format_manila(game.first_pitch_utc)
            result.updates += [Update(p.number, p.label, p.state, f"first pitch moved to {when} (Manila)")
                               for p in affected]
    return result


def _set_state(job: Job, picks: Sequence[Pick], state: str, reason: str, detail: str | dict[int, str],
               now: datetime, chances: dict[int, tuple[float | None, float | None]] | None = None) -> list[Update]:
    """Save a new state on each pick, with a pick_updates row that says why (one text, or one per pick ID)."""
    out = []
    with Session(job.dbs.live) as live, live.begin():
        for pick in picks:
            row = live.get(Pick, pick.id)
            chance, edge = (chances or {}).get(pick.id, (None, None))
            text = detail if isinstance(detail, str) else detail[pick.id]
            row.state, row.state_note, row.updated_at = state, text[:400], now
            live.add(PickUpdate(pick_id=pick.id, at=now, reason=reason, state=state, detail=text, chance=chance,
                                edge=edge))
            out.append(Update(pick.number, pick.label, state, text))
    return out


def _three_pm_quote(job: Job, day: date, game_id: str) -> Quote | None:
    with Session(job.dbs.live) as live:
        call = live.scalars(select(OddsCall).where(OddsCall.us_date == day, OddsCall.kind == "3pm")
                            .order_by(OddsCall.taken_at.desc())).first()
        if call is None:
            return None
        return next((q for q in stored_quotes(live, call.id) if q.game_id == game_id and q.market == MONEYLINE), None)


def _fresh_quote(job: Job, day: date, now: datetime, game: SlateGame) -> tuple[Quote | None, str | None]:
    """One odds call for this game alone, if the budget allows: (its quote, or why there's none)."""
    start = game.first_pitch_utc
    if start is None:
        return None, "no start time to ask for"
    with Session(job.dbs.live) as live:
        later = len(live.scalars(select(ClosingWave).where(ClosingWave.us_date == day,
                                                           ClosingWave.status == "planned")).all())
    try:
        with Session(job.dbs.live) as live, live.begin():
            taken = job.sources.odds(live, kind=RECHECK, day=day, now=now, games=[game],
                                     start=start - timedelta(minutes=1), end=start + timedelta(minutes=1),
                                     essential=False, later_today=later)
    except (FetchError, LiveOddsError, ConfigError) as err:
        return None, f"the odds call failed ({err})"
    if taken.refused:
        return None, taken.refused
    quotes = taken.reading.quotes if taken.reading else []
    quote = next((q for q in quotes if q.game_id == game.game_id and q.market == MONEYLINE), None)
    return quote, None if quote else "The Odds API didn't list the game"


def recheck(job: Job, day: date, now: datetime, game: SlateGame, picks: Sequence[Pick],
            changes: Sequence[Change], predict: Predictor) -> list[Update]:
    """Re-run one game after a starter change and judge each of its picks again."""
    what = "; ".join(f"{c.side} starter: {c.before or 'TBD'} → {c.after or 'TBD'}" for c in changes
                     if c.kind == "starter")
    if not game.starters_known:
        return _set_state(job, picks, CHANGED, "starter", f"{what}. With a starter TBD the model can't judge it "
                          "again: treat it as changed", now)
    try:
        entry = job.registry.get(picks[0].model_version)
        with Session(job.dbs.live) as live:
            weather = {k: v for k, v in stored_forecast_infos(live, day).items() if k == game.game_id}
        prediction = predict(job, entry, [game], weather).predictions[game.game_id]
    except (RegistryError, DataError, FetchError, KeyError) as err:
        return _set_state(job, picks, CHANGED, "starter", f"{what}. The model couldn't run again ({err}): treat "
                          "it as changed", now)
    quote, why = _fresh_quote(job, day, now, game)
    market_note = "fresh odds"
    if quote is None:
        quote = _three_pm_quote(job, day, game.game_id)
        market_note = f"the 3 PM market ({why})"
    weights = BlendWeights.from_settings(job.settings)
    min_edge = job.settings.money.min_edge
    details: dict[int, str] = {}
    chances: dict[int, tuple[float | None, float | None]] = {}
    states: dict[int, str] = {}
    for pick in picks:
        market_home = quote.home_chance if quote and quote.home_chance is not None else (
            pick.market_chance if pick.side == "home" else 1 - pick.market_chance)
        reference = (quote.price(pick.side) if quote and quote.price(pick.side) else pick.reference_price)
        blend_home = float(weights.home_chance(market_home, prediction.home_chance))
        chance = blend_home if pick.side == "home" else 1 - blend_home
        offer = Offer(pick.game_id, day, pick.market, pick.side, chance, prediction.chance(pick.side),
                      market_home if pick.side == "home" else 1 - market_home, float(reference), pick.worse_by,
                      book_price=pick.book_price)
        good = is_strong(offer.edge, min_edge)
        states[pick.id] = STILL_GOOD if good else CHANGED
        chances[pick.id] = (round(chance, 6), round(offer.edge, 6))
        verdict = (f"still worth it at {offer.min_odds(min_edge):.2f} or better" if good
                   else f"no longer strong: it now needs {offer.min_odds(min_edge):.2f} or better")
        details[pick.id] = (f"{what}. Model {pick.model_chance:.0%} → {offer.model_chance:.0%}; "
                            f"edge {pick.edge:+.1%} → {offer.edge:+.1%} at {offer.price:.2f} "
                            f"(judged on {market_note}): {verdict}")
    out = []
    for state in (STILL_GOOD, CHANGED):
        group = [p for p in picks if states[p.id] == state]
        if group:
            out += _set_state(job, group, state, "starter", {p.id: details[p.id] for p in group}, now, chances)
    return sorted(out, key=lambda u: u.number)


def render_update(result: Updated, now: datetime, replay: bool) -> str:
    title = "Replay update" if replay else "Update"
    lines = [f"{title} for US date {result.day:%a %d %b %Y}, checked {format_manila(now)} Manila"]
    if not result.updates:
        times = "1 time" if result.changes == 1 else f"{result.changes} times"
        lines.append("No change to any pick." if result.changes == 0 else
                     f"MLB's listing changed {times}, but no pick is affected.")
    for update in result.updates:
        lines.append(f" {update.number}. {update.label}: {update.state.replace('_', ' ')}. {update.detail}")
    if result.notes:
        lines.append("Notes:")
        lines += [f"- {n}" for n in result.notes]
    return "\n".join(lines)
