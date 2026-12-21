"""Tests for the reasons: 2 or 3 readable sentences that point the right way."""

import numpy as np
import pytest

from src.model.explain import GameNames, family_of, pushes_by_feature, reasons, row_values, sentence
from src.model.train import Trainer, lightgbm_grid
from tests.model_helpers import fake_dataset

NAMES = GameNames(teams={"away": "Boston Red Sox", "home": "New York Yankees"},
                  starters={"away": "Sale", "home": "Cole"})


def test_inputs_map_back_to_their_feature():
    assert family_of("home_sp_game_score") == ("sp_game_score", "home")
    assert family_of("diff_bp_fip_30d") == ("bp_fip_30d", None)
    assert family_of("elo_home_win_prob") == ("elo_home_win_prob", None)
    assert family_of("elo") == ("elo_home_win_prob", None)  # the logistic regression's Elo input
    assert family_of("sp_k_rate_season") == ("sp_k_rate_season", None)


def test_pushes_add_up_by_feature():
    pushes = pushes_by_feature([0.1, 0.2, -0.05, 0.3], ["home_sp_game_score", "away_sp_game_score",
                                                       "diff_sp_game_score"])
    assert pushes == {"sp_game_score": pytest.approx(0.25)}  # the 4th value, LightGBM's start, is left out


def test_sentences_name_both_sides():
    values = {"home_bp_fip_30d": 3.1, "away_bp_fip_30d": 4.35, "home_sp_game_score": 61.0,
              "away_sp_game_score": 52.0, "home_sp_throws_left": 0.0, "away_sp_throws_left": 1.0,
              "home_off_woba_vs_hand_60d": 0.335, "away_off_woba_vs_hand_60d": 0.301}
    assert sentence("bp_fip_30d", "home", values, NAMES) == (
        "New York Yankees' bullpen has a 3.10 FIP over the last 30 days (Boston Red Sox: 4.35)")
    assert sentence("sp_game_score", "home", values, NAMES) == "Cole's recent starts rate 61 on game score (Sale: 52)"
    # the Yankees face Sale, a left-hander
    assert sentence("off_woba_vs_hand_60d", "home", values, NAMES).startswith(
        "New York Yankees hits .335 (wOBA) against left-handed starters")


def test_flags_are_reasons_only_when_yes():
    assert sentence("park_dome", "home", {"park_dome": 0.0}, NAMES) is None
    assert sentence("park_dome", "home", {"park_dome": 1.0}, NAMES) == "The game is under a dome"
    assert sentence("season_part", "home", {"season_part": 1.0}, NAMES) is None
    assert sentence("season_part", "home", {"season_part": 2.0}, NAMES) == "It's late in the season"
    assert sentence("pitch_clock_era", "home", {"pitch_clock_era": 1.0}, NAMES) is None
    values = {"home_sp_opener": 0.0, "away_sp_opener": 1.0}
    assert sentence("sp_opener", "home", values, NAMES).startswith("Sale looks like an opener")
    assert sentence("sp_opener", "home", {"home_sp_opener": 0.0, "away_sp_opener": 0.0}, NAMES) is None


def test_run_difference_reads_with_a_sign():
    values = {"home_run_diff_l10": 0.56, "away_run_diff_l10": -0.8}
    assert sentence("run_diff_l10", "home", values, NAMES) == (
        "New York Yankees' run difference is +0.56 a game over its last 10 (Boston Red Sox: -0.80)")


def test_a_sample_game_gets_2_or_3_readable_reasons(config):
    data = fake_dataset(seasons=range(2016, 2019), games=400)
    settings = config.settings
    model = Trainer(data, settings).gbm((2016, 2017), 2018, {**lightgbm_grid(settings)[0], "rounds": 60})
    test = data.seasons_in([2018])
    pushes = model.contributions(test)
    for i in range(5):
        values = row_values(test.columns, test.X[i])
        side = "home" if model.predict(test.take(np.array([i])))[0] >= 0.5 else "away"
        found = reasons(pushes[i], model.inputs, values, side, NAMES)
        assert 2 <= len(found) <= 3, found
        assert all(text[0].isupper() and "{" not in text and "nan" not in text for text in found)


def test_reasons_only_use_pushes_toward_the_side():
    inputs = ["home_bp_fip_30d", "away_bp_fip_30d", "elo_home_win_prob"]
    values = {"home_bp_fip_30d": 3.1, "away_bp_fip_30d": 4.35, "elo_home_win_prob": 0.58}
    toward_home = [0.2, 0.0, 0.1, 0.0]
    assert len(reasons(toward_home, inputs, values, "home", NAMES)) == 2
    assert reasons(toward_home, inputs, values, "away", NAMES) == []
    assert reasons(toward_home, inputs, values, "home", NAMES, most=1)[0].startswith("New York Yankees' bullpen")
