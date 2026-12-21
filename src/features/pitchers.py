"""Starting pitchers: how good each starter is, how rested, and whether he's really an opener.

For each team's starter (in history the actual starter, in live picks the probable one):
strikeout, walk and home-run rates per batter faced over his last 5 starts, this season
and last season; days of rest; how many batters he faced in his last start (our stand-in
for his last pitch count, which our sources don't keep); his throwing hand; an opener flag;
a "little data" flag; and his rolling game score with his team's, for the Elo baseline's
starting-pitcher adjustment in Phase 4.

Every rate is shrunk (see shrink.py): last season toward the league, this season toward
his shrunk last season, and his last 5 starts toward his shrunk season, so a rookie with no
history gets league-average numbers and the "little data" flag.
"""

from __future__ import annotations

import bisect
from collections import deque
from dataclasses import dataclass
from datetime import date
from typing import Any

from src.features.shrink import Counts, League, blend, game_score, pitching_counts
from src.features.spec import Feature
from src.features.timeline import SIDES, GameInfo, GameResult, Lookups, Values

STATS = ("k", "bb", "hr")  # strikeouts, walks and home runs, each per batter faced
KNOWN = "It only uses his lines from games finished on earlier US dates."

RATE_WORDS = (("k", "strikeout", "struck out"), ("bb", "walk", "walked"), ("hr", "home-run", "gave up a homer to"))


def _rates(when: str, span: str, how: str, known: str) -> list[Feature]:
    """The three rate features (strikeouts, walks, home runs) for one span of time."""
    return [Feature(f"{{side}}_sp_{stat}_rate_{when}", f"The starter's {name} rate per batter faced {span}, {how}.",
                    known, f"{{starter}} {verb} {{value}} of batters {span}", "share")
            for stat, name, verb in RATE_WORDS]


FEATURES = [
    *_rates("l5", "over his last 5 starts", "shrunk toward his season rate", KNOWN),
    *_rates("season", "this season", "blended with last season early on", KNOWN),
    *_rates("last_season", "last season", "shrunk toward the league average", "Last season is over."),
    Feature("{side}_sp_days_rest", "Days since the starter last pitched (in any role), at most 30.", KNOWN,
            "{starter} pitches on {value} days of rest", "days"),
    Feature("{side}_sp_last_bf", "Batters the starter faced in his last start: our stand-in for his last pitch "
            "count, which our sources don't keep.", KNOWN, "{starter} faced {value} batters in his last start",
            "count"),
    Feature("{side}_sp_throws_left", "1 if the starter throws left-handed, 0 if right-handed.",
            "A pitcher's throwing hand is known in advance.", "{starter} is a left-hander", "flag"),
    Feature("{side}_sp_opener", "1 if the starter's last 5 appearances averaged under 2 innings: an opener, with a "
            "bulk pitcher to follow.", KNOWN, "{starter} looks like an opener (under 2 innings a game lately)",
            "flag"),
    Feature("{side}_sp_little_data", "1 if the starter faced fewer than 150 batters this season and last together, "
            "so his numbers lean on the league average.", KNOWN,
            "{starter} has little track record, so his numbers are mostly league average", "flag"),
    Feature("{side}_sp_game_score", "The starter's rolling game score (Tom Tango's version; about 50 is average), "
            "weighted toward his recent starts.", KNOWN, "{starter}'s recent starts rate {value} on game score",
            "number"),
    Feature("{side}_rotation_game_score", "The team's starters' rolling game score over about its last 30 starts, "
            "for the Elo baseline's starting-pitcher adjustment.", KNOWN,
            "{team}'s rotation rates {value} on game score lately", "number"),
]


@dataclass(frozen=True, slots=True)
class Start:
    day: date
    bf: int
    k: int
    bb: int
    hr: int


