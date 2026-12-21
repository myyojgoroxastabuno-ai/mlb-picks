"""Small made-up games for the feature tests: no database needed.

Teams are 1 (away by default) and 2 (home); pitchers are numbered 101, 102, ... in the
tests. Every count has an ordinary default, so a test only spells out what it checks.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from src.features.timeline import GameInfo, GameResult, PitcherLine, TeamLine


def info(game_id: str, day: date, away: int = 1, home: int = 2, away_sp: int | None = None,
         home_sp: int | None = None, **changes: Any) -> GameInfo:
    values: dict[str, Any] = dict(
        game_id=game_id, season=day.year, us_date=day, game_number=0, game_type="R", away_team_id=away,
        home_team_id=home, venue_id=10, neutral_site=False,
        first_pitch_utc=datetime(day.year, day.month, day.day, 23, 5, tzinfo=UTC),
        day_night="night", scheduled_innings=9, uses_dh=True, extra_runner_rule=False, away_starter_id=away_sp,
        home_starter_id=home_sp,
    )
    values.update(changes)
    return GameInfo(**values)


def pline(player_id: int, team_id: int, seq: int = 1, outs: int = 18, bf: int = 25, h: int = 5, hr: int = 1,
          r: int = 2, bb: int = 2, hbp: int = 0, k: int = 6) -> PitcherLine:
    return PitcherLine(player_id, team_id, seq, outs, bf, h, hr, r, bb, hbp, k)


def tline(team_id: int, runs: int, won: bool | None, **changes: Any) -> TeamLine:
    values: dict[str, Any] = dict(team_id=team_id, runs=runs, won=won, pa=38, ab=34, h=9, doubles=2, triples=0,
                                  hr=1, bb=3, ibb=0, hbp=0, sf=1, k=8)
    values.update(changes)
    return TeamLine(**values)


def result(game: GameInfo, away_runs: int, home_runs: int, pitchers: tuple[PitcherLine, ...] = (),
           known_on: date | None = None, away_batting: dict[str, Any] | None = None,
           home_batting: dict[str, Any] | None = None) -> GameResult:
    """A finished game. With no pitchers given, each starter (if any) pitched 6 innings and a reliever 3."""
    tie = away_runs == home_runs
    away = tline(game.away_team_id, away_runs, None if tie else away_runs > home_runs, **(away_batting or {}))
    home = tline(game.home_team_id, home_runs, None if tie else home_runs > away_runs, **(home_batting or {}))
    if not pitchers:
        lines = []
        for side, team in (("away", game.away_team_id), ("home", game.home_team_id)):
            starter = game.starter(side)
            if starter is not None:
                lines.append(pline(starter, team, 1))
                lines.append(pline(900 + team, team, 2, outs=9, bf=13, h=3, hr=0, r=1, bb=1, k=3))
        pitchers = tuple(lines)
    return GameResult(game, known_on or game.us_date, away, home, pitchers)
