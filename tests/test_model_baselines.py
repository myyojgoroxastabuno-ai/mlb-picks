"""Tests for the baselines and the logistic regression challenger."""

import json
import math

import numpy as np
import pytest

from src.model import baselines
from src.model.baselines import (
    ELO_PER_GAME_SCORE,
    ELO_TO_LOGIT,
    HomeRate,
    elo_sp,
    fit_baselines,
    from_dict,
    logistic_challenger,
    pair_diff,
    season_weights,
)
from src.model.metrics import log_loss
from tests.model_helpers import fake_dataset


@pytest.fixture(scope="module")
def data():
    return fake_dataset(seasons=range(2016, 2020), games=1500)


def test_season_weights_shrink_by_season_back():
    assert season_weights(np.array([2018, 2017, 2016]), 2018, 0.8) == pytest.approx([1.0, 0.8, 0.64])


def test_pair_diff_is_home_minus_away(data):
    assert pair_diff(data, "bp_fip_30d") == pytest.approx(data.col("home_bp_fip_30d") - data.col("away_bp_fip_30d"))


def test_the_home_baseline_gives_the_training_home_rate(data):
    weights = np.ones(len(data))
    home = HomeRate().fit(data, weights)
    assert home.rate == pytest.approx(np.mean(data.home_win))
    assert np.all(home.predict(data) == home.rate)
    assert "home team" in home.describe()


def test_the_starter_adjustment_follows_fivethirtyeight(data):
    one = data.take(np.array([0]))
    col = {name: one.col(name)[0] for name in one.columns}
    expected = ELO_TO_LOGIT * ELO_PER_GAME_SCORE * (
        (col["home_sp_game_score"] - col["home_rotation_game_score"])
        - (col["away_sp_game_score"] - col["away_rotation_game_score"]))
    if math.isnan(expected):
        expected = 0.0
    assert baselines._sp_adjust(one)[0] == pytest.approx(expected)
    assert pytest.approx(math.log(10) / 400) == ELO_TO_LOGIT


def test_better_information_scores_better(data):
    train, test = data.seasons_in([2016, 2017, 2018]), data.seasons_in([2019])
    weights = season_weights(train.seasons, 2018, 0.8)
    fitted = fit_baselines(train, weights)
    challenger = logistic_challenger(1.0).fit(train, weights)
    losses = {name: log_loss(test.home_win, model.predict(test)) for name, model in fitted.items()}
    losses["logistic"] = log_loss(test.home_win, challenger.predict(test))
    truth = log_loss(test.home_win, test.extra["truth"][np.isin(data.seasons, [2019])])
    # the made-up truth uses Elo, the starters and the bullpens: the challenger sees all three
    assert losses["logistic"] < losses["elo_sp"] < losses["home"]
    assert truth < losses["logistic"]


def test_unknown_values_get_the_training_average(data):
    train = data.seasons_in([2016, 2017])
    model = logistic_challenger(1.0).fit(train, np.ones(len(train)))
    one = train.take(np.array([0]))
    one.X = np.full_like(one.X, np.nan)
    one.X[:, one.columns.index("elo_home_win_prob")] = 0.5
    chance = model.predict(one)[0]
    assert 0 < chance < 1 and np.isfinite(chance)


def test_a_bigger_penalty_shrinks_the_weights(data):
    train = data.seasons_in([2016, 2017])
    weights = np.ones(len(train))
    loose = logistic_challenger(1.0).fit(train, weights)
    tight = logistic_challenger(1e5).fit(train, weights)
    assert np.abs(tight.coef).sum() < np.abs(loose.coef).sum() / 5


def test_saved_models_give_exactly_the_same_chances(data):
    train = data.seasons_in([2016, 2017])
    weights = np.ones(len(train))
    for model in [*fit_baselines(train, weights).values(), logistic_challenger(10.0).fit(train, weights)]:
        again = from_dict(json.loads(json.dumps(model.to_dict())))
        assert np.array_equal(again.predict(data), model.predict(data))


def test_contributions_add_up_to_the_chance(data):
    train = data.seasons_in([2016, 2017])
    model = logistic_challenger(1.0).fit(train, np.ones(len(train)))
    pushes = model.contributions(data)
    assert pushes.shape == (len(data), len(model.inputs))
    rebuilt = 1 / (1 + np.exp(-(model.intercept + pushes.sum(axis=1))))
    assert rebuilt == pytest.approx(model.predict(data))
    assert "Logistic regression" in model.describe()
    assert elo_sp().inputs == ("elo", "sp_adjust")
