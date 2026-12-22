"""Today's games and their probable starting pitchers, from MLB's schedule, in our terms.

The daily job asks MLB's schedule for one US date with the announced starters
(hydrate=probablePitcher) and turns each game into a SlateGame: our game ID (like
NYA202704010, the same form Retrosheet uses), first pitch, ballpark, state and the two
probable starters. The update job asks again every hour and compares: a new starter, a
postponement or a cancellation is a Change, which re-checks the picks on that game.

Rules from the Prediction contract:

- live picks use the probable starters, and a game whose starter is still TBD (to be
  decided) gets no pick that day;
- a resumed game (the end of a game suspended on an earlier day) isn't a new game, so it
  never gets a pick;
- whether a game is at a neutral site comes from the season's schedule, which is known in
  advance: a park where the home team plays most of its home games (or at least
  data_checks.neutral_site_max_games of them) is one of its home parks, as for history.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.data.mlb_api import ScheduledGame
from src.data.parks import home_parks
from src.data.tables import Team
from src.data.teams import TeamCodes
from src.features.timeline import GameInfo
from src.pipeline.tables import LiveGame

SIDES = ("away", "home")
NOT_PLAYED = ("postponed", "cancelled")
UNIVERSAL_DH_FROM = 2022  # every game has a designated hitter from 2022 (and in 2020)
LATEST = datetime(2100, 1, 1, tzinfo=UTC)  # sorts a game with no first-pitch time last


@dataclass(frozen=True)
class SlateGame:
    """One game of the day, as MLB lists it now."""

    game_id: str
    game_pk: int
    season: int
    us_date: date
    game_number: int  # 0 single game; 1 or 2 in a doubleheader
    game_type: str
    away_team_id: int
    home_team_id: int
    venue_id: int | None
    neutral_site: bool
    first_pitch_utc: datetime | None
    time_tbd: bool
    day_night: str | None
    scheduled_innings: int
    state: str  # scheduled, live, final, postponed, cancelled or suspended
    status: str
    away_probable_id: int | None
    home_probable_id: int | None
    away_probable_name: str | None = None
    home_probable_name: str | None = None
    away_score: int | None = None
    home_score: int | None = None
    innings: int | None = None

    def starter(self, side: str) -> int | None:
        return self.away_probable_id if side == "away" else self.home_probable_id

    def starter_name(self, side: str) -> str | None:
        return self.away_probable_name if side == "away" else self.home_probable_name

    @property
    def starters_known(self) -> bool:
        return self.away_probable_id is not None and self.home_probable_id is not None

    @property
    def played(self) -> bool:
        return self.state not in NOT_PLAYED

    def info(self, home_league: str | None = None) -> GameInfo:
        """What the feature walk needs: the game as known before it starts, with the probable starters."""
        return GameInfo(
            game_id=self.game_id, season=self.season, us_date=self.us_date, game_number=self.game_number,
            game_type=self.game_type, away_team_id=self.away_team_id, home_team_id=self.home_team_id,
            venue_id=self.venue_id, neutral_site=self.neutral_site, first_pitch_utc=self.first_pitch_utc,
            day_night=self.day_night, scheduled_innings=self.scheduled_innings,
            uses_dh=uses_dh(self.season, home_league), extra_runner_rule=self.season >= 2020 and self.game_type == "R",
            away_starter_id=self.away_probable_id, home_starter_id=self.home_probable_id,
        )


def uses_dh(season: int, home_league: str | None) -> bool:
    """A designated hitter: every game from 2022 and in 2020; before that only in American League parks."""
    return season >= UNIVERSAL_DH_FROM or season == 2020 or home_league == "AL"


# ---------------------------------------------------------------- MLB's schedule into our games


@dataclass(frozen=True)
class SeasonTeams:
    """Each team's Retrosheet code and league in a season, from data/mlb.db (the latest season if it's new)."""

    codes: dict[int, str]
    leagues: dict[int, str]
    names: dict[int, str]


def season_teams(session: Session, season: int) -> SeasonTeams:
    """The teams table's rows for a season, or for the latest stored season before it (a new season)."""
    stored = sorted(s for (s,) in session.execute(select(Team.season).distinct()) if s <= season)
    if not stored:
        return SeasonTeams({}, {}, {})
    rows = session.scalars(select(Team).where(Team.season == stored[-1])).all()
    return SeasonTeams({r.team_id: r.retro_code for r in rows}, {r.team_id: r.league for r in rows},
                       {r.team_id: r.name for r in rows})


def schedule_homes(entries: Iterable[ScheduledGame], min_games: int) -> dict[tuple[int, int], set[Any]]:
    """Each team's home parks in each season, from MLB's schedule (known in advance)."""
    rows = [{"season": e.season, "home_team_id": e.home_team_id, "venue_id": e.venue_id, "retro_park_id": None}
            for e in entries if e.state not in NOT_PLAYED and e.venue_id is not None]
    return home_parks(rows, min_games) if rows else {}


