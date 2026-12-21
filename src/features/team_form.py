"""Team form: Elo ratings, run difference, home and road records, rest, travel and the Pythagorean win rate.

- Elo: every team starts at 1500 in 2015. After each game the winner takes points from the
  loser: more for an upset, more for a big win (margin of victory, damped when the
  favorite wins, so good teams' ratings don't run away). The home team gets a head start
  (setting features.elo.home_field), except at a neutral site. Between seasons each rating
  moves a third of the way back to 1500.
- Run difference per game over the last 10 and 30 games of this season, the team's record
  this season on the same side as today (home or road), and its Pythagorean win rate (from
  runs scored and allowed). Each is shrunk toward last season's, counted at half strength
  (setting features.shrink.last_season_carry), so 2 games don't count like 30.
- Rest: days since the team's last game. Travel: time zones crossed since its last game
  (positive when it moved east), counted only when that game was in the last 3 days.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.features.shrink import League, blend
from src.features.spec import Feature
from src.features.timeline import SIDES, GameInfo, GameResult, Lookups, Values

KNOWN = "It only uses games finished on earlier US dates."
PYTHAGORAS_EXPONENT = 1.83  # runs scored^1.83 / (scored^1.83 + allowed^1.83) fits baseball best
JET_LAG_DAYS = 3  # time zones crossed count only if the team's last game was this recent

FEATURES = [
    Feature("{side}_elo", "The team's Elo rating before the game (1500 is average), with margin of victory, "
            "carried over between seasons at two thirds.", KNOWN, "{team}'s Elo rating is {value}", "rating"),
    Feature("elo_home_win_prob", "The home team's chance to win from the two Elo ratings plus home field (none at a "
            "neutral site).", KNOWN, "Elo gives the home team a {value} chance", "share"),
    Feature("{side}_run_diff_l10", "The team's run difference per game over its last 10 games this season, shrunk "
            "toward half of last season's.", KNOWN,
            "{team} has outscored opponents by {value} runs a game over its last 10", "number"),
    Feature("{side}_run_diff_l30", "The team's run difference per game over its last 30 games this season, shrunk "
            "the same way.", KNOWN, "{team} has outscored opponents by {value} runs a game over its last 30",
            "number"),
    Feature("{side}_split_win_pct", "The team's win rate this season on today's side: at home for the home team, on "
            "the road for the away team; shrunk toward half of last season's.", KNOWN,
            "{team} wins {value} of its games on this side (home or road) this season", "share"),
    Feature("{side}_rest_days", "Days since the team's last game, at most 5.", KNOWN,
            "{team} has had {value} days since its last game", "days"),
    Feature("{side}_tz_shift", "Time zones crossed since the team's last game (positive when it moved east), if that "
            "game was in the last 3 days.", "The schedule and ballparks are known in advance.",
            "{team} crossed {value} of time zones since its last game", "hours"),
    Feature("{side}_pythag", "The team's Pythagorean win rate this season (from runs scored and allowed), shrunk "
            "toward last season's.", KNOWN, "{team}'s runs scored and allowed are worth a {value} win rate",
            "share"),
]


@dataclass(frozen=True, slots=True)
class Played:
    day: date
    scored: int
    allowed: int
    won: bool | None
    side: str


def elo_chance(home: float, away: float, home_field: float) -> float:
    """The home team's chance to win from two Elo ratings."""
    return 1 / (1 + 10 ** (-(home + home_field - away) / 400))


def mov_multiplier(margin: int, winner_edge: float) -> float:
    """How much a win of this margin counts: log of the margin, a little less when the winner was the favorite.

    winner_edge is the winner's Elo advantage before the game (home field included)."""
    return math.log(abs(margin) + 1) * 2.2 / (winner_edge * 0.001 + 2.2)


@lru_cache(maxsize=4096)
def utc_offset_hours(zone: str | None, day: date) -> float | None:
    """A time zone's offset from UTC on a day, in hours: New York in summer is -4."""
    if not zone:
        return None
    try:
        offset = ZoneInfo(zone).utcoffset(datetime(day.year, day.month, day.day, 12))
    except (ZoneInfoNotFoundError, ValueError):
        return None
    return None if offset is None else offset.total_seconds() / 3600


