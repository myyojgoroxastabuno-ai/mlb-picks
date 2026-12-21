"""The engine behind every feature: it walks through the US dates in order and keeps the future out.

How it keeps the Prediction contract:

- each feature group (starters, bullpens, team form, ...) keeps its own running memory of
  finished games, and makes a game's numbers only from that memory;
- on each US date, every game of that date gets its numbers first. Only then are the games
  finished on that date added to the memory: a game on its own date, a suspended game on
  the day it ended. So a game sees exactly the games finished on earlier US dates, and game
  2 of a doubleheader never sees game 1;
- training, the leakage test, `--date` replays and the live picks all go through `walk`, so
  they all see the same past.

A game's starting pitchers are part of what's known before it starts: in history they are
the actual starters (the Prediction contract allows that), in live picks the probable ones.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from src.data.tables import Game, PitchingLine, Player, TeamGame, Venue, Weather

SIDES = ("away", "home")
Values = dict[str, float | None]


@dataclass(frozen=True, slots=True)
class GameInfo:
    """What is known about a game before it starts: the thing a prediction is made for."""

    game_id: str
    season: int
    us_date: date
    game_number: int  # 0 single game; 1 or 2 in a doubleheader
    game_type: str  # R regular season; F, D, L, W postseason rounds
    away_team_id: int
    home_team_id: int
    venue_id: int | None
    neutral_site: bool  # away from the home team's usual parks that season
    first_pitch_utc: datetime | None
    day_night: str | None
    scheduled_innings: int
    uses_dh: bool
    extra_runner_rule: bool
    away_starter_id: int | None
    home_starter_id: int | None

    def team(self, side: str) -> int:
        return self.away_team_id if side == "away" else self.home_team_id

    def opponent(self, side: str) -> int:
        return self.home_team_id if side == "away" else self.away_team_id

    def starter(self, side: str) -> int | None:
        return self.away_starter_id if side == "away" else self.home_starter_id


@dataclass(frozen=True, slots=True)
class PitcherLine:
    """One pitcher's line in a finished game. Counts a source didn't give are 0."""

    player_id: int
    team_id: int
    seq: int  # 1 = the starting pitcher
    outs: int
    bf: int  # batters faced
    h: int
    hr: int
    r: int
    bb: int
    hbp: int
    k: int


@dataclass(frozen=True, slots=True)
class TeamLine:
    """One team's batting totals and result in a finished game. Counts a source didn't give are 0."""

    team_id: int
    runs: int
    won: bool | None  # empty for a tie
    pa: int
    ab: int
    h: int
    doubles: int
    triples: int
    hr: int
    bb: int
    ibb: int
    hbp: int
    sf: int
    k: int


@dataclass(frozen=True, slots=True)
class GameResult:
    """A finished game: its info, the day it ended, and what happened."""

    info: GameInfo
    known_on: date  # the US date it finished: its own date, or the day a suspended game ended
    away: TeamLine
    home: TeamLine
    pitchers: tuple[PitcherLine, ...]

    def line(self, side: str) -> TeamLine:
        return self.away if side == "away" else self.home

    def opponent_line(self, side: str) -> TeamLine:
        return self.home if side == "away" else self.away

    def pitched_on(self, line: PitcherLine) -> date:
        """The day a pitcher's work counts on: the starter on the game's own date; relievers on the day it
        ended, because the innings after a suspension (relief innings, mostly) are played that day."""
        return self.info.us_date if line.seq == 1 else self.known_on


@dataclass(frozen=True, slots=True)
class VenueInfo:
    venue_id: int
    elevation_ft: int | None
    roof: str | None  # open, retractable or dome
    time_zone: str | None


@dataclass(frozen=True, slots=True)
class WeatherInfo:
    roof: str  # open, closed or unknown
    temperature_c: float | None
    wind_out_kmh: float | None
    precip_mm: float | None


@dataclass
class Lookups:
    """Facts known in advance that don't change with results: how pitchers throw, ballparks, forecasts."""

    throws: dict[int, str] = field(default_factory=dict)  # player ID -> L or R
    venues: dict[int, VenueInfo] = field(default_factory=dict)
    weather: dict[str, WeatherInfo] = field(default_factory=dict)  # game ID -> its day-ahead forecast

    def hand(self, player_id: int | None) -> str | None:
        """L or R; a pitcher listed as throwing with both hands counts as R, the usual case."""
        if player_id is None:
            return None
        hand = self.throws.get(player_id)
        return None if hand is None else ("L" if hand == "L" else "R")


class Group(Protocol):
    """One group of features, such as the starters or the bullpens."""

    def values(self, game: GameInfo) -> Values:
        """This game's numbers, from what the group has seen so far."""
        ...

    def add(self, result: GameResult) -> None:
        """Remember a finished game. Called only after every game of its US date has its numbers."""
        ...


