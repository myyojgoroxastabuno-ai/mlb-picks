"""Shrinkage and league averages: so 2 games don't count like 30.

Early in a season a team or pitcher has little data, and a few games can look extreme by
luck. So every rate is blended with what we knew before (last season, or the league):

    shrunk = (n x this rate + k x the prior) / (n + k)

n is how much data the rate rests on (batters faced, plate appearances, games) and k is a
setting under [features.shrink]: the amount of data at which the two count equally. With
n = 0 the prior alone decides; with n much bigger than k, this season's number does.

The league averages are rebuilt as of each date too: this season so far, leaning on last
season's average until enough of this season is known.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable

from src.features.timeline import GameInfo, GameResult, Lookups, PitcherLine, TeamLine, Values

# wOBA weights (FanGraphs' recent seasons, rounded): how many runs each way of reaching base is worth
WOBA_WEIGHTS = {"ubb": 0.69, "hbp": 0.72, "single": 0.89, "double": 1.27, "triple": 1.62, "hr": 2.10}

# Used only before the very first game of the first season, when nothing at all is known yet
DEFAULTS = {"k_rate": 0.21, "bb_rate": 0.08, "hr_rate": 0.03, "woba": 0.315, "runs_per_game": 4.4,
            "ra9": 4.4, "fip": 4.2, "fip_constant": 3.15, "game_score": 50.0}
BATTERS_PER_GAME = 76  # about 76 batters come up in a game, to weigh game counts like batter counts


def blend(value: float | None, n: float, prior: float, k: float) -> float:
    """value seen over n (batters, games...), pulled toward prior as if it had k more of the prior."""
    if value is None or n <= 0:
        return prior
    if k <= 0:
        return value
    return (n * value + k * prior) / (n + k)


class Counts(dict[str, float]):
    """Running totals, like batters faced and strikeouts. A missing total is 0."""

    def __missing__(self, key: str) -> float:
        return 0.0

    def add(self, **amounts: float) -> None:
        for key, amount in amounts.items():
            self[key] = self[key] + amount

    def merge(self, other: Counts) -> None:
        for key, amount in other.items():
            self[key] = self[key] + amount

    def rate(self, num: str, den: str) -> float | None:
        return self[num] / self[den] if self[den] > 0 else None


def pitching_counts(line: PitcherLine) -> dict[str, float]:
    return {"bf": line.bf, "outs": line.outs, "k": line.k, "bb": line.bb, "hbp": line.hbp, "hr": line.hr,
            "r": line.r, "h": line.h, "apps": 1}


def batting_counts(line: TeamLine) -> dict[str, float]:
    return {"pa": line.pa, "ab": line.ab, "h": line.h, "doubles": line.doubles, "triples": line.triples,
            "hr": line.hr, "bb": line.bb, "ibb": line.ibb, "hbp": line.hbp, "sf": line.sf, "k": line.k, "games": 1}


def woba(c: Counts) -> float | None:
    """Weighted on-base average: each way of reaching base counted by the runs it's worth."""
    den = c["ab"] + c["bb"] - c["ibb"] + c["sf"] + c["hbp"]
    if den <= 0:
        return None
    singles = c["h"] - c["doubles"] - c["triples"] - c["hr"]
    w = WOBA_WEIGHTS
    num = (w["ubb"] * (c["bb"] - c["ibb"]) + w["hbp"] * c["hbp"] + w["single"] * singles + w["double"] * c["doubles"]
           + w["triple"] * c["triples"] + w["hr"] * c["hr"])
    return num / den


def woba_den(c: Counts) -> float:
    return c["ab"] + c["bb"] - c["ibb"] + c["sf"] + c["hbp"]


def ra9(c: Counts) -> float | None:
    """Runs allowed per 9 innings."""
    return 27 * c["r"] / c["outs"] if c["outs"] > 0 else None


def fip_core(c: Counts) -> float | None:
    """Fielding-independent pitching before its constant: (13 HR + 3 (BB + HBP) - 2 K) per inning."""
    return (13 * c["hr"] + 3 * (c["bb"] + c["hbp"]) - 2 * c["k"]) * 3 / c["outs"] if c["outs"] > 0 else None


def game_score(line: PitcherLine) -> float:
    """Tom Tango's game score for one start: 40 + 2 per out + 1 per strikeout - 2 per walk or hit - 3 per run
    - 6 per home run. About 50 is an average start."""
    return 40 + 2 * line.outs + line.k - 2 * line.bb - 2 * line.h - 3 * line.r - 6 * line.hr


