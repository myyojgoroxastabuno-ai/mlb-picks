"""Tests for the metrics: worked examples and the paired bootstrap."""

import math

import numpy as np
import pytest

from src.model.metrics import (
    WORDS,
    accuracy,
    brier,
    calibration_error,
    log_loss,
    paired_bootstrap,
    reliability,
    summary,
)


def test_worked_examples():
    y = np.array([1.0, 0.0])
    assert log_loss(y, np.array([0.5, 0.5])) == pytest.approx(math.log(2))  # 0.693, the coin flip
    assert log_loss(y, np.array([0.8, 0.3])) == pytest.approx(-(math.log(0.8) + math.log(0.7)) / 2)
    assert brier(y, np.array([0.8, 0.3])) == pytest.approx((0.04 + 0.09) / 2)
    assert accuracy(y, np.array([0.8, 0.6])) == pytest.approx(0.5)


def test_a_certain_wrong_chance_is_costly_but_finite():
    assert math.isfinite(log_loss(np.array([1.0]), np.array([0.0])))


def test_reliability_groups_similar_chances():
    y = np.array([1, 0, 1, 1, 0], dtype=float)
    p = np.array([0.12, 0.18, 0.55, 0.58, 0.95])
    groups = reliability(y, p, bins=10)
    assert [(round(low, 1), n) for low, _, n, _, _ in groups] == [(0.1, 2), (0.5, 2), (0.9, 1)]
    assert groups[1][3] == pytest.approx(0.565) and groups[1][4] == pytest.approx(1.0)


def test_calibration_error_is_zero_for_honest_chances():
    p = np.repeat([0.3, 0.7], 10)
    y = np.concatenate([np.repeat([1.0, 0, 0], [3, 7, 0]), np.repeat([1.0, 0], [7, 3])])
    assert calibration_error(y, p) == pytest.approx(0.0)
    assert calibration_error(y, np.full(20, 0.9)) == pytest.approx(0.4)


def test_the_bootstrap_range_is_above_zero_only_for_a_real_gain():
    rng = np.random.default_rng(1)
    y = (rng.random(3000) < 0.6).astype(float)
    good, coin = np.full(3000, 0.6), np.full(3000, 0.5)
    gain = paired_bootstrap(-(y * np.log(good) + (1 - y) * np.log(1 - good)), np.full(3000, math.log(2)))
    assert gain.clearly_better and gain.low < gain.gain < gain.high
    same = paired_bootstrap(np.full(3000, math.log(2)), -(y * np.log(coin) + (1 - y) * np.log(1 - coin)))
    assert same.gain == pytest.approx(0.0) and not same.clearly_better
    assert gain == paired_bootstrap(-(y * np.log(good) + (1 - y) * np.log(1 - good)), np.full(3000, math.log(2)))


def test_summary_and_plain_words():
    y = np.array([1.0, 0.0, 1.0])
    out = summary(y, np.array([0.6, 0.4, 0.7]))
    assert out["games"] == 3 and set(out) == {"games", "log_loss", "brier", "accuracy", "calibration_error"}
    assert all(text.endswith(".") for text in WORDS.values())
