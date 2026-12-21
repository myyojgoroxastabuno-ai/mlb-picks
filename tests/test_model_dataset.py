"""Tests for the model's dataset: the final-exam season stays locked, ties and 7-inning games drop out."""

import numpy as np
import pytest
from sqlalchemy import create_engine

from src.model.dataset import (
    MONEYLINE,
    TOTAL,
    FinalExamLockedError,
    NoFeaturesError,
    load_dataset,
    market_columns,
)
from tests.model_helpers import fake_dataset, feature_rows, store_features


@pytest.fixture
def engine(tmp_path):
    return create_engine(f"sqlite:///{tmp_path / 'mlb.db'}")


def test_weather_is_for_totals_only():
    assert "temperature_c" in market_columns(TOTAL)
    assert "temperature_c" not in market_columns(MONEYLINE)
    assert "elo_home_win_prob" in market_columns(MONEYLINE)


def test_the_final_exam_season_is_locked_until_final(engine, config):
    store_features(engine, feature_rows(2025, 3) + feature_rows(2026, 3))
    with pytest.raises(FinalExamLockedError, match="2026 is the final exam"):
        load_dataset(engine, config.settings, [2025, 2026])
    data = load_dataset(engine, config.settings, [2025])
    assert set(data.seasons) == {2025}
    exam = load_dataset(engine, config.settings, [2026], final=True)
    assert set(exam.seasons) == {2026}


def test_the_query_never_returns_other_seasons(engine, config):
    store_features(engine, feature_rows(2024, 4) + feature_rows(2025, 4) + feature_rows(2026, 4))
    data = load_dataset(engine, config.settings, [2024])
    assert len(data) == 4
    assert all(g.startswith("T2024") for g in data.game_ids)


def test_ties_leave_moneyline_and_seven_inning_games_leave_totals(engine, config):
    rows = feature_rows(2024, 4)
    rows[0].update(home_runs=3, away_runs=3)  # a tie (a suspended game never finished)
    rows[1].update(scheduled_innings=7)
    store_features(engine, rows)
    moneyline = load_dataset(engine, config.settings, [2024])
    assert len(moneyline) == 3 and not np.isnan(moneyline.home_win).any()
    totals = load_dataset(engine, config.settings, [2024], market=TOTAL)
    assert len(totals) == 3 and set(totals.scheduled_innings) == {9}
    assert moneyline.X.shape == (3, len(market_columns(MONEYLINE)))


def test_rows_come_in_date_order_with_their_numbers(engine, config):
    rows = feature_rows(2024, 3)
    rows[2]["elo_home_win_prob"] = 0.61
    rows[1]["home_sp_game_score"] = None  # unknown stays unknown
    store_features(engine, list(reversed(rows)))
    data = load_dataset(engine, config.settings, [2024])
    assert data.game_ids == ["T202400000", "T202400001", "T202400002"]
    assert data.col("elo_home_win_prob")[2] == pytest.approx(0.61)
    assert np.isnan(data.col("home_sp_game_score")[1])
    assert data.feature_version == "testversion1"
    assert list(data.months) == [4, 4, 4]


def test_missing_or_mixed_features_are_explained(engine, config):
    with pytest.raises(NoFeaturesError, match="build-features"):
        load_dataset(engine, config.settings, [2024])
    store_features(engine, feature_rows(2024, 2))
    store_features(engine, feature_rows(2023, 2), version="other")
    with pytest.raises(NoFeaturesError, match="mixes feature versions"):
        load_dataset(engine, config.settings, [2023, 2024])
    with pytest.raises(NoFeaturesError, match="No features stored for 2019"):
        load_dataset(engine, config.settings, [2019])


def test_take_and_seasons_in_keep_rows_together():
    data = fake_dataset(seasons=[2016, 2017], games=10)
    part = data.seasons_in([2017])
    assert len(part) == 10 and set(part.seasons) == {2017}
    assert part.game_ids == data.game_ids[10:]
    assert np.array_equal(part.X, data.X[10:], equal_nan=True)
    picked = data.take(np.array([0, 5]))
    assert picked.game_ids == [data.game_ids[0], data.game_ids[5]]


def test_games_without_a_result_load_only_for_predicting(engine, config):
    rows = feature_rows(2024, 3)
    rows[2].update(home_runs=None, away_runs=None, home_win=None)  # not played yet
    store_features(engine, rows)
    assert len(load_dataset(engine, config.settings, [2024])) == 2
    upcoming = load_dataset(engine, config.settings, [2024], results_only=False)
    assert len(upcoming) == 3 and np.isnan(upcoming.home_win[2]) and np.isnan(upcoming.home_runs[2])