class League:
    """League-wide totals by season, and the as-of averages every shrunk number leans toward.

    It's the first group in the walk, with no features of its own: it only remembers games.
    """

    def __init__(self, lookups: Lookups, season_weight: float) -> None:
        self.lookups = lookups
        self.season_weight = season_weight  # batters (or games) of this season at which it counts as much as last
        self.starters: dict[int, Counts] = defaultdict(Counts)
        self.relievers: dict[int, Counts] = defaultdict(Counts)
        self.pitching: dict[int, Counts] = defaultdict(Counts)
        self.batting: dict[tuple[int, str], Counts] = defaultdict(Counts)  # (season, starter hand or "all")
        self.games: dict[int, Counts] = defaultdict(Counts)
        self._memo: dict[tuple[object, ...], float] = {}  # averages already worked out since the last game was added

    def values(self, game: GameInfo) -> Values:
        return {}

    def add(self, result: GameResult) -> None:
        self._memo.clear()
        season = result.info.season
        for line in result.pitchers:
            counts = pitching_counts(line)
            (self.starters if line.seq == 1 else self.relievers)[season].add(**counts)
            self.pitching[season].add(**counts)
            if line.seq == 1:
                self.starters[season].add(game_score=game_score(line), starts=1)
        for side in ("away", "home"):
            line = result.line(side)
            hand = self.lookups.hand(result.info.starter("home" if side == "away" else "away")) or "?"
            for key in (hand, "all"):
                self.batting[(season, key)].add(**batting_counts(line))
        self.games[season].add(games=1, runs=result.away.runs + result.home.runs)

    # ------------------------------------------------------------ as-of averages

    def _remember(self, key: tuple[object, ...], work: Callable[[], float]) -> float:
        """An average worked out once per batch of games: they only change when a game is added."""
        if key not in self._memo:
            self._memo[key] = work()
        return self._memo[key]

    def average(self, table: dict, season: int, measure: Callable[[Counts], float | None],
                size: Callable[[Counts], float], default: float, key: str | None = None) -> float:
        """This season's average so far, leaning on last season's until season_weight of this season is known."""
        this = table.get((season, key) if key else season)
        last = table.get((season - 1, key) if key else season - 1)
        this_value = measure(this) if this else None
        last_value = measure(last) if last else None
        if last_value is None:
            return this_value if this_value is not None else default
        return blend(this_value, size(this) if this else 0, last_value, self.season_weight)

    def starter_rate(self, season: int, stat: str) -> float:
        return self._remember(("starter_rate", season, stat), lambda: self.average(
            self.starters, season, lambda c: c.rate(stat, "bf"), _bf, DEFAULTS[_rate_name(stat)]))

    def reliever_rate(self, season: int, stat: str) -> float:
        return self._remember(("reliever_rate", season, stat), lambda: self.average(
            self.relievers, season, lambda c: c.rate(stat, "bf"), _bf, DEFAULTS[_rate_name(stat)]))

    def starter_game_score(self, season: int) -> float:
        return self._remember(("starter_game_score", season), lambda: self.average(
            self.starters, season, lambda c: c.rate("game_score", "starts"), _bf, DEFAULTS["game_score"]))

    def fip_constant(self, season: int) -> float:
        """The number that puts FIP on the runs-per-9-innings scale: league RA9 minus league FIP core."""
        def constant(c: Counts) -> float | None:
            core, runs = fip_core(c), ra9(c)
            return None if core is None or runs is None else runs - core
        return self._remember(("fip_constant", season), lambda: self.average(
            self.pitching, season, constant, _bf, DEFAULTS["fip_constant"]))

    def reliever_fip(self, season: int) -> float:
        def fip(c: Counts) -> float | None:
            core = fip_core(c)
            return None if core is None else core + self.fip_constant(season)
        return self._remember(("reliever_fip", season), lambda: self.average(
            self.relievers, season, fip, _bf, DEFAULTS["fip"]))

    def reliever_ra9(self, season: int) -> float:
        return self._remember(("reliever_ra9", season), lambda: self.average(
            self.relievers, season, ra9, _bf, DEFAULTS["ra9"]))

    def woba(self, season: int, hand: str = "all") -> float:
        return self._remember(("woba", season, hand), lambda: self.average(
            self.batting, season, woba, _pa, DEFAULTS["woba"], key=hand))

    def batting_k_rate(self, season: int, hand: str = "all") -> float:
        return self._remember(("batting_k_rate", season, hand), lambda: self.average(
            self.batting, season, lambda c: c.rate("k", "pa"), _pa, DEFAULTS["k_rate"], key=hand))

    def runs_per_game(self, season: int) -> float:
        """Runs per team per game."""
        return self._remember(("runs_per_game", season), lambda: self.average(
            self.games, season, lambda c: c["runs"] / (2 * c["games"]) if c["games"] else None,
            lambda c: BATTERS_PER_GAME * c["games"], DEFAULTS["runs_per_game"]))


def _bf(c: Counts) -> float:
    return c["bf"]


def _pa(c: Counts) -> float:
    return c["pa"]


def _rate_name(stat: str) -> str:
    return {"k": "k_rate", "bb": "bb_rate", "hr": "hr_rate"}[stat]