def walk(results: Iterable[GameResult], targets: Iterable[GameInfo], groups: Sequence[Group],
         until: date | None = None) -> Iterator[tuple[GameInfo, Values]]:
    """Each target game with its numbers, in date order, each made only from games finished on earlier dates.

    results: every finished game the groups may learn from; targets: the games to make numbers
    for. until: stop after this US date (a `--date` replay, or today's live picks).
    """
    reveal: dict[date, list[GameResult]] = defaultdict(list)
    for result in results:
        reveal[result.known_on].append(result)
    by_day: dict[date, list[GameInfo]] = defaultdict(list)
    for game in targets:
        by_day[game.us_date].append(game)
    for day in sorted(set(reveal) | set(by_day)):
        if until is not None and day > until:
            break
        for game in sorted(by_day.get(day, []), key=_order):
            values: Values = {}
            for group in groups:
                values.update(group.values(game))
            yield game, values
        for result in sorted(reveal.get(day, []), key=lambda r: _order(r.info)):
            for group in groups:
                group.add(result)


def _order(game: GameInfo) -> tuple[date, int, str]:
    return game.us_date, game.game_number, game.game_id


# ---------------------------------------------------------------- reading the history database


def load_history(engine: Engine, seasons: tuple[int, int] | None = None) -> tuple[list[GameResult], Lookups]:
    """Every stored game as a finished game, plus the lookups. seasons=(first, last) limits the games."""
    with Session(engine) as session:
        query = select(Game)
        if seasons is not None:
            query = query.where(Game.season.between(*seasons))
        games = list(session.scalars(query.order_by(Game.us_date, Game.game_number, Game.game_id)))
        wanted = {g.game_id for g in games}
        teams: dict[tuple[str, int], TeamLine] = {}
        for row in session.scalars(select(TeamGame)):
            if row.game_id in wanted:
                teams[(row.game_id, row.team_id)] = _team_line(row)
        pitchers: dict[str, list[PitcherLine]] = defaultdict(list)
        for row in session.scalars(select(PitchingLine).order_by(PitchingLine.game_id, PitchingLine.seq)):
            if row.game_id in wanted:
                pitchers[row.game_id].append(_pitcher_line(row))
        lookups = load_lookups(session)
    results = []
    for game in games:
        info = game_info(game)
        away = teams.get((game.game_id, game.away_team_id)) or _bare_team_line(game.away_team_id, game.away_runs,
                                                                               game.home_runs)
        home = teams.get((game.game_id, game.home_team_id)) or _bare_team_line(game.home_team_id, game.home_runs,
                                                                               game.away_runs)
        results.append(GameResult(info, game.completed_us_date or game.us_date, away, home,
                                  tuple(pitchers.get(game.game_id, ()))))
    return results, lookups


def load_lookups(session: Session) -> Lookups:
    lookups = Lookups()
    for player_id, throws in session.execute(select(Player.player_id, Player.throws)):
        if throws:
            lookups.throws[player_id] = throws
    for venue in session.scalars(select(Venue)):
        lookups.venues[venue.venue_id] = VenueInfo(venue.venue_id, venue.elevation_ft, venue.roof, venue.time_zone)
    for row in session.scalars(select(Weather)):
        lookups.weather[row.game_id] = WeatherInfo(row.roof, row.temperature_c, row.wind_out_kmh, row.precip_mm)
    return lookups


def game_info(game: Game) -> GameInfo:
    return GameInfo(
        game_id=game.game_id, season=game.season, us_date=game.us_date, game_number=game.game_number,
        game_type=game.game_type, away_team_id=game.away_team_id, home_team_id=game.home_team_id,
        venue_id=game.venue_id, neutral_site=bool(game.neutral_site), first_pitch_utc=game.first_pitch_utc,
        day_night=game.day_night, scheduled_innings=game.scheduled_innings, uses_dh=game.uses_dh,
        extra_runner_rule=game.extra_runner_rule, away_starter_id=game.away_starter_id,
        home_starter_id=game.home_starter_id,
    )


def _n(value: int | None) -> int:
    return value or 0


def _team_line(row: TeamGame) -> TeamLine:
    return TeamLine(team_id=row.team_id, runs=row.runs, won=row.won, pa=_n(row.b_pa), ab=_n(row.b_ab), h=_n(row.b_h),
                    doubles=_n(row.b_doubles), triples=_n(row.b_triples), hr=_n(row.b_hr), bb=_n(row.b_bb),
                    ibb=_n(row.b_ibb), hbp=_n(row.b_hbp), sf=_n(row.b_sf), k=_n(row.b_k))


def _bare_team_line(team_id: int, runs: int, against: int) -> TeamLine:
    """A team without stored batting totals (shouldn't happen): its runs and result only."""
    won = None if runs == against else runs > against
    return TeamLine(team_id, runs, won, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)


def _pitcher_line(row: PitchingLine) -> PitcherLine:
    return PitcherLine(player_id=row.player_id, team_id=row.team_id, seq=row.seq, outs=_n(row.outs), bf=_n(row.bf),
                       h=_n(row.h), hr=_n(row.hr), r=_n(row.r), bb=_n(row.bb), hbp=_n(row.hbp), k=_n(row.k))