def slate_from_schedule(entries: Iterable[ScheduledGame], day: date, teams: TeamCodes, seen: SeasonTeams,
                        homes: Mapping[tuple[int, int], set[Any]]) -> tuple[list[SlateGame], list[str]]:
    """The games of one US date in our terms, and notes on any listing left out."""
    notes: list[str] = []
    out: dict[str, SlateGame] = {}
    for entry in entries:
        if (entry.listed_on or entry.us_date) != day:
            continue
        if entry.started_on is not None or entry.us_date < day:
            notes.append(f"game {entry.game_pk}: the end of a game suspended on {entry.started_on or entry.us_date}, "
                         "so no pick")
            continue
        # A postponed game stays on the day it was listed: MLB may already give the make-up day as its
        # official date, but it's the same game the 3 PM job saw, so it keeps that day's game ID.
        home_code = teams.code_for(entry.home_team_id, entry.season, dict(seen.codes))
        game_id = f"{home_code}{day:%Y%m%d}{entry.game_number}"
        parks = homes.get((entry.season, entry.home_team_id))
        game = SlateGame(
            game_id=game_id, game_pk=entry.game_pk, season=entry.season, us_date=day,
            game_number=entry.game_number, game_type=entry.game_type, away_team_id=entry.away_team_id,
            home_team_id=entry.home_team_id, venue_id=entry.venue_id,
            neutral_site=bool(parks) and entry.venue_id is not None and entry.venue_id not in parks,
            first_pitch_utc=entry.first_pitch_utc, time_tbd=entry.time_tbd, day_night=entry.day_night,
            scheduled_innings=entry.scheduled_innings, state=entry.state, status=entry.status[:40],
            away_probable_id=entry.away_probable_id, home_probable_id=entry.home_probable_id,
            away_probable_name=entry.away_probable_name, home_probable_name=entry.home_probable_name,
            away_score=entry.away_score, home_score=entry.home_score,
        )
        if game_id in out:
            notes.append(f"{game_id}: MLB lists it twice (games {out[game_id].game_pk} and {entry.game_pk}); "
                         "the first is kept")
            continue
        out[game_id] = game
    return sorted(out.values(), key=lambda g: (g.first_pitch_utc or LATEST, g.game_id)), notes


# ---------------------------------------------------------------- what changed since the last look


@dataclass(frozen=True)
class Change:
    """Something about a game that changed since the jobs last looked."""

    game_id: str
    kind: str  # starter, postponed, cancelled, suspended or time
    side: str | None = None  # away or home, for a starter
    before: Any = None
    after: Any = None


def changes_between(old: SlateGame, new: SlateGame) -> list[Change]:
    out = []
    for side in SIDES:
        if old.starter(side) != new.starter(side):
            out.append(Change(new.game_id, "starter", side, old.starter_name(side) or old.starter(side),
                              new.starter_name(side) or new.starter(side)))
    if new.state != old.state and new.state in ("postponed", "cancelled", "suspended"):
        out.append(Change(new.game_id, new.state, None, old.status, new.status))
    if new.first_pitch_utc != old.first_pitch_utc and new.played:
        out.append(Change(new.game_id, "time", None, old.first_pitch_utc, new.first_pitch_utc))
    return out


_COLUMNS = [f.name for f in fields(SlateGame)]


def _from_row(row: LiveGame) -> SlateGame:
    return SlateGame(**{name: getattr(row, name) for name in _COLUMNS})


def stored_slate(session: Session, day: date) -> list[SlateGame]:
    rows = session.scalars(select(LiveGame).where(LiveGame.us_date == day).order_by(LiveGame.first_pitch_utc,
                                                                                    LiveGame.game_id))
    return [_from_row(r) for r in rows]


def save_slate(session: Session, games: Sequence[SlateGame], now: datetime) -> list[Change]:
    """Store the games as MLB lists them now, and return what changed since the last look."""
    changes: list[Change] = []
    for game in games:
        row = session.get(LiveGame, game.game_id)
        if row is None:
            session.add(LiveGame(**{name: getattr(game, name) for name in _COLUMNS}, first_seen_at=now,
                                 updated_at=now))
            continue
        changes += changes_between(_from_row(row), game)
        for name in _COLUMNS:
            value = getattr(game, name)
            if name == "innings" and value is None:
                continue  # MLB's schedule doesn't carry innings; the results job fills them
            setattr(row, name, value)
        row.updated_at = now
    return changes


def with_result(game: SlateGame, away_score: int | None, home_score: int | None, innings: int | None,
                state: str = "final") -> SlateGame:
    return replace(game, away_score=away_score, home_score=home_score, innings=innings, state=state)
