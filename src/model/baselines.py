"""The baselines every model must beat, and the logistic regression challenger.

    home         always the home team: its win rate in the training seasons
    pythagorean  each team's runs scored and allowed turned into a win rate, the two
                 compared head to head (log5), plus home field
    elo_sp       Elo with a starting-pitcher adjustment: FiveThirtyEight's 4.7 Elo points
                 for each point of game score a starter is above his team's rotation
    logistic     a logistic regression on 10 home-minus-away numbers: the challenger,
                 and the model itself if LightGBM can't beat it
    market       the market's own no-vig chance at 3 PM (the opening for 2025): the
                 toughest test. It isn't fitted; it comes from src/data/odds_history.py.

Every fitted baseline learns from the same training seasons, with the same season
weights, as the model it's compared with, so the comparison is fair. Pythagorean and
Elo get their own small fit (a slope and a home-field shift) instead of a fixed formula:
that makes them tougher to beat, never easier.

Each model is saved as plain numbers (JSON), and predicts with the same few lines of
numpy, so a saved model gives exactly the same chances every time it's loaded.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from sklearn.linear_model import LogisticRegression

from src.model.calibrate import logistic, logit
from src.model.dataset import Dataset

ELO_PER_GAME_SCORE = 4.7  # FiveThirtyEight's starting-pitcher adjustment, Elo points per point of game score
ELO_TO_LOGIT = math.log(10) / 400  # an Elo gap of d points is d x ln(10) / 400 in log-odds


def pair_diff(data: Dataset, family: str) -> np.ndarray:
    """Home minus away for a feature made once per team, like sp_game_score."""
    return data.col(f"home_{family}") - data.col(f"away_{family}")


def _elo_logit(data: Dataset) -> np.ndarray:
    return logit(data.col("elo_home_win_prob"))


def _sp_adjust(data: Dataset) -> np.ndarray:
    """Each starter's game score above his own rotation's, home minus away, in log-odds (unknown -> 0)."""
    home = data.col("home_sp_game_score") - data.col("home_rotation_game_score")
    away = data.col("away_sp_game_score") - data.col("away_rotation_game_score")
    return np.nan_to_num(ELO_TO_LOGIT * ELO_PER_GAME_SCORE * (home - away), nan=0.0)


def _log5(data: Dataset) -> np.ndarray:
    """log5 in log-odds: logit(home win rate) - logit(away win rate)."""
    return logit(np.nan_to_num(data.col("home_pythag"), nan=0.5)) - logit(np.nan_to_num(data.col("away_pythag"),
                                                                                         nan=0.5))


@dataclass(frozen=True)
class Input:
    """One number a small model uses, and the feature it comes from (for the reasons)."""

    make: Callable[[Dataset], np.ndarray]
    family: str  # the Phase 3 feature, without {side}_: like sp_game_score or elo_home_win_prob
    words: str


def _diff_input(family: str, words: str) -> Input:
    return Input(lambda data: pair_diff(data, family), family, words)


INPUTS: dict[str, Input] = {
    "elo": Input(_elo_logit, "elo_home_win_prob", "Elo's home-win chance, in log-odds"),
    "sp_adjust": Input(_sp_adjust, "sp_game_score", "the starters' game scores above their rotations'"),
    "log5": Input(_log5, "pythag", "the two Pythagorean win rates, head to head"),
    "sp_game_score": _diff_input("sp_game_score", "starter game score, home minus away"),
    "sp_k_rate_season": _diff_input("sp_k_rate_season", "starter strikeout rate this season, home minus away"),
    "sp_bb_rate_season": _diff_input("sp_bb_rate_season", "starter walk rate this season, home minus away"),
    "sp_hr_rate_season": _diff_input("sp_hr_rate_season", "starter home-run rate this season, home minus away"),
    "bp_fip_30d": _diff_input("bp_fip_30d", "bullpen FIP over 30 days, home minus away"),
    "bp_bf_3d": _diff_input("bp_bf_3d", "bullpen batters faced over 3 days, home minus away"),
    "off_woba_vs_hand_60d": _diff_input("off_woba_vs_hand_60d", "team wOBA against the starter's hand, home minus "
                                                                "away"),
    "run_diff_l30": _diff_input("run_diff_l30", "run difference over the last 30 games, home minus away"),
    "pythag": _diff_input("pythag", "Pythagorean win rate, home minus away"),
}
LOGISTIC_INPUTS = ("elo", "sp_game_score", "sp_k_rate_season", "sp_bb_rate_season", "sp_hr_rate_season",
                   "bp_fip_30d", "bp_bf_3d", "off_woba_vs_hand_60d", "run_diff_l30", "pythag")

LABELS = {
    "home": "Always the home team",
    "pythagorean": "Pythagorean win rate",
    "elo_sp": "Elo with a starting-pitcher adjustment",
    "logistic": "Logistic regression (10 numbers)",
    "lightgbm": "LightGBM",
    "market": "The market at 3 PM",
    "market_close": "The market at the close",
}


def season_weights(seasons: np.ndarray, last: int, decay: float) -> np.ndarray:
    """Older seasons count less: 1 for the last training season, decay for the one before, decay^2 ..."""
    return decay ** (last - np.asarray(seasons, dtype=float))


@dataclass
class HomeRate:
    """Always the home team: the home win rate of the training seasons."""

    rate: float = 0.5
    kind: str = "home"

    def fit(self, data: Dataset, weights: np.ndarray) -> HomeRate:
        self.rate = float(np.average(data.home_win, weights=weights))
        return self

    def predict(self, data: Dataset) -> np.ndarray:
        return np.full(len(data), self.rate)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "rate": self.rate}

    def describe(self) -> str:
        return f"Gives the home team {self.rate:.1%} every game (the training seasons' home win rate)."


@dataclass
class SmallLogistic:
    """A logistic regression on a few named inputs. Pythagorean, Elo and the challenger are all one of these."""

    kind: str
    inputs: tuple[str, ...]
    penalty: float = 0.0  # scikit-learn's alpha: 0 = a plain fit
    standardize: bool = False  # scale each input to mean 0, spread 1 (needed when a penalty compares weights)
    means: list[float] = field(default_factory=list)
    scales: list[float] = field(default_factory=list)
    coef: list[float] = field(default_factory=list)
    intercept: float = 0.0

    def matrix(self, data: Dataset) -> np.ndarray:
        """The inputs, scaled, with an unknown value set to the training average (0 after scaling)."""
        raw = np.column_stack([INPUTS[name].make(data) for name in self.inputs])
        means, scales = np.array(self.means), np.array(self.scales)
        scaled = (raw - means) / scales
        return np.where(np.isnan(scaled), 0.0, scaled)

    def fit(self, data: Dataset, weights: np.ndarray) -> SmallLogistic:
        raw = np.column_stack([INPUTS[name].make(data) for name in self.inputs])
        if self.standardize:
            means = np.array([np.nanmean(column) for column in raw.T])
            scales = np.array([np.nanstd(column) or 1.0 for column in raw.T])
        else:
            means, scales = np.zeros(len(self.inputs)), np.ones(len(self.inputs))
        self.means, self.scales = [float(m) for m in means], [float(s) for s in scales]
        fit = LogisticRegression(alpha=self.penalty, solver="lbfgs", max_iter=2000)
        fit.fit(self.matrix(data), data.home_win, sample_weight=weights)
        self.coef = [float(c) for c in fit.coef_[0]]
        self.intercept = float(fit.intercept_[0])
        return self

    def predict(self, data: Dataset) -> np.ndarray:
        return logistic(self.intercept + self.matrix(data) @ np.array(self.coef))

    def contributions(self, data: Dataset) -> np.ndarray:
        """Each input's push on each game, in log-odds toward the home team (weight x scaled value)."""
        return self.matrix(data) * np.array(self.coef)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "inputs": list(self.inputs), "penalty": self.penalty,
                "standardize": self.standardize, "means": self.means, "scales": self.scales, "coef": self.coef,
                "intercept": self.intercept}

    def describe(self) -> str:
        weights = ", ".join(f"{name} {c:+.3f}" for name, c in zip(self.inputs, self.coef, strict=True))
        return f"{LABELS.get(self.kind, self.kind)}: start {self.intercept:+.3f}, weights {weights}."


def pythagorean() -> SmallLogistic:
    return SmallLogistic("pythagorean", ("log5",))


def elo_sp() -> SmallLogistic:
    return SmallLogistic("elo_sp", ("elo", "sp_adjust"))


def logistic_challenger(penalty: float) -> SmallLogistic:
    return SmallLogistic("logistic", LOGISTIC_INPUTS, penalty=penalty, standardize=True)


def from_dict(data: dict[str, Any]) -> HomeRate | SmallLogistic:
    """A saved baseline or logistic regression, ready to predict."""
    if data["kind"] == "home":
        return HomeRate(rate=float(data["rate"]))
    return SmallLogistic(data["kind"], tuple(data["inputs"]), float(data["penalty"]), bool(data["standardize"]),
                         [float(m) for m in data["means"]], [float(s) for s in data["scales"]],
                         [float(c) for c in data["coef"]], float(data["intercept"]))


def fit_baselines(train: Dataset, weights: np.ndarray) -> dict[str, HomeRate | SmallLogistic]:
    """The three simple baselines, fitted on the training seasons."""
    return {"home": HomeRate().fit(train, weights), "pythagorean": pythagorean().fit(train, weights),
            "elo_sp": elo_sp().fit(train, weights)}
