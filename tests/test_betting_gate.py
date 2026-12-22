"""The go-live gate: NOT YET when any bar fails, PASS only when all four pass, profit never decides."""

from __future__ import annotations

import numpy as np
import pytest

from src.betting.backtest import Calibration
from src.betting.gate import NOT_YET, PASS, GateData, evaluate
from src.config import Config


def passing(**changes: object) -> GateData:
    """Paper-test data that clears every bar."""
    rng = np.random.default_rng(3)
    values: dict[str, object] = {
        "source": "a made-up paper test",
        "lean_clvs": list(0.006 + rng.normal(0, 0.02, 1500)),
        "book_clvs": list(0.012 + rng.normal(0, 0.04, 220)),
        "calibration": Calibration(720, 0.585, 0.571),
        "game_days": 56, "on_time_days": 55, "games": 720, "games_with_close": 700, "incidents": 0,
        "units": list(rng.choice([0.95, -1.0], 150)),
    }
    values.update(changes)
    return GateData(**values)  # type: ignore[arg-type]


def test_every_bar_passing_says_pass(config: Config) -> None:
    result = evaluate(passing(), config.settings)
    assert [b.passed for b in result.bars] == [True, True, True, True]
    assert result.verdict == PASS
    text = result.render()
    assert text.startswith("Go-live gate on a made-up paper test: PASS")
    assert "You make the final call" in text


@pytest.mark.parametrize(("changes", "failed"), [
    ({"lean_clvs": [0.001, -0.002, 0.003, -0.001] * 50}, "a"),  # the range reaches below zero
    ({"book_clvs": list(0.02 + np.random.default_rng(1).normal(0, 0.01, 99))}, "b"),  # only 99 prices
    ({"book_clvs": []}, "b"),
    ({"calibration": Calibration(720, 0.60, 0.565)}, "c"),  # a 3.5-point gap
    ({"on_time_days": 52}, "d"),  # 93% on time
    ({"games_with_close": 640}, "d"),  # 89% closing prices
    ({"incidents": 1}, "d"),
])
def test_any_failing_bar_says_not_yet(config: Config, changes: dict[str, object], failed: str) -> None:
    result = evaluate(passing(**changes), config.settings)
    assert result.verdict == NOT_YET
    assert [b.key for b in result.bars if not b.passed] == [failed]
    assert f"NOT YET: ({failed}) did not pass" in result.render()
    assert "Part C of docs/master-prompt.md" in result.render()


def test_the_calibration_bar_allows_exactly_three_points(config: Config) -> None:
    assert evaluate(passing(calibration=Calibration(720, 0.60, 0.57)), config.settings).bars[2].passed
    assert not evaluate(passing(calibration=Calibration(720, 0.60, 0.5699)), config.settings).bars[2].passed


def test_profit_never_decides_but_a_big_loss_asks_for_a_bug_hunt(config: Config) -> None:
    losing = evaluate(passing(units=[-1.0] * 120 + [0.95] * 30), config.settings)
    assert losing.verdict == PASS  # profit is shown, never a bar
    assert losing.profit.mean < -0.15
    assert "look for a bug before anything else" in losing.render()


def test_a_backtest_can_only_rehearse(config: Config) -> None:
    result = evaluate(passing(book_clvs=None, on_time_days=None, incidents=None), config.settings)
    assert result.verdict == NOT_YET
    assert [b.mark for b in result.bars] == ["pass", "can't measure here", "pass", "can't measure here"]
    text = result.render()
    assert "a backtest has no prices typed in from my book" in text
    assert "NOT YET: (b) and (d) can't be measured on this data; only the paper test can pass the gate." in text
    assert "did not pass" not in text  # nothing measured failed
    both = evaluate(passing(book_clvs=None, incidents=None, on_time_days=None,
                            calibration=Calibration(720, 0.62, 0.55)), config.settings).render()
    assert "NOT YET: (c) did not pass." in both and "(b) and (d) can't be measured" in both
