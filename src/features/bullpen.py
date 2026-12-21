"""Bullpens: how good each team's relievers have been lately, and how tired they are.

Quality: the relievers' FIP (fielding-independent pitching: strikeouts, walks, hit batters
and home runs, on the runs-per-9-innings scale) and runs allowed per 9 innings over the
last 30 days, each shrunk toward the bullpen's season so far, which leans on last season
early on (see shrink.py).

Tiredness: batters the relievers faced yesterday and over the last 3 and 5 days (our
stand-in for pitches thrown: our sources keep no pitch counts), and how many of the 3
relievers with the most relief innings in the last 30 days pitched yesterday.

"Relievers" are every pitcher after the starter. A day here is a US date, and only games
finished on earlier dates count, so "yesterday" is always fully known.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from src.features.shrink import Counts, League, blend, fip_core, pitching_counts, ra9
from src.features.spec import Feature
from src.features.timeline import SIDES, GameInfo, GameResult, Values

KNOWN = "It only uses relief outings from games finished on earlier US dates."

FEATURES = [
    Feature("{side}_bp_fip_30d", "The team's relievers' FIP over the last 30 days (fielding-independent pitching, "
            "on the runs-per-9-innings scale), shrunk toward its bullpen's season, which leans on last season early "
            "on.", KNOWN, "{team}'s bullpen has a {value} FIP over the last 30 days", "number"),
    Feature("{side}_bp_ra9_30d", "Runs the team's relievers allowed per 9 innings over the last 30 days, shrunk the "
            "same way.", KNOWN, "{team}'s bullpen has allowed {value} runs per 9 innings over the last 30 days",
            "number"),
    Feature("{side}_bp_bf_1d", "Batters the team's relievers faced yesterday: our stand-in for pitches thrown, "
            "which our sources don't keep.", KNOWN, "{team}'s bullpen faced {value} batters yesterday", "count"),
    Feature("{side}_bp_bf_3d", "Batters the team's relievers faced over the last 3 days.", KNOWN,
            "{team}'s bullpen faced {value} batters over the last 3 days", "count"),
    Feature("{side}_bp_bf_5d", "Batters the team's relievers faced over the last 5 days.", KNOWN,
            "{team}'s bullpen faced {value} batters over the last 5 days", "count"),
    Feature("{side}_bp_top3_pitched_yesterday", "How many of the team's 3 relievers with the most relief innings in "
            "the last 30 days pitched yesterday.", KNOWN, "{value} of {team}'s top 3 relievers pitched yesterday",
            "count"),
]


@dataclass(frozen=True, slots=True)
class Outing:
    day: date
    player_id: int
    outs: int
    bf: int
    k: int
    bb: int
    hbp: int
    hr: int
    r: int


class Bullpens:
    """The bullpen feature group."""

    def __init__(self, settings: Any, league: League) -> None:
        f = settings.features
        self.league = league
        self.days = f.bullpen_days
        self.top = f.top_relievers
        self.k = f.shrink.bullpen_bf
        self.outings: dict[int, deque[Outing]] = defaultdict(deque)
        self.season: dict[tuple[int, int], Counts] = defaultdict(Counts)

    def values(self, game: GameInfo) -> Values:
        out: Values = {}
        for side in SIDES:
            out.update(self.team(game, side))
        return out

    def team(self, game: GameInfo, side: str) -> Values:
        p = f"{side}_bp_"
        team, season, day = game.team(side), game.season, game.us_date
        start = day - timedelta(days=self.days)
        recent = [o for o in self.outings.get(team, ()) if start <= o.day < day]
        outs = bf = k = bb = hbp = hr = r = 0
        for o in recent:
            outs, bf, k, bb, hbp, hr, r = (outs + o.outs, bf + o.bf, k + o.k, bb + o.bb, hbp + o.hbp, hr + o.hr,
                                          r + o.r)
        window = Counts(outs=outs, bf=bf, k=k, bb=bb, hbp=hbp, hr=hr, r=r)
        this, last = self.season.get((team, season), Counts()), self.season.get((team, season - 1), Counts())
        constant = self.league.fip_constant(season)

        def fip(c: Counts) -> float | None:
            core = fip_core(c)
            return None if core is None else core + constant

        out: Values = {}
        for name, measure, league_value in (("fip", fip, self.league.reliever_fip(season - 1)),
                                            ("ra9", ra9, self.league.reliever_ra9(season - 1))):
            shrunk_last = blend(measure(last), last["bf"], league_value, self.k)
            shrunk_season = blend(measure(this), this["bf"], shrunk_last, self.k)
            out[f"{p}{name}_30d"] = blend(measure(window), window["bf"], shrunk_season, self.k)
        for n in (1, 3, 5):
            cutoff = day - timedelta(days=n)
            out[f"{p}bf_{n}d"] = float(sum(o.bf for o in recent if o.day >= cutoff))
        by_pitcher: dict[int, int] = defaultdict(int)
        for outing in recent:
            by_pitcher[outing.player_id] += outing.outs
        top = sorted(by_pitcher, key=lambda pid: (-by_pitcher[pid], pid))[:self.top]
        last_day = day - timedelta(days=1)
        yesterday = {o.player_id for o in recent if o.day == last_day}
        out[f"{p}top3_pitched_yesterday"] = float(sum(pid in yesterday for pid in top))
        return out

    def add(self, result: GameResult) -> None:
        season = result.info.season
        for line in result.pitchers:
            if line.seq == 1:
                continue
            counts = pitching_counts(line)
            self.season[(line.team_id, season)].add(**counts)
            day = result.pitched_on(line)
            outings = self.outings[line.team_id]
            outings.append(Outing(day, line.player_id, line.outs, line.bf, line.k, line.bb, line.hbp, line.hr,
                                  line.r))
            while outings and outings[0].day < day - timedelta(days=self.days + 1):
                outings.popleft()
