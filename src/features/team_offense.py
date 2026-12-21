"""Team hitting against today's opposing starter's throwing hand, over the last 60 days.

For each team: its wOBA (weighted on-base average: each way of reaching base counted by the
runs it's worth) and strikeout rate in games over the last 60 days against starters who
throw with the same hand as today's opposing starter. A team's batting totals cover the
whole game, relievers included, since version 1 has no player lineups.

Each number is shrunk toward the team's season so far against that hand, which leans on
its last season against that hand, which leans on the league's (see shrink.py). If the
opposing starter's hand isn't known, both hands count.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from src.features.shrink import Counts, League, batting_counts, blend, woba
from src.features.spec import Feature
from src.features.timeline import SIDES, GameInfo, GameResult, Lookups, Values

KNOWN = "It only uses games finished on earlier US dates, and the opposing starter is announced before the game."

FEATURES = [
    Feature("{side}_off_woba_vs_hand_60d", "The team's wOBA (weighted on-base average) over the last 60 days in games "
            "against starters who throw with today's opposing starter's hand, shrunk toward its season and last "
            "season against that hand.", KNOWN,
            "{team} hits {value} (wOBA) against {hand}-handed starters over the last 60 days", "rate"),
    Feature("{side}_off_k_rate_vs_hand_60d", "The team's strikeouts per plate appearance over the last 60 days in "
            "games against starters who throw with today's opposing starter's hand, shrunk the same way.", KNOWN,
            "{team} strikes out in {value} of plate appearances against {hand}-handed starters lately", "share"),
]

STATS = ("pa", "ab", "h", "doubles", "triples", "hr", "bb", "ibb", "hbp", "sf", "k")


@dataclass(frozen=True, slots=True)
class Batting:
    day: date
    counts: tuple[int, ...]  # in the order of STATS


class Window:
    """One team's games against one kind of starter over the last N days, with running totals.

    Dates only move forward in the walk, so a game that falls out of the window never comes back.
    """

    def __init__(self) -> None:
        self.games: deque[Batting] = deque()
        self.sums = [0] * len(STATS)

    def add(self, game: Batting) -> None:
        self.games.append(game)
        self.sums = [a + b for a, b in zip(self.sums, game.counts, strict=True)]

    def since(self, start: date) -> Counts:
        while self.games and self.games[0].day < start:
            old = self.games.popleft()
            self.sums = [a - b for a, b in zip(self.sums, old.counts, strict=True)]
        return Counts(zip(STATS, map(float, self.sums), strict=True))


class Offenses:
    """The team-hitting feature group."""

    def __init__(self, settings: Any, lookups: Lookups, league: League) -> None:
        self.lookups, self.league = lookups, league
        self.days = settings.features.offense_days
        self.k = settings.features.shrink.team_pa
        self.windows: dict[tuple[int, str], Window] = defaultdict(Window)  # (team, starter hand or "all")
        self.season: dict[tuple[int, int, str], Counts] = defaultdict(Counts)

    def values(self, game: GameInfo) -> Values:
        out: Values = {}
        for side in SIDES:
            opposing = game.starter("home" if side == "away" else "away")
            hand = self.lookups.hand(opposing) or "all"
            out.update(self.team(game, side, hand))
        return out

    def team(self, game: GameInfo, side: str, hand: str) -> Values:
        p = f"{side}_off_"
        team, season = game.team(side), game.season
        window = self.windows[(team, hand)].since(game.us_date - timedelta(days=self.days))
        this = self.season.get((team, season, hand), Counts())
        last = self.season.get((team, season - 1, hand), Counts())
        out: Values = {}
        for name, measure, league_value in (
                ("woba", woba, self.league.woba(season - 1, hand)),
                ("k_rate", lambda c: c.rate("k", "pa"), self.league.batting_k_rate(season - 1, hand))):
            shrunk_last = blend(measure(last), last["pa"], league_value, self.k)
            shrunk_season = blend(measure(this), this["pa"], shrunk_last, self.k)
            out[f"{p}{name}_vs_hand_60d"] = blend(measure(window), window["pa"], shrunk_season, self.k)
        return out

    def add(self, result: GameResult) -> None:
        season = result.info.season
        for side in SIDES:
            line = result.line(side)
            hand = self.lookups.hand(result.info.starter("home" if side == "away" else "away")) or "?"
            counts = batting_counts(line)
            game = Batting(result.known_on, tuple(getattr(line, stat) for stat in STATS))
            for key in (hand, "all"):
                self.season[(line.team_id, season, key)].add(**counts)
                self.windows[(line.team_id, key)].add(game)
