"""python manage.py closing: the closing odds, taken in up to 4 waves just before first pitch.

    python manage.py closing                    Task Scheduler runs it every 15 minutes, 10:30 PM to 10:30 AM Manila
    python manage.py closing --date 2026-06-15  replay a past day's waves into data/replay.db

Each run:

1. Reads the slate's games from live.db (the daily job saved them; the update job keeps them fresh).
2. Plans the games that still need a closing price into waves by start time: at most 4 waves a day
   (setting pipeline.closing_waves), each due 5 minutes before its first game (pipeline.closing_minutes_before).
   Games that start close together share a wave. The plan is made again at every run, so a game that
   moves or is postponed moves with it.
3. Takes the waves that are due: one odds call for games from that moment on, read only for the wave's
   games (2 credits). A wave due before the next run is waited for, so its prices are as close to first
   pitch as possible. Waves the laptop slept through are taken together, in one call.
4. A game that starts with no closing price is missed. Go-live bar 4d needs closing prices for at
   least 90% of games.

The results job turns these prices into each pick's, price check's and lean's CLV.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from src.config import ConfigError
from src.data.fetch import FetchError
from src.data.odds_live import STORED, LiveOddsError, load_budget
from src.data.starters_live import SlateGame, stored_slate
from src.db import ShadowLean
from src.pipeline.sources import Job
from src.pipeline.tables import CANCELLED, ClosingWave, OddsCall, OddsQuote, Pick
from src.timeutil import MANILA, UTC, format_manila, now_utc, prediction_moment

CLOSING = "closing"
PLANNED, TAKEN, SKIPPED, FAILED = "planned", "taken", "skipped", "failed"


@dataclass(frozen=True)
class WaveGame:
    game: SlateGame
    first_pitch: datetime  # MLB's start time, or an estimate for a doubleheader's game 2 listed as TBD
    essential: bool  # a pick, price check or lean needs its closing price


@dataclass
class Wave:
    games: list[WaveGame]

    @property
    def first_pitch(self) -> datetime:
        return min(g.first_pitch for g in self.games)

    @property
    def last_pitch(self) -> datetime:
        return max(g.first_pitch for g in self.games)

    @property
    def essential(self) -> bool:
        return any(g.essential for g in self.games)

    def due_at(self, before: timedelta) -> datetime:
        return self.first_pitch - before

    def game_ids(self) -> list[str]:
        return [g.game.game_id for g in self.games]


def plan_waves(games: Sequence[WaveGame], slots: int) -> list[Wave]:
    """Group games into at most `slots` waves by start time.

    Games with the same start time always share a wave. While there are too many waves, the two
    neighbours that make the shortest merged wave (first to last start) join, the earliest pair on a
    tie, so no game's closing price is taken much earlier than it has to be.
    """
    if slots <= 0 or not games:
        return []
    clusters: list[list[WaveGame]] = []
    for game in sorted(games, key=lambda g: (g.first_pitch, g.game.game_id)):
        if clusters and clusters[-1][-1].first_pitch == game.first_pitch:
            clusters[-1].append(game)
        else:
            clusters.append([game])
    while len(clusters) > slots:
        spans = [clusters[i + 1][-1].first_pitch - clusters[i][0].first_pitch for i in range(len(clusters) - 1)]
        i = spans.index(min(spans))
        clusters[i:i + 2] = [clusters[i] + clusters[i + 1]]
    return [Wave(cluster) for cluster in clusters]


def first_pitches(games: Sequence[SlateGame], gap: timedelta) -> dict[str, datetime]:
    """Each game's start: MLB's time, or for a doubleheader's game 2 still listed as TBD, game 1's plus the gap.

    A TBD time on any other game is MLB's placeholder, not a time, so that game gets none.
    """
    out: dict[str, datetime] = {}
    for game in games:
        if game.first_pitch_utc is not None and not game.time_tbd:
            out[game.game_id] = game.first_pitch_utc
    for game in games:
        if game.time_tbd and game.game_number == 2:
            first = next((g for g in games if g.game_number == 1 and g.home_team_id == game.home_team_id
                          and g.away_team_id == game.away_team_id and g.game_id in out), None)
            if first is not None:
                out[game.game_id] = out[first.game_id] + gap
    return out


def closing_window(day: date, settings: Any) -> tuple[datetime, datetime]:
    """When the scheduled closing runs start and stop for a US date, in UTC (10:30 PM to 10:30 AM Manila)."""
    opens = datetime.combine(day, datetime.strptime(settings.pipeline.closing_from, "%H:%M").time(), tzinfo=MANILA)
    closes = datetime.combine(day + timedelta(days=1), datetime.strptime(settings.pipeline.closing_to, "%H:%M").time(),
                              tzinfo=MANILA)
    return opens.astimezone(UTC), closes.astimezone(UTC)


def outside_window(games: Sequence[SlateGame], day: date, settings: Any) -> list[str]:
    """Notes for the daily job about games whose closing wave falls outside the scheduled runs."""
    opens, closes = closing_window(day, settings)
    before = timedelta(minutes=settings.pipeline.closing_minutes_before)
    starts = first_pitches(games, timedelta(minutes=settings.pipeline.doubleheader_gap_minutes))
    notes = []
    for game in games:
        start = starts.get(game.game_id)
        if game.played and start is not None and not opens <= start - before <= closes:
            notes.append(f"{game.game_id} starts {format_manila(start)} (Manila), outside the closing runs "
                         f"({settings.pipeline.closing_from} to {settings.pipeline.closing_to}): run "
                         f"python manage.py closing by hand a few minutes before, or its closing price is missed")
    return notes


# ---------------------------------------------------------------- what the day still needs


@dataclass
class Plan:
    waves: list[Wave]  # still to take, in start order
    next_number: int  # the number the next wave taken gets
    notes: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)  # games that started with no closing price


def closed_games(session: Session, day: date) -> set[str]:
    """Games that already have a closing price for this US date."""
    rows = session.scalars(select(OddsQuote.game_id).join(OddsCall, OddsQuote.call_id == OddsCall.id)
                           .where(OddsCall.us_date == day, OddsCall.kind == CLOSING))
    return set(rows)


def essential_games(session: Session, day: date) -> set[str]:
    """Games with a pick, a price check or a lean: their closing prices measure CLV, so they come first."""
    picks = session.scalars(select(Pick.game_id).where(Pick.us_date == day, Pick.state != CANCELLED))
    leans = session.scalars(select(ShadowLean.game_id).where(ShadowLean.us_date == day))
    return set(picks) | set(leans)


def closing_plan(job: Job, day: date, now: datetime) -> Plan:
    """The waves still to take.

    Live, the games come from live.db, which the update job keeps fresh (or from MLB if the daily job
    didn't run). A replay sees them as they were known at that moment, so a game postponed later in
    the day still looks scheduled before its first pitch, and postponed after it.
    """
    settings = job.settings
    pipeline = settings.pipeline
    before = timedelta(minutes=pipeline.closing_minutes_before)
    with Session(job.dbs.live) as live:
        games = [] if job.replay else stored_slate(live, day)
        closed = closed_games(live, day)
        essential = essential_games(live, day)
        done = list(live.scalars(select(ClosingWave).where(ClosingWave.us_date == day, ClosingWave.status != PLANNED)))
        done_waves = [(json.loads(w.games), w.done_at, w.status) for w in done]
        next_number = max((w.number for w in done), default=0) + 1
    notes: list[str] = []
    if not games:
        games, _ = job.sources.slate(day, now)
        if not job.replay:
            notes.append("the daily job hasn't saved this date's games, so MLB's schedule was read instead")
    starts = first_pitches(games, timedelta(minutes=pipeline.doubleheader_gap_minutes))
    attempted = {gid for ids, _, status in done_waves if status == TAKEN for gid in ids}
    tried_last_chance = {gid for ids, done_at, status in done_waves if status == TAKEN and done_at is not None
                         for gid in ids if gid in starts and done_at >= starts[gid] - before}
    fresh, retries, missed = [], [], []
    for game in games:
        start = starts.get(game.game_id)
        if not game.played or game.game_id in closed:
            continue
        if start is None:
            notes.append(f"{game.game_id} has no start time yet")
        elif game.state != "scheduled" or start <= now:
            missed.append(game.game_id)
        elif game.game_id in tried_last_chance:
            notes.append(f"{game.game_id}: no closing odds came for it, even 5 minutes before first pitch")
        else:
            wave_game = WaveGame(game, start, game.game_id in essential)
            (retries if game.game_id in attempted else fresh).append(wave_game)
    taken = sum(1 for _, _, status in done_waves if status == TAKEN)
    slots = max(pipeline.closing_waves - taken, 0)
    waves = plan_waves(fresh, slots)
    spare = slots - len(waves)
    # A game a wave's reply left out is tried again at its own time, but only in a wave of its own, so it
    # never drags another game's closing price earlier, and only while waves are left.
    waves += plan_waves(retries, spare)
    left = (fresh if not slots else []) + (retries if not spare else [])
    # A pick's, price check's or lean's closing price is worth a wave beyond the 4 (the budget has the last word).
    waves += plan_waves([g for g in left if g.essential], len(left))
    others = [g.game.game_id for g in left if not g.essential]
    if others:
        notes.append(f"all {pipeline.closing_waves} closing waves are used, so {', '.join(others)} (no pick or "
                     "lean) get no closing price")
    return Plan(sorted(waves, key=lambda w: w.first_pitch), next_number, notes, missed)


def save_plan(session: Session, day: date, waves: Sequence[Wave], first_number: int, before: timedelta) -> None:
    session.execute(delete(ClosingWave).where(ClosingWave.us_date == day, ClosingWave.status == PLANNED))
    for number, wave in enumerate(waves, start=first_number):
        session.add(ClosingWave(us_date=day, number=number, due_at=wave.due_at(before),
                                first_pitch_utc=wave.first_pitch, last_pitch_utc=wave.last_pitch,
                                games=json.dumps(wave.game_ids()), status=PLANNED))


# ---------------------------------------------------------------- taking a wave


@dataclass
class Closing:
    """What one run of the closing job did."""

    day: date
    taken: list[str] = field(default_factory=list)  # one line per wave taken (or refused)
    notes: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    planned: int = 0  # waves still to come

    def summary(self) -> str:
        done = "; ".join(self.taken) if self.taken else "no wave due"
        return f"{self.day}: {done}; {self.planned} waves to come; {len(self.missed)} games missed so far"


def _take(job: Job, day: date, wave: Wave, number: int, now: datetime, later: int) -> str:
    """One odds call for the wave's games, and its row in closing_waves."""
    games = [g.game for g in wave.games]
    end = wave.last_pitch + timedelta(hours=1)  # a little past the last start: a game a few minutes late still counts
    with Session(job.dbs.live) as live, live.begin():
        try:
            taken = job.sources.odds(live, kind=CLOSING, day=day, now=now, games=games, start=now, end=end,
                                     essential=wave.essential, later_today=later, wave=number)
        except (FetchError, LiveOddsError, ConfigError) as err:
            status, call_id, note = FAILED, None, f"the odds call failed: {err}"
        else:
            if taken.refused:
                status, call_id, note = SKIPPED, None, taken.refused
            else:
                live.flush()
                got = {q.game_id for q in taken.reading.quotes}
                missing = [gid for gid in wave.game_ids() if gid not in got]
                status, call_id = TAKEN, taken.call.id
                note = f"No odds for {', '.join(missing)}" if missing else None
        live.add(ClosingWave(us_date=day, number=number, due_at=wave.due_at(_before(job)),
                             first_pitch_utc=wave.first_pitch, last_pitch_utc=wave.last_pitch,
                             games=json.dumps(wave.game_ids()), status=status, call_id=call_id, done_at=now,
                             note=note))
    text = f"wave {number} {status} at {format_manila(now)} for {_games(len(games))}"
    return text + (f" ({note})" if note else "")


def _games(n: int) -> str:
    return f"{n} game" if n == 1 else f"{n} games"


def _before(job: Job) -> timedelta:
    return timedelta(minutes=job.settings.pipeline.closing_minutes_before)


def take_due(job: Job, day: date, now: datetime) -> tuple[list[str], Plan, list[Wave]]:
    """Take every wave due by now, in one call, and save the plan for the rest."""
    plan = closing_plan(job, day, now)
    before = _before(job)
    due = [w for w in plan.waves if w.due_at(before) <= now]
    rest = [w for w in plan.waves if w.due_at(before) > now]
    lines, number = [], plan.next_number
    if due:
        with Session(job.dbs.live) as live, live.begin():  # the old plan goes first: the wave taken takes its number
            live.execute(delete(ClosingWave).where(ClosingWave.us_date == day, ClosingWave.status == PLANNED))
        lines.append(_take(job, day, Wave([g for w in due for g in w.games]), number, now, later=len(rest)))
        number += 1
    with Session(job.dbs.live) as live, live.begin():
        save_plan(live, day, rest, number, before)
    return lines, plan, rest


def run_closing(job: Job, day: date, now: datetime, wait: Callable[[float], Any] = time.sleep,
                clock: Callable[[], datetime] = now_utc) -> Closing:
    """One run: take what's due, then wait for a wave due before the next run (live) or play the day (replay)."""
    if job.replay:
        return replay_closing(job, day)
    result = Closing(day)
    lines, plan, rest = take_due(job, day, now)
    result.taken += lines
    result.notes += plan.notes
    every = timedelta(minutes=job.settings.pipeline.closing_every_minutes)
    if rest and rest[0].due_at(_before(job)) <= now + every - timedelta(minutes=1):
        # Due before the next run: wait here, so the prices are 5 minutes before first pitch, not 20.
        # A minute's margin keeps this run from overlapping the next one.
        wait(max((rest[0].due_at(_before(job)) - now).total_seconds(), 0.0))
        lines, plan, rest = take_due(job, day, clock())
        result.taken += lines
        result.notes += [n for n in plan.notes if n not in result.notes]
    result.missed, result.planned = plan.missed, len(rest)
    return result


def replay_closing(job: Job, day: date) -> Closing:
    """A past day's waves, each taken at its due time from the stored closing odds."""
    result = Closing(day)
    now = prediction_moment(day)
    for _ in range(50):  # far more waves than a day can have: a guard against a loop
        plan = closing_plan(job, day, now)
        if not plan.waves:
            break
        now = max(now, plan.waves[0].due_at(_before(job)))
        lines, plan, _ = take_due(job, day, now)
        result.taken += lines
        result.notes += [n for n in plan.notes if n not in result.notes]
        now += timedelta(seconds=1)
    end_plan = closing_plan(job, day, datetime.combine(day + timedelta(days=2), datetime.min.time(), tzinfo=UTC))
    result.missed = end_plan.missed
    result.notes += [n for n in end_plan.notes if n not in result.notes]
    return result


# ---------------------------------------------------------------- the report


def render_closing(job: Job, day: date, result: Closing) -> str:
    lines = [f"Closing odds for US date {day:%a %d %b %Y}"]
    with Session(job.dbs.live) as live:
        waves = list(live.scalars(select(ClosingWave).where(ClosingWave.us_date == day)
                                  .order_by(ClosingWave.number)))
        calls = {c.id: c for c in live.scalars(select(OddsCall).where(OddsCall.us_date == day,
                                                                      OddsCall.kind == CLOSING))}
        budget = None if job.replay else load_budget(live, job.settings, now_utc().date())
        for wave in waves:
            count = len(json.loads(wave.games))
            if wave.status == PLANNED:
                lines.append(f"Wave {wave.number}: planned for {format_manila(wave.due_at)} (Manila), {_games(count)}")
            else:
                call = calls.get(wave.call_id) if wave.call_id is not None else None
                spent = "" if call is None else (", stored odds" if call.source == STORED else f", {call.cost} credits")
                lines.append(f"Wave {wave.number}: {wave.status} at {format_manila(wave.done_at)} (Manila), "
                             f"{_games(count)}{spent}" + (f". {wave.note}" if wave.note else ""))
    if not waves:
        lines.append("No waves yet.")
    lines.append(f"Missed so far: {', '.join(result.missed) if result.missed else 'none'}")
    if budget is not None:
        lines.append(f"Odds credits: {budget.describe()}")
    if result.notes:
        lines.append("Notes:")
        lines += [f"- {note}" for note in result.notes]
    return "\n".join(lines)
