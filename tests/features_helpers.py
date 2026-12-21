"""Small made-up games for the feature tests: no database needed.

Teams are 1 (away by default) and 2 (home); pitchers are numbered 101, 102, ... in the
tests. Every count has an ordinary default, so a test only spells out what it checks.
"""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, timedelta
from typing import Any

from src.features.timeline import GameInfo, GameResult, Lookups, PitcherLine, TeamLine, VenueInfo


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


def fake_season(seed: int = 7, start: date = date(2024, 4, 1), days: int = 45,
                teams: int = 6) -> tuple[list[GameResult], Lookups]:
    """A made-up stretch of games with doubleheaders and a suspended game, plus its lookups.

    Each team has a 5-man rotation (pitchers team*100 + 1..5) and relievers (team*100 + 11..18);
    every team plays every day, and on day 10 the first pairing plays a doubleheader.
    """
    rng = random.Random(seed)
    lookups = Lookups(
        throws={team * 100 + n: ("L" if n % 2 else "R") for team in range(1, teams + 1) for n in range(1, 19)},
        venues={team: VenueInfo(team, 100 * team, "dome" if team == 3 else "open",
                                ("America/New_York", "America/Chicago", "America/Los_Angeles")[team % 3])
                for team in range(1, teams + 1)},
    )
    results: list[GameResult] = []
    turn = dict.fromkeys(range(1, teams + 1), 0)

    def starter(team: int) -> int:
        turn[team] += 1
        return team * 100 + 1 + turn[team] % 5

    def lines(team: int, sp: int, runs_allowed: int) -> list[PitcherLine]:
        outs = rng.randint(9, 21)
        out = [pline(sp, team, 1, outs=outs, bf=outs + rng.randint(4, 10), h=rng.randint(2, 9), hr=rng.randint(0, 3),
                     r=min(runs_allowed, rng.randint(0, 6)), bb=rng.randint(0, 4), k=rng.randint(2, 11))]
        for seq, pid in enumerate(rng.sample(range(team * 100 + 11, team * 100 + 19), rng.randint(1, 4)), start=2):
            out.append(pline(pid, team, seq, outs=rng.randint(1, 6), bf=rng.randint(2, 9), h=rng.randint(0, 3),
                             hr=rng.randint(0, 1), r=rng.randint(0, 2), bb=rng.randint(0, 2), k=rng.randint(0, 3)))
        return out

    for d in range(days):
        day = start + timedelta(days=d)
        order = list(range(1, teams + 1))
        rng.shuffle(order)
        pairs = [(order[i], order[i + 1]) for i in range(0, teams, 2)]
        for p, (away, home) in enumerate(pairs):
            numbers = (1, 2) if d == 10 and p == 0 else (0,)
            for number in numbers:
                away_sp, home_sp = starter(away), starter(home)
                game = info(f"G{d:03d}{p}{number}", day, away=away, home=home, away_sp=away_sp, home_sp=home_sp,
                            venue_id=home, game_number=number, day_night=rng.choice(("day", "night")))
                away_runs, home_runs = rng.randint(0, 11), rng.randint(0, 11)
                if away_runs == home_runs:
                    home_runs += 1
                known = day + timedelta(days=2) if (d, p) == (20, 1) else day  # one game suspended for 2 days
                batting = {"away_batting": _batting(rng), "home_batting": _batting(rng)}
                results.append(result(game, away_runs, home_runs,
                                      tuple(lines(away, away_sp, home_runs) + lines(home, home_sp, away_runs)),
                                      known_on=known, **batting))
    return results, lookups


def _batting(rng: random.Random) -> dict[str, Any]:
    ab = rng.randint(28, 40)
    h = rng.randint(4, 14)
    return dict(pa=ab + 5, ab=ab, h=h, doubles=rng.randint(0, 3), triples=rng.randint(0, 1), hr=rng.randint(0, 3),
                bb=rng.randint(0, 6), ibb=0, hbp=rng.randint(0, 1), sf=rng.randint(0, 1), k=rng.randint(4, 14))
