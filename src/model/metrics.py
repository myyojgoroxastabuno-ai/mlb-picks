"""How good a set of predictions is, each measure explained in one plain line.

All chances here are the home team's chance to win (moneyline) or the over's (totals).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass

import numpy as np

EPS = 1e-6  # chances are kept inside (0.000001, 0.999999) so a log never sees 0

WORDS = {
    "log_loss": "Log loss: how surprised the predictions were by what happened. Lower is better; always saying 50% "
                "scores 0.693.",
    "brier": "Brier score: the average squared gap between the chance given and what happened (1 or 0). Lower is "
             "better; always 50% scores 0.250.",
    "accuracy": "Accuracy: how often the side given more than 50% won. It ignores how confident the chance was.",
    "calibration_error": "Calibration error: in groups of similar chances, how far the average chance was from how "
                         "often it happened, in points. 0 is perfectly honest.",
    "mae_runs": "Average miss in runs: how far the predicted total was from the real one, on average.",
    "bootstrap": "95% range: the log-loss gain over a baseline, recomputed on 2,000 reshuffled samples of the same "
                 "games; a range fully above zero means the gain is very unlikely to be luck.",
}


def clip(p: np.ndarray) -> np.ndarray:
    return np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)


def log_losses(y: np.ndarray, p: np.ndarray) -> np.ndarray:
    """Each game's log loss."""
    p = clip(p)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def log_loss(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean(log_losses(y, p)))


def brier(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean((np.asarray(p, dtype=float) - y) ** 2))


def accuracy(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean((np.asarray(p) >= 0.5) == (y == 1)))


def reliability(y: np.ndarray, p: np.ndarray, bins: int = 10) -> list[tuple[float, float, int, float, float]]:
    """Groups of similar chances: (from, to, games, average chance, how often it happened)."""
    p = np.asarray(p, dtype=float)
    edges = np.linspace(0, 1, bins + 1)
    out = []
    for low, high in itertools.pairwise(edges):
        inside = (p >= low) & ((p < high) if high < 1 else (p <= high))
        if inside.any():
            out.append((float(low), float(high), int(inside.sum()), float(p[inside].mean()), float(y[inside].mean())))
    return out


def calibration_error(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    """The games-weighted average gap between chance and outcome over the reliability groups."""
    groups = reliability(y, p, bins)
    total = sum(n for _, _, n, _, _ in groups)
    return float(sum(n * abs(mean_p - actual) for _, _, n, mean_p, actual in groups) / total) if total else 0.0


@dataclass(frozen=True)
class Gain:
    """How much better (lower) a model's log loss is than a baseline's on the same games, with its 95% range."""

    gain: float  # baseline log loss minus model log loss: above 0 means the model is better
    low: float
    high: float
    games: int

    @property
    def clearly_better(self) -> bool:
        return self.low > 0


def paired_bootstrap(model_losses: np.ndarray, baseline_losses: np.ndarray, level: float = 0.95,
                     draws: int = 2000, seed: int = 2027) -> Gain:
    """The model's log-loss gain over a baseline, with a range from resampling the same games for both."""
    diff = np.asarray(baseline_losses, dtype=float) - np.asarray(model_losses, dtype=float)
    n = len(diff)
    rng = np.random.default_rng(seed)
    means = np.empty(draws)
    for start in range(0, draws, 200):  # in chunks, to keep memory small
        count = min(200, draws - start)
        picks = rng.integers(0, n, size=(count, n))
        means[start:start + count] = diff[picks].mean(axis=1)
    tail = (1 - level) / 2
    return Gain(float(diff.mean()), float(np.quantile(means, tail)), float(np.quantile(means, 1 - tail)), n)


@dataclass(frozen=True)
class Range:
    """An average with its likely range, from resampling."""

    mean: float
    low: float
    high: float
    count: int

    @property
    def above_zero(self) -> bool:
        return self.count > 0 and self.low > 0


def bootstrap_mean(values: np.ndarray, level: float = 0.95, draws: int = 2000, seed: int = 2027) -> Range:
    """The average of these values, with a range from resampling them (2,000 draws, fixed seed)."""
    values = np.asarray(values, dtype=float)
    n = len(values)
    if n == 0:
        return Range(float("nan"), float("nan"), float("nan"), 0)
    rng = np.random.default_rng(seed)
    means = np.empty(draws)
    for start in range(0, draws, 200):  # in chunks, to keep memory small
        count = min(200, draws - start)
        means[start:start + count] = values[rng.integers(0, n, size=(count, n))].mean(axis=1)
    tail = (1 - level) / 2
    return Range(float(values.mean()), float(np.quantile(means, tail)), float(np.quantile(means, 1 - tail)), n)


def summary(y: np.ndarray, p: np.ndarray) -> dict[str, float]:
    return {"games": float(len(y)), "log_loss": log_loss(y, p), "brier": brier(y, p), "accuracy": accuracy(y, p),
            "calibration_error": calibration_error(y, p)}
