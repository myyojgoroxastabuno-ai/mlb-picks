"""Calibration: making a model's chances honest, so that "60%" happens about 60% of the time.

A model can rank games well and still be too sure of itself (or too shy). Calibration
fits a small correction on games the model didn't learn from, then applies it to every
later chance.

    sigmoid    2 numbers, a and b: honest chance = logistic(a x logit(raw chance) + b).
               a below 1 pulls over-confident chances toward 50%; b shifts them all.
    isotonic   a step curve that only goes up, fitted point by point.
    none       chances pass through unchanged.

We use sigmoid (setting model.calibration). A season has about 2,400 games, and
baseball games are close to coin flips, so an isotonic curve fitted on one season
learns its noise as steps: two nearly equal raw chances can land a step apart, which
would make edges jump. Two numbers can't overfit 2,400 games, and they fix the usual
problem, a model that is a little too sure or not sure enough.

The correction is fitted on the last season of each training window (the tuning
season), using the predictions of a model that was trained without that season.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression

from src.model.metrics import EPS, clip

METHODS = ("sigmoid", "isotonic", "none")


def logit(p: np.ndarray | float) -> np.ndarray:
    """Log-odds: 50% -> 0, 75% -> 1.10, 25% -> -1.10."""
    p = clip(p)
    return np.log(p / (1 - p))


def logistic(x: np.ndarray | float) -> np.ndarray:
    """The inverse of logit: 0 -> 50%."""
    return 1 / (1 + np.exp(-np.asarray(x, dtype=float)))


@dataclass
class Calibrator:
    """A fitted correction from raw chances to honest ones. Saved as plain numbers (JSON)."""

    method: str = "none"
    a: float = 1.0  # sigmoid: the slope on the raw log-odds
    b: float = 0.0  # sigmoid: the shift
    xs: list[float] = field(default_factory=list)  # isotonic: raw chances at the curve's corners
    ys: list[float] = field(default_factory=list)  # isotonic: honest chances at those corners
    games: int = 0  # how many games it was fitted on

    def apply(self, raw: np.ndarray | float) -> np.ndarray:
        """The honest chances for these raw chances."""
        raw = clip(raw)
        if self.method == "sigmoid":
            return clip(logistic(self.a * logit(raw) + self.b))
        if self.method == "isotonic":
            return clip(np.interp(raw, self.xs, self.ys))
        return raw

    def describe(self) -> str:
        """One plain line on what the correction does."""
        if self.method == "sigmoid":
            if abs(self.a - 1) < 0.02:
                spread = "keeps the spread of chances as it was"
            elif self.a < 1:
                spread = f"pulls chances {1 - self.a:.0%} of the way toward 50% (the model was too sure)"
            else:
                spread = f"spreads chances {self.a - 1:.0%} further from 50% (the model was too shy)"
            middle = float(self.apply(0.5))
            return (f"Sigmoid calibration fitted on {self.games:,} games: it {spread}, and moves a raw 50% "
                    f"to {middle:.1%}.")
        if self.method == "isotonic":
            return f"Isotonic calibration fitted on {self.games:,} games: a step curve with {len(self.xs)} corners."
        return "No calibration: chances are used as the model gives them."

    def to_dict(self) -> dict[str, Any]:
        return {"method": self.method, "a": self.a, "b": self.b, "xs": self.xs, "ys": self.ys, "games": self.games}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Calibrator:
        return cls(data["method"], float(data["a"]), float(data["b"]), [float(x) for x in data["xs"]],
                   [float(y) for y in data["ys"]], int(data["games"]))


def fit_calibrator(method: str, raw: np.ndarray, y: np.ndarray, weights: np.ndarray | None = None) -> Calibrator:
    """Fit a correction on raw chances the model gave for games it didn't learn from, and what happened."""
    if method not in METHODS:
        raise ValueError(f"Unknown calibration {method!r}: use one of {', '.join(METHODS)}.")
    raw, y = clip(raw), np.asarray(y, dtype=float)
    if method == "none" or len(np.unique(y)) < 2:
        return Calibrator("none", games=len(y))
    if method == "sigmoid":
        fit = LogisticRegression(alpha=0.0, solver="lbfgs", max_iter=1000)
        fit.fit(logit(raw).reshape(-1, 1), y, sample_weight=weights)
        return Calibrator("sigmoid", a=float(fit.coef_[0, 0]), b=float(fit.intercept_[0]), games=len(y))
    curve = IsotonicRegression(y_min=EPS, y_max=1 - EPS, out_of_bounds="clip")
    curve.fit(raw, y, sample_weight=weights)
    return Calibrator("isotonic", xs=[float(x) for x in curve.X_thresholds_],
                      ys=[float(v) for v in curve.y_thresholds_], games=len(y))
