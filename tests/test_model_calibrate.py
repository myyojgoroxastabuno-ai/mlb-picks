"""Tests for calibration: honest chances, both sides adding to 1, and no harm on held-out games."""

import json

import numpy as np
import pytest

from src.model.calibrate import Calibrator, fit_calibrator, logistic, logit
from src.model.metrics import brier


def overconfident(n: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Games whose true chances sit near 50%, and a model that stretches them 2.5 times too far."""
    rng = np.random.default_rng(seed)
    true = logistic(rng.normal(0, 0.35, n))
    y = (rng.random(n) < true).astype(float)
    raw = logistic(2.5 * logit(true))
    return raw, y


def test_logit_and_logistic_undo_each_other():
    p = np.array([0.1, 0.5, 0.75])
    assert logistic(logit(p)) == pytest.approx(p)
    assert logit(0.5) == pytest.approx(0.0)


@pytest.mark.parametrize("method", ["sigmoid", "isotonic"])
def test_calibration_does_not_worsen_the_brier_score_on_held_out_games(method):
    raw_fit, y_fit = overconfident(4000, seed=1)
    raw_new, y_new = overconfident(4000, seed=2)  # games the calibration never saw
    calibrator = fit_calibrator(method, raw_fit, y_fit)
    assert brier(y_new, calibrator.apply(raw_new)) < brier(y_new, raw_new)


def test_sigmoid_finds_the_overconfidence():
    raw, y = overconfident(20000, seed=3)
    calibrator = fit_calibrator("sigmoid", raw, y)
    assert calibrator.a == pytest.approx(0.4, abs=0.06)  # 1 / 2.5
    assert "toward 50%" in calibrator.describe()
    assert calibrator.games == 20000


def test_chances_stay_between_0_and_1_and_both_sides_add_to_1():
    raw, y = overconfident(3000, seed=4)
    for method in ("sigmoid", "isotonic", "none"):
        calibrator = fit_calibrator(method, raw, y)
        extremes = np.array([0.0, 1e-12, 0.5, 1 - 1e-12, 1.0])
        home = calibrator.apply(extremes)
        assert np.all((home > 0) & (home < 1))
        away = 1 - home
        assert np.allclose(home + away, 1.0)


def test_a_calibrator_saved_as_json_gives_the_same_chances():
    raw, y = overconfident(3000, seed=5)
    for method in ("sigmoid", "isotonic"):
        calibrator = fit_calibrator(method, raw, y)
        again = Calibrator.from_dict(json.loads(json.dumps(calibrator.to_dict())))
        assert np.array_equal(again.apply(raw), calibrator.apply(raw))


def test_none_and_one_sided_outcomes_pass_chances_through():
    raw = np.array([0.3, 0.6])
    assert np.allclose(fit_calibrator("none", raw, np.array([0.0, 1.0])).apply(raw), raw)
    assert fit_calibrator("sigmoid", raw, np.array([1.0, 1.0])).method == "none"
    assert "No calibration" in Calibrator().describe()


def test_an_unknown_method_is_refused():
    with pytest.raises(ValueError, match="sigmoid, isotonic, none"):
        fit_calibrator("platt", np.array([0.5]), np.array([1.0]))
