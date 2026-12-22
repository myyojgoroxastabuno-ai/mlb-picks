"""python manage.py results: about 2 PM Manila, after the US day's games are over.

    python manage.py results                    grade what's over, add the box scores (Task Scheduler, 2:00 PM)
    python manage.py results --date 2026-06-15  replay: grade that day's picks in data/replay.db

In order:

1. Grades every pick and parlay whose game is over, for the current slate and any earlier date
   still open: win, loss, push or void. A postponed or cancelled game is void; a suspended game
   waits until it ends. A pick stands whatever happens to the starting pitchers ("action").
2. Closing prices and CLV for every pick, price check, logged book price and shadow lean whose
   game has started: the closing no-vig chance from the last closing wave before first pitch.
3. The box scores (live only): every finished game of the season not yet in data/mlb.db goes in,
   in the same format as Retrosheet's (src/data/mlb_api.py convert_game), so the next day's
   features see it. A replay never changes data/mlb.db.
4. The bankroll and the stop rules, worked out again from every settled bet (src/pipeline/ledger.py).

Phase 7 sends the result to Telegram each morning; Phase 6 prints it and saves it.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.data.errors import DataError
from src.data.fetch import FetchError
from src.data.mlb_api import GAME_TYPES, played_games
from src.data.starters_live import SlateGame, save_slate, schedule_homes, season_teams
from src.data.tables import Game, Team, replace_games, replace_teams, save_players
from src.data.teams import TeamCodes
from src.db import ShadowLean
from src.pipeline.ledger import Ledger, ledger_now
from src.pipeline.sources import Job
from src.pipeline.tables import (
    CANCELLED,
    DROPPED,
    PICK,
    Alert,
    BookPrice,
    LiveGame,
    OddsCall,
    OddsQuote,
    Parlay,
    Pick,
)
from src.timeutil import MANILA, UTC, format_manila

WIN, LOSS, PUSH, VOID = "win", "loss", "push", "void"
OVER_STATES = ("final", "postponed", "cancelled")


def results_moment(day: date, settings: Any) -> datetime:
    """When the results job runs for a US date: 2 PM Manila the next day (setting pipeline.results_time), in UTC."""
    clock = datetime.strptime(settings.pipeline.results_time, "%H:%M").time()
    return datetime.combine(day + timedelta(days=1), clock, tzinfo=MANILA).astimezone(UTC)


# ---------------------------------------------------------------- grading


def side_outcome(market: str, side: str, line: float | None, game: SlateGame | None) -> str | None:
    """A side's result once its game is over, or None while it isn't (or the game can't be found)."""
    if game is None or game.state not in OVER_STATES:
        return None
    if game.state != "final" or game.away_score is None or game.home_score is None:
        return VOID  # postponed or cancelled: the stake comes back
    away, home = game.away_score, game.home_score
    if market == "moneyline":
        if away == home:
            return VOID  # a game ended tied (it happens once in a long while)
        return WIN if (home > away) == (side == "home") else LOSS
    if market == "total":
        if line is None:
            return None
        if game.innings is not None and game.innings < game.scheduled_innings:
            return VOID  # a shortened game: totals bets are off
        runs = away + home
        if runs == line:
            return PUSH
        return WIN if (runs > line) == (side == "over") else LOSS
    raise ValueError(f"no grading rule for the {market} market")


def profit_for(outcome: str, stake: float, price: float) -> float:
    if outcome == WIN:
        return round(stake * (price - 1), 2)
    if outcome == LOSS:
        return -float(stake)
    return 0.0


def parlay_outcome(legs: Sequence[tuple[str | None, float]], stake: float) -> tuple[str, float, float] | None:
    """(outcome, price, profit) from the legs' (outcome, price), or None while a leg that matters is still open.

    A lost leg loses the parlay at once. A void or pushed leg drops out and the rest stand at
    their prices multiplied; with every leg void, the parlay is void.
    """
    if any(outcome == LOSS for outcome, _ in legs):
        return LOSS, math.prod(price for _, price in legs), -float(stake)
    if any(outcome is None for outcome, _ in legs):
        return None
    won = [price for outcome, price in legs if outcome == WIN]
    if not won:
        return VOID, 1.0, 0.0
    price = math.prod(won)
    return WIN, price, round(stake * (price - 1), 2)


@dataclass
class Graded:
    """What one run graded."""

    picks: list[int] = field(default_factory=list)  # pick IDs graded this run
    parlays: list[date] = field(default_factory=list)
    clv: int = 0  # picks, price checks, book prices and leans given their closing price this run
    added: list[str] = field(default_factory=list)  # games added to data/mlb.db
    notes: list[str] = field(default_factory=list)
    dates: list[date] = field(default_factory=list)  # the dates looked at


def open_dates(session: Session, until: date) -> list[date]:
    """Dates up to `until` with a pick, parlay, book price or lean still waiting for a grade or a CLV."""
    found: set[date] = set()
    found |= set(session.scalars(select(Pick.us_date).where(Pick.us_date <= until, Pick.kind == PICK,
                                                            Pick.outcome.is_(None), Pick.state != DROPPED)))
    found |= set(session.scalars(select(Pick.us_date).where(Pick.us_date <= until, Pick.close_chance.is_(None))))
    found |= set(session.scalars(select(Parlay.us_date).where(Parlay.us_date <= until, Parlay.outcome.is_(None))))
    found |= set(session.scalars(select(ShadowLean.us_date).where(ShadowLean.us_date <= until,
                                                                  ShadowLean.market_close.is_(None))))
    return sorted(found)


def grade_day(session: Session, day: date, games: dict[str, SlateGame], now: datetime, graded: Graded) -> None:
    """Grade one date's open picks and parlay from its games as MLB lists them now."""
    picks = list(session.scalars(select(Pick).where(Pick.us_date == day)))
    for pick in picks:
        if pick.kind != PICK or pick.outcome is not None or pick.state == DROPPED:
            continue
        if pick.state == CANCELLED:
            outcome = VOID
        else:
            outcome = side_outcome(pick.market, pick.side, pick.line, games.get(pick.game_id))
            if outcome is None and pick.game_id not in games:
                graded.notes.append(f"{pick.game_id} isn't in MLB's list for {day} any more, so pick {pick.number} "
                                    "waits")
        if outcome is None:
            continue
        pick.outcome = outcome
        pick.profit = profit_for(outcome, pick.stake, pick.price)
        pick.settled_at = now
        graded.picks.append(pick.id)
    by_id = {p.id: p for p in picks}
    parlay = session.scalars(select(Parlay).where(Parlay.us_date == day)).one_or_none()
    if parlay is not None and parlay.outcome is None:
        legs = []
        for pick_id in json.loads(parlay.legs):
            leg = by_id.get(pick_id)
            dropped = leg is None or leg.state == DROPPED  # a leg I never bet drops out like a void one
            legs.append((VOID, 1.0) if dropped else (leg.outcome, leg.price))
        settled = parlay_outcome(legs, parlay.stake)
        if settled is not None:
            parlay.outcome, _, parlay.profit = settled
            parlay.settled_at = now
            graded.parlays.append(day)


# ---------------------------------------------------------------- closing prices and CLV


def closing_quotes(session: Session, day: date, first_pitch: dict[str, datetime | None]) -> dict[tuple[str, str],
                                                                                                    OddsQuote]:
    """Each game's and market's closing quote: from the last closing call taken before its first pitch."""
    rows = session.execute(select(OddsQuote, OddsCall.taken_at).join(OddsCall, OddsQuote.call_id == OddsCall.id)
                           .where(OddsCall.us_date == day, OddsCall.kind == "closing")
                           .order_by(OddsCall.taken_at, OddsCall.id))
    out: dict[tuple[str, str], OddsQuote] = {}
    for quote, taken_at in rows:
        start = first_pitch.get(quote.game_id)
        if start is not None and taken_at > start:
            continue  # taken after the game began: not a closing price
        out[(quote.game_id, quote.market)] = quote
    return out


def _close_chance(quote: OddsQuote | None, side: str, line: float | None) -> float | None:
    if quote is None or quote.home_chance is None:
        return None
    if quote.market == "total" and line is not None and quote.line != line:
        return None  # the closing line moved: a chance at another line can't be compared
    first = quote.home_chance
    return float(first if side in ("home", "over") else 1 - first)


def add_clv(session: Session, day: date, games: dict[str, SlateGame], now: datetime, graded: Graded) -> None:
    """Closing chances and CLV for whatever has started and has a closing price but no CLV yet."""
    first_pitch = {gid: g.first_pitch_utc for gid, g in games.items()}
    for row in session.scalars(select(LiveGame).where(LiveGame.us_date == day)):
        first_pitch.setdefault(row.game_id, row.first_pitch_utc)
    quotes = closing_quotes(session, day, first_pitch)

    def started(game_id: str) -> bool:
        start = first_pitch.get(game_id)
        game = games.get(game_id)
        return start is not None and start <= now and (game is None or game.state not in ("postponed", "cancelled"))

    for pick in session.scalars(select(Pick).where(Pick.us_date == day, Pick.close_chance.is_(None))):
        if started(pick.game_id):
            chance = _close_chance(quotes.get((pick.game_id, pick.market)), pick.side, pick.line)
            if chance is not None:
                pick.close_chance, pick.clv = chance, round(pick.price * chance - 1, 6)
                graded.clv += 1
    for price in session.scalars(select(BookPrice).where(BookPrice.us_date == day, BookPrice.close_chance.is_(None))):
        if started(price.game_id):
            pick = session.get(Pick, price.pick_id)
            chance = _close_chance(quotes.get((price.game_id, price.market)), price.side, pick.line if pick else None)
            if chance is not None:
                price.close_chance, price.clv = chance, round(price.price * chance - 1, 6)
                graded.clv += 1
    for lean in session.scalars(select(ShadowLean).where(ShadowLean.us_date == day,
                                                         ShadowLean.market_close.is_(None))):
        if started(lean.game_id):
            chance = _close_chance(quotes.get((lean.game_id, lean.market)), lean.side, None)
            if chance is not None:
                lean.market_close, lean.clv, lean.closed_at = chance, round(chance - lean.market_3pm, 6), now
                graded.clv += 1


# ---------------------------------------------------------------- box scores into data/mlb.db (live only)


def add_box_scores(job: Job, until: date, now: datetime, graded: Graded) -> None:
    """Every finished game of the season up to `until` that data/mlb.db doesn't have yet, in Retrosheet's format."""
    season = until.year
    api = job.sources.mlb
    try:
        schedule = api.season_schedule(season, now.date(), fresh=True)
    except FetchError as err:
        graded.notes.append(f"box scores not added: MLB's {season} schedule didn't come ({err}); "
                            "the next run tries again")
        return
    finished = [g for g in played_games(schedule) if g.us_date <= until and g.game_type in GAME_TYPES]
    homes = schedule_homes(schedule, job.settings.data_checks.neutral_site_max_games)
    teams = TeamCodes.load(job.root)
    with Session(job.dbs.history) as history, history.begin():
        stored = set(history.scalars(select(Game.game_id).where(Game.season == season)))
        seen = season_teams(history, season)
        _season_team_rows(history, season, {g.home_team_id for g in schedule} | {g.away_team_id for g in schedule},
                          seen)
    codes = dict(seen.codes)
    for game in finished:
        game_id = f"{teams.code_for(game.home_team_id, season, codes)}{game.us_date:%Y%m%d}{game.game_number}"
        if game_id in stored:
            continue
        try:
            rows = api.game_rows(game, teams, codes)
        except (FetchError, DataError) as err:
            graded.notes.append(f"{game_id}: box score not added ({err}); the next run tries again")
            continue
        parks = homes.get((season, game.home_team_id))
        for row in rows.games:
            row["neutral_site"] = bool(parks) and game.venue_id is not None and game.venue_id not in parks
        with Session(job.dbs.history) as history, history.begin():
            replace_games(history, rows)
            save_players(history, rows.players.values())
        graded.added.append(game_id)


def _season_team_rows(history: Session, season: int, team_ids: set[int], seen: Any) -> None:
    """A new season's teams table rows, copied from the latest season stored (the teams rarely change)."""
    if history.scalar(select(func.count()).select_from(Team).where(Team.season == season)) or not seen.codes:
        return
    replace_teams(history, season, [{"team_id": t, "retro_code": seen.codes[t], "name": seen.names.get(t, str(t)),
                                     "league": seen.leagues.get(t, "")} for t in sorted(team_ids) if t in seen.codes])


# ---------------------------------------------------------------- the job


@dataclass
class Results:
    day: date
    graded: Graded
    ledger: Ledger
    text: str

    def summary(self) -> str:
        g = self.graded
        return (f"{self.day}: graded {len(g.picks)} picks and {len(g.parlays)} parlays, {g.clv} closing prices, "
                f"{len(g.added)} box scores added; bankroll {self.ledger.bankroll:,.0f} PHP")


def run_results(job: Job, day: date, now: datetime) -> Results:
    """Grade what's over up to `day`, add CLV and (live) the box scores, then check the stop rules."""
    graded = Graded()
    with Session(job.dbs.live) as live:
        dates = open_dates(live, day)
    if day not in dates:
        dates.append(day)
    for each in sorted(dates):
        try:
            games, notes = job.sources.slate(each, now)
        except FetchError as err:
            graded.notes.append(f"{each}: MLB's results didn't come ({err}); nothing graded, the next run tries again")
            continue
        graded.notes += [n for n in notes if n not in graded.notes]
        by_id = {g.game_id: g for g in games}
        with Session(job.dbs.live) as live, live.begin():
            save_slate(live, games, now)  # the games table keeps each game's final state and score
            grade_day(live, each, by_id, now, graded)
            add_clv(live, each, by_id, now, graded)
        graded.dates.append(each)
    if not job.replay:
        add_box_scores(job, day, now, graded)
    with Session(job.dbs.live) as live:
        ledger = ledger_now(live, job.settings, until=now)
    if ledger.paused:
        _stop_alert(job, day, now, ledger.paused)
    return Results(day, graded, ledger, render_results(job, graded, ledger, now))


def _stop_alert(job: Job, day: date, now: datetime, why: str) -> None:
    """Note a stop rule once a day. The results job then sends its alert (src/bot/notify.py send_stop_alert)."""
    with Session(job.dbs.live) as live, live.begin():
        if live.scalars(select(Alert).where(Alert.kind == "stop_rule", Alert.us_date == day)).first() is None:
            live.add(Alert(kind="stop_rule", us_date=day, sent_at=now, text=f"Picks are paused: {why}"))


# ---------------------------------------------------------------- the report


def _money(value: float) -> str:
    return f"{value:+,.0f} PHP"


def render_results(job: Job, graded: Graded, ledger: Ledger, now: datetime) -> str:
    title = "Replay results" if job.replay else "Results"
    lines = [f"{title}, checked {format_manila(now)} Manila"]
    with Session(job.dbs.live) as live:
        for day in graded.dates:
            picks = list(live.scalars(select(Pick).where(Pick.us_date == day).order_by(Pick.number)))
            parlay = live.scalars(select(Parlay).where(Parlay.us_date == day)).one_or_none()
            leans = list(live.scalars(select(ShadowLean).where(ShadowLean.us_date == day)))
            games = list(live.scalars(select(LiveGame).where(LiveGame.us_date == day)))
            closed = {q for (q,) in live.execute(select(OddsQuote.game_id).join(OddsCall).where(
                OddsCall.us_date == day, OddsCall.kind == "closing"))}
            if not picks and not leans and not games:
                continue
            lines.append("")
            lines.append(f"US date {day:%a %d %b %Y}:")
            for pick in picks:
                lines.append(_pick_line(pick))
            if parlay is not None:
                state = (f"{parlay.outcome.upper()} {_money(parlay.profit or 0)}" if parlay.outcome
                         else "waiting for its games")
                lines.append(f" Parlay ({len(json.loads(parlay.legs))} legs, stake {parlay.stake:,} PHP): {state}")
            closed_leans = [x.clv for x in leans if x.clv is not None]
            if leans:
                average = (f", average CLV {sum(closed_leans) / len(closed_leans) * 100:+.2f} points"
                           if closed_leans else "")
                lines.append(f" Shadow leans: {len(closed_leans)} of {len(leans)} have a closing price{average}")
            played = [g for g in games if g.state not in ("postponed", "cancelled")]
            if played:
                have = sum(1 for g in played if g.game_id in closed)
                lines.append(f" Closing prices: {have} of {len(played)} games")
    lines.append("")
    risk = ledger.risk
    lines.append(f"Bankroll: {ledger.bankroll:,.0f} PHP (start {risk.start:,.0f}); losses in a row: {risk.streak}")
    lines.append(f"Picks are paused: {ledger.paused}" if ledger.paused else "Stop rules: none hit")
    if not job.replay:
        lines.append(f"Box scores added to data/mlb.db: {len(graded.added)}")
    if graded.notes:
        lines.append("Notes:")
        lines += [f"- {n}" for n in graded.notes]
    return "\n".join(lines)


def _pick_line(pick: Pick) -> str:
    kind = "price check" if pick.kind != PICK else f"stake {pick.stake:,} PHP"
    head = f" {pick.number}. {pick.label} ({kind}, at {pick.price:.2f})"
    if pick.kind != PICK:
        state = "not bet"
    elif pick.state == DROPPED:
        state = "dropped: my book's price was too low"
    elif pick.outcome is None:
        state = "waiting for its game"
    else:
        state = f"{pick.outcome.upper()} {_money(pick.profit or 0)}"
    clv = f", CLV {pick.clv:+.1%}" if pick.clv is not None else ""
    return f"{head}: {state}{clv}"
