"""Tests for walk-forward training: no test season or 2026 ever reaches training or tuning."""

import numpy as np
import pytest

from src.config import load_config
from src.model import train
from src.model.dataset import market_columns
from src.model.train import (
    GBM,
    LeakError,
    Trainer,
    design,
    lightgbm_grid,
    model_inputs,
    train_candidate,
    walk_forward,
    windows,
)
from tests.model_helpers import fake_dataset

SMALL_GRID = {
    "PS5_MODEL_LIGHTGBM_NUM_LEAVES": "[3, 5]",
    "PS5_MODEL_LIGHTGBM_ROUNDS": "[20, 40]",
    "PS5_MODEL_LIGHTGBM_MIN_DATA_IN_LEAF": "[20]",
    "PS5_MODEL_LIGHTGBM_LAMBDA_L2": "[1.0]",
    "PS5_MODEL_LIGHTGBM_LEARNING_RATE": "0.1",
    "PS5_MODEL_LOGISTIC_PENALTIES": "[1.0, 100.0]",
}


@pytest.fixture(scope="module")
def settings(tmp_path_factory):
    import shutil

    from tests.conftest import FAKE_SECRETS, REPO

    folder = tmp_path_factory.mktemp("project")
    (folder / "config").mkdir()
    for name in ("settings.toml", "secrets.example.toml"):
        shutil.copy(REPO / "config" / name, folder / "config" / name)
    (folder / "config" / "secrets.toml").write_text(FAKE_SECRETS, encoding="utf-8")
    return load_config(folder, environ=SMALL_GRID).settings


@pytest.fixture(scope="module")
def data():
    return fake_dataset(seasons=range(2016, 2026), games=500)


@pytest.fixture(scope="module")
def result(data, settings):
    trainer = Trainer(data, settings)

    def market(seasons, moment):
        # made-up odds for 2025 only, every other game
        test = data.seasons_in(seasons)
        if 2025 not in seasons:
            return {}
        bump = 0.0 if moment == "3pm" else 0.01
        return {g: float(t) + bump for g, t in zip(test.game_ids[::2], test.extra["truth"][
            np.isin(data.seasons, seasons)][::2], strict=True)}

    wf = walk_forward(data, settings, market=market, trainer=trainer)
    candidate = train_candidate(trainer, wf.winner)
    return wf, candidate, trainer


def test_windows_for_a_season():
    w = windows(2019, 2016, 2026)
    assert w.tune_train == (2016, 2017) and w.tune == 2018 and w.train == (2016, 2017, 2018)
    exam = windows(2026, 2016, 2026)
    assert max(exam.train) == 2025 and exam.tune == 2025
    with pytest.raises(LeakError, match="No seasons to train on"):
        windows(2017, 2016, 2026)


def test_a_range_that_reaches_its_own_season_is_refused(data):
    with pytest.raises(LeakError):
        train._only(data, (2018, 2019), 2019)


def test_training_and_tuning_never_see_the_test_season_or_2026(result):
    wf, _, trainer = result
    assert [r.season for r in wf.runs] == [2019, 2020, 2021, 2022, 2023, 2024, 2025]
    assert trainer.seen, "the trainer should log every range it reads"
    for what, target, seasons in trainer.seen:
        assert all(s < target for s in seasons), (what, target, seasons)
        assert 2026 not in seasons
        if what.endswith("tuning"):
            assert seasons == (target - 1,)


def test_2020_is_shown_but_not_counted(result, settings):
    wf, _, _ = result
    assert {r.season: r.counted for r in wf.runs}[2020] is False
    assert len(wf.counted) == len(settings.success.dev_seasons) == 6


def test_chances_stay_between_0_and_1_and_both_sides_add_to_1(result):
    wf, _, _ = result
    for run in wf.runs:
        for name in ("lightgbm", "logistic", "home", "pythagorean", "elo_sp"):
            home = run.chances[name]
            assert np.all((home > 0) & (home < 1)), name
            assert np.allclose(home + (1 - home), 1.0)


def test_the_winner_has_the_lower_walk_forward_log_loss(result):
    wf, candidate, _ = result
    other = "logistic" if wf.winner == "lightgbm" else "lightgbm"
    assert wf.pooled[wf.winner] < wf.pooled[other]
    assert candidate.learner == wf.winner
    # the made-up truth follows Elo, the starters and the bullpens: both learners beat always-home
    assert wf.pooled["lightgbm"] < wf.pooled["home"] and wf.pooled["logistic"] < wf.pooled["home"]


def test_criterion_2_counts_seasons_and_needs_a_range_above_zero(result):
    wf, _, _ = result
    c2 = wf.criterion2
    assert c2.seasons == 6 and c2.needed == 4
    won = sum(train.log_loss(r.test.home_win, r.chances[wf.winner])
              < train.log_loss(r.test.home_win, r.chances["elo_sp"]) for r in wf.counted)
    assert c2.seasons_won == won
    assert c2.passed == (c2.gain.low > 0 and won >= 4)


def test_the_market_is_used_only_where_it_has_odds(result):
    wf, _, _ = result
    by_season = {r.season: r for r in wf.runs}
    assert np.isnan(by_season[2024].chances["market"]).all()
    priced = ~np.isnan(by_season[2025].chances["market"])
    assert priced.sum() == (len(by_season[2025].test) + 1) // 2
    assert np.nanmax(by_season[2025].chances["market_close"] - by_season[2025].chances["market"]) == pytest.approx(0.01)


def test_the_candidate_is_tuned_on_2025_and_trained_through_it(result):
    _, candidate, _ = result
    assert candidate.windows.tune == 2025 and max(candidate.windows.train) == 2025
    assert set(candidate.baselines) == {"home", "pythagorean", "elo_sp"}


def test_a_cut_lightgbm_model_equals_a_fresh_shorter_one(data, settings):
    trainer = Trainer(data, settings)
    setting = {"num_leaves": 3, "rounds": 20, "min_data_in_leaf": 20, "lambda_l2": 1.0}
    cut = trainer.gbm((2016, 2017), 2018, setting)
    part = data.seasons_in([2016, 2017])
    fresh = GBM(setting, model_inputs(data.columns)).fit(part, train.season_weights(part.seasons, 2017, 0.8),
                                                         settings)
    test = data.seasons_in([2018])
    assert np.array_equal(cut.predict(test), fresh.predict(test))


def test_inputs_add_home_minus_away_gaps(data):
    inputs = model_inputs(data.columns)
    assert inputs[: len(data.columns)] == data.columns
    assert "diff_sp_game_score" in inputs and "diff_elo_home_win_prob" not in inputs
    matrix = design(data, inputs)
    gap = matrix[:, inputs.index("diff_bp_fip_30d")]
    assert gap == pytest.approx(data.col("home_bp_fip_30d") - data.col("away_bp_fip_30d"))
    assert not any(c.startswith("temperature") for c in market_columns("moneyline"))


def test_the_grid_has_every_combination(settings):
    grid = lightgbm_grid(settings)
    assert len(grid) == 4 and {g["num_leaves"] for g in grid} == {3, 5}


def test_lightgbm_contributions_add_up_to_the_raw_chance(data, settings):
    model = Trainer(data, settings).gbm((2016, 2017), 2018, lightgbm_grid(settings)[0])
    test = data.seasons_in([2018])
    pushes = model.contributions(test)
    assert pushes.shape == (len(test), len(model.inputs) + 1)
    assert 1 / (1 + np.exp(-pushes.sum(axis=1))) == pytest.approx(model.predict(test))
    assert model.importance(5) and "LightGBM" in model.describe()