class Starters:
    """The starting-pitcher feature group."""

    def __init__(self, settings: Any, lookups: Lookups, league: League) -> None:
        f = settings.features
        self.lookups, self.league = lookups, league
        self.recent = f.recent_starts
        self.opener_outs = f.opener_max_outs
        self.max_rest = f.max_rest_days
        self.little_bf = f.little_data_bf
        self.k = f.shrink.starter_bf
        self.alpha = 2 / (f.game_score_starts + 1)
        self.team_alpha = 2 / (f.rotation_starts + 1)
        self.starts: dict[int, list[Start]] = {}
        self.apps: dict[int, deque[tuple[date, int]]] = {}
        self.last_day: dict[int, date] = {}
        self.season: dict[tuple[int, int], Counts] = {}
        self.score: dict[int, float] = {}
        self.rotation: dict[int, float] = {}

    def values(self, game: GameInfo) -> Values:
        out: Values = {}
        for side in SIDES:
            out.update(self.starter(game, side))
        return out

    def starter(self, game: GameInfo, side: str) -> Values:
        p = f"{side}_sp_"
        pid, season = game.starter(side), game.season
        rotation = self.rotation.get(game.team(side), self.league.starter_game_score(season))
        if pid is None:
            out: Values = {f"{p}{stat}_rate_{when}": None for stat in STATS for when in ("l5", "season", "last_season")}
            out.update({f"{p}days_rest": None, f"{p}last_bf": None, f"{p}throws_left": None, f"{p}opener": None,
                        f"{p}little_data": 1.0, f"{p}game_score": None, f"{side}_rotation_game_score": rotation})
            return out
        last = self.season.get((pid, season - 1), Counts())
        this = self.season.get((pid, season), Counts())
        recent = self.starts.get(pid, [])[-self.recent:]
        recent_bf = sum(s.bf for s in recent)
        out = {}
        for stat in STATS:
            league_last = self.league.starter_rate(season - 1, stat)
            shrunk_last = blend(last.rate(stat, "bf"), last["bf"], league_last, self.k)
            shrunk_season = blend(this.rate(stat, "bf"), this["bf"], shrunk_last, self.k)
            raw_recent = sum(getattr(s, stat) for s in recent) / recent_bf if recent_bf else None
            out[f"{p}{stat}_rate_last_season"] = shrunk_last
            out[f"{p}{stat}_rate_season"] = shrunk_season
            out[f"{p}{stat}_rate_l5"] = blend(raw_recent, recent_bf, shrunk_season, self.k)
        last_day = self.last_day.get(pid)
        out[f"{p}days_rest"] = None if last_day is None else float(min((game.us_date - last_day).days, self.max_rest))
        out[f"{p}last_bf"] = float(recent[-1].bf) if recent else None
        hand = self.lookups.hand(pid)
        out[f"{p}throws_left"] = None if hand is None else float(hand == "L")
        apps = self.apps.get(pid)
        out[f"{p}opener"] = float(bool(apps) and sum(o for _, o in apps) / len(apps) < self.opener_outs)
        out[f"{p}little_data"] = float(this["bf"] + last["bf"] < self.little_bf)
        out[f"{p}game_score"] = self.score.get(pid, self.league.starter_game_score(season))
        out[f"{side}_rotation_game_score"] = rotation
        return out

    def add(self, result: GameResult) -> None:
        season = result.info.season
        for line in result.pitchers:
            day = result.pitched_on(line)
            pid = line.player_id
            self.season.setdefault((pid, season), Counts()).add(**pitching_counts(line))
            if pid not in self.last_day or day > self.last_day[pid]:
                self.last_day[pid] = day
            apps = self.apps.setdefault(pid, deque(maxlen=self.recent))
            apps.append((day, line.outs))
            if line.seq != 1:
                continue
            starts = self.starts.setdefault(pid, [])
            bisect.insort(starts, Start(day, line.bf, line.k, line.bb, line.hr), key=lambda s: s.day)
            del starts[:-self.recent]
            score = game_score(line)
            before = self.score.get(pid, self.league.starter_game_score(season))
            self.score[pid] = before + self.alpha * (score - before)
            team_before = self.rotation.get(line.team_id, self.league.starter_game_score(season))
            self.rotation[line.team_id] = team_before + self.team_alpha * (score - team_before)