class TeamForm:
    """The team-form feature group."""

    def __init__(self, settings: Any, lookups: Lookups, league: League) -> None:
        f = settings.features
        self.lookups, self.league = lookups, league
        self.k_elo, self.home_field = f.elo.k, f.elo.home_field
        self.season_carry, self.mov = f.elo.season_carry, f.elo.margin_of_victory
        self.windows = f.run_diff_games
        self.k = f.shrink.team_games
        self.carry = f.shrink.last_season_carry
        self.max_rest = f.max_team_rest_days
        self.ratings: dict[int, tuple[float, int]] = {}  # team -> (rating, the season it belongs to)
        self.played: dict[tuple[int, int], list[Played]] = defaultdict(list)  # (team, season)
        self.last_game: dict[int, tuple[date, int | None]] = {}  # team -> (day, venue)

    def rating(self, team: int, season: int) -> float:
        value, of = self.ratings.get(team, (1500.0, season))
        if of < season:
            value = 1500 + (self.season_carry ** (season - of)) * (value - 1500)
        return value

    def values(self, game: GameInfo) -> Values:
        out: Values = {}
        away, home = self.rating(game.away_team_id, game.season), self.rating(game.home_team_id, game.season)
        out["away_elo"], out["home_elo"] = away, home
        out["elo_home_win_prob"] = elo_chance(home, away, 0.0 if game.neutral_site else self.home_field)
        for side in SIDES:
            out.update(self.team(game, side))
        return out

    def team(self, game: GameInfo, side: str) -> Values:
        team, season, day = game.team(side), game.season, game.us_date
        this, last = self.played.get((team, season), []), self.played.get((team, season - 1), [])
        out: Values = {}
        last_diff = (sum(g.scored - g.allowed for g in last) / len(last)) if last else 0.0
        for n in self.windows:
            recent = this[-n:]
            mean = sum(g.scored - g.allowed for g in recent) / len(recent) if recent else None
            out[f"{side}_run_diff_l{n}"] = blend(mean, len(recent), self.carry * last_diff, self.k)
        out[f"{side}_split_win_pct"] = self._split(this, last, side)
        league_now, league_last = self.league.runs_per_game(season), self.league.runs_per_game(season - 1)
        scored = self._per_game(this, last, "scored", league_now, league_last)
        allowed = self._per_game(this, last, "allowed", league_now, league_last)
        out[f"{side}_pythag"] = scored ** PYTHAGORAS_EXPONENT / (scored ** PYTHAGORAS_EXPONENT
                                                                 + allowed ** PYTHAGORAS_EXPONENT)
        previous = self.last_game.get(team)
        if previous is None:
            out[f"{side}_rest_days"] = None
            out[f"{side}_tz_shift"] = None
        else:
            gap = (day - previous[0]).days
            out[f"{side}_rest_days"] = float(min(gap, self.max_rest))
            out[f"{side}_tz_shift"] = self._shift(previous[1], game.venue_id, day) if gap <= JET_LAG_DAYS else 0.0
        return out

    def _split(self, this: list[Played], last: list[Played], side: str) -> float:
        def rate(games: list[Played]) -> tuple[float | None, int]:
            decided = [g for g in games if g.side == side and g.won is not None]
            return (sum(g.won for g in decided) / len(decided) if decided else None), len(decided)

        last_rate, _ = rate(last)
        prior = 0.5 + self.carry * ((last_rate if last_rate is not None else 0.5) - 0.5)
        this_rate, n = rate(this)
        return blend(this_rate, n, prior, self.k)

    def _per_game(self, this: list[Played], last: list[Played], what: str, league_now: float,
                  league_last: float) -> float:
        last_rate = sum(getattr(g, what) for g in last) / len(last) if last else league_last
        prior = league_now + self.carry * (last_rate - league_last)
        this_rate = sum(getattr(g, what) for g in this) / len(this) if this else None
        return max(blend(this_rate, len(this), prior, self.k), 0.1)

    def _shift(self, from_venue: int | None, to_venue: int | None, day: date) -> float | None:
        zones = []
        for venue_id in (from_venue, to_venue):
            venue = self.lookups.venues.get(venue_id) if venue_id is not None else None
            zones.append(utc_offset_hours(venue.time_zone if venue else None, day))
        if zones[0] is None or zones[1] is None:
            return None
        return zones[1] - zones[0]

    def add(self, result: GameResult) -> None:
        info = result.info
        season = info.season
        for side in SIDES:
            line, other = result.line(side), result.opponent_line(side)
            team = info.team(side)
            self.played[(team, season)].append(Played(result.known_on, line.runs, other.runs, line.won, side))
            self.last_game[team] = (result.known_on, info.venue_id)
        away = self.rating(info.away_team_id, season)
        home = self.rating(info.home_team_id, season)
        home_field = 0.0 if info.neutral_site else self.home_field
        margin = result.home.runs - result.away.runs
        if margin != 0:
            chance = elo_chance(home, away, home_field)
            outcome = 1.0 if margin > 0 else 0.0
            edge = (home + home_field - away) * (1 if margin > 0 else -1)
            weight = mov_multiplier(margin, edge) if self.mov else 1.0
            change = self.k_elo * weight * (outcome - chance)
            home, away = home + change, away - change
        self.ratings[info.home_team_id] = (home, season)
        self.ratings[info.away_team_id] = (away, season)
