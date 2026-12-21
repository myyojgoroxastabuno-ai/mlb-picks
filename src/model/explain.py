"""The 2 or 3 plain-English reasons behind a prediction, from the model's own arithmetic.

LightGBM splits every chance into one push per input (its built-in SHAP values): how far
that input moved this game's log-odds toward the home team. The logistic regression's
pushes are simply weight x value. Pushes are added up by feature (a starter's game score
counts once, whether the model used the home number, the away number or their gap), the
features that pushed hardest toward the side are kept, and each fills its Phase 3
sentence, with the other team's number alongside for comparison:

    Cole's recent starts rate 61 on game score (Sale: 52)
    New York Yankees' bullpen has a 3.10 FIP over the last 30 days (Boston Red Sox: 4.35)

A yes/no feature is only a reason when it's yes, and a few season facts (the era, the
day of the season) never are: they move every game the same way.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from src.features.build import ALL_FEATURES
from src.features.spec import Feature, show
from src.model.baselines import INPUTS

SIDES = ("away", "home")
NEVER_REASONS = {"season_day", "uses_dh", "pitch_clock_era", "abs_challenge_era", "extra_runner",
                 "short_season_2020", "scheduled_innings"}
FEATURES: dict[str, Feature] = {f.name.removeprefix("{side}_"): f for f in ALL_FEATURES}


@dataclass(frozen=True)
class GameNames:
    """Who is playing, for filling the sentences."""

    teams: Mapping[str, str]  # side -> team name
    starters: Mapping[str, str]  # side -> starter's name

    @staticmethod
    def other(side: str) -> str:
        return "home" if side == "away" else "away"


def family_of(name: str) -> tuple[str, str | None]:
    """The feature an input comes from, and its side: home_sp_game_score -> (sp_game_score, home)."""
    if name in INPUTS:  # a logistic regression input
        return INPUTS[name].family, None
    if name.startswith("diff_"):
        return name.removeprefix("diff_"), None
    for side in SIDES:
        if name.startswith(f"{side}_") and name.removeprefix(f"{side}_") in FEATURES:
            return name.removeprefix(f"{side}_"), side
    return name, None


def pushes_by_feature(contributions: Sequence[float], inputs: Sequence[str]) -> dict[str, float]:
    """Each feature's total push toward the home team, in log-odds (the starting point is left out)."""
    out: dict[str, float] = defaultdict(float)
    for name, push in zip(inputs, contributions, strict=False):  # LightGBM adds one last value: the start
        out[family_of(name)[0]] += float(push)
    return dict(out)


def _hand(values: Mapping[str, float | None], side: str) -> str:
    left = values.get(f"{side}_sp_throws_left")
    return "a" if left is None else ("left" if left else "right")


def sentence(family: str, side: str, values: Mapping[str, float | None], names: GameNames) -> str | None:
    """The reason a feature gives for `side`, or None when it can't be a reason for this game."""
    feature = FEATURES.get(family)
    if feature is None or family in NEVER_REASONS:
        return None
    other = GameNames.other(side)

    def fill(team_side: str, value: float | None) -> str:
        text = feature.reason.format(team=names.teams[team_side], opponent=names.teams[GameNames.other(team_side)],
                                     starter=names.starters[team_side], hand=_hand(values, GameNames.other(team_side)),
                                     value=show(feature.kind, value))
        return text.replace("s's ", "s' ")  # the Yankees' bullpen, not the Yankees's

    if not feature.per_side:
        value = values.get(family)
        if value is None or (feature.kind == "flag" and not value):
            return None
        if family == "season_part" and value != 2:
            return None
        if family == "doubleheader_game" and not value:
            return None
        return fill(side, value)
    mine, theirs = values.get(feature.column(side)), values.get(feature.column(other))
    if feature.kind == "flag":  # a yes/no about one team: say it about the team where it's yes
        if mine:
            return fill(side, mine)
        return fill(other, theirs) if theirs else None
    if mine is None:
        return None
    who = names.starters[other] if "{starter}" in feature.reason else names.teams[other]
    return f"{fill(side, mine)} ({who}: {show(feature.kind, theirs)})"


def reasons(contributions: Sequence[float], inputs: Sequence[str], values: Mapping[str, float | None],
            side: str, names: GameNames, most: int = 3) -> list[str]:
    """Up to 3 reasons for `side` (home or away), strongest first; only features that pushed toward it."""
    toward = 1.0 if side == "home" else -1.0
    ranked = sorted(pushes_by_feature(contributions, inputs).items(), key=lambda item: -toward * item[1])
    out = []
    for family, push in ranked:
        if toward * push <= 0 or len(out) == most:
            break
        text = sentence(family, side, values, names)
        if text:
            out.append(text[0].upper() + text[1:])
    return out


def row_values(columns: Sequence[str], row: np.ndarray) -> dict[str, float | None]:
    """One game's stored features by name, with unknown values as None."""
    return {name: (None if np.isnan(v) else float(v)) for name, v in zip(columns, row, strict=True)}
