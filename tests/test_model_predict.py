"""Tests for src/model/predict.py's live part: today's games get exactly the features training used."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest

from src.features.build import build_day
from src.model.explain import GameNames
from src.model.predict import live_dataset, predict_games
from src.model.registry import Registry
from tests.features_helpers import fake_season
from tests.pipeline_helpers import VERSION, write_constant_model


@pytest.fixture
def season():
    return fake_season(days=30)


def names_for(games) -> dict[str, GameNames]:
    return {g.game_id: GameNames({"away": "Away", "home": "Home"}, {"away": "a", "home": "b"}) for g in games}


def test_live_features_match_the_features_training_used(project, config, season):
    write_constant_model(project, config.settings)
    results, lookups = season
    day = results[-1].info.us_date
    todays = [r.info for r in results if r.info.us_date == day]
    registry = Registry.load(project)
    live = predict_games(config.settings, results, lookups, registry, registry.get(VERSION), todays, names_for(todays))
    training = {g.game_id: values for g, values in build_day(config, results, lookups, day)}
    assert set(live.features) == set(training) == {g.game_id for g in todays}
    for game_id, values in live.features.items():
        assert values, "every game keeps the features its chance came from"
        for column, value in values.items():
            expected = training[game_id].get(column)
            if expected is None or (isinstance(expected, float) and math.isnan(expected)):
                assert value is None, column
            else:
                assert value == pytest.approx(expected, rel=1e-5), column
    assert all(p.home_chance == pytest.approx(0.65) and p.version == VERSION for p in live.predictions.values())


def test_live_chances_carry_the_models_reasons(project, config, season):
    write_constant_model(project, config.settings, elo_weight=1.0)
    results, lookups = season
    day = results[-1].info.us_date
    todays = [r.info for r in results if r.info.us_date == day]
    registry = Registry.load(project)
    live = predict_games(config.settings, results, lookups, registry, registry.get(VERSION), todays, names_for(todays))
    assert len({round(p.home_chance, 6) for p in live.predictions.values()}) > 1  # Elo moves each game's chance
    for p in live.predictions.values():
        favoured = "home" if p.home_chance > 0.65 else "away"
        assert p.reasons[favoured] and all("Elo" in r or "elo" in r for r in p.reasons[favoured])


def test_results_from_the_same_date_are_never_used(project, config, season):
    """A doubleheader's game 1, finished before game 2 starts, still isn't known at 3 PM Manila."""
    write_constant_model(project, config.settings)
    results, lookups = season
    day = results[-1].info.us_date
    todays = [r.info for r in results if r.info.us_date == day]
    registry = Registry.load(project)
    entry = registry.get(VERSION)
    with_today = predict_games(config.settings, results, lookups, registry, entry, todays, names_for(todays))
    without = predict_games(config.settings, [r for r in results if r.info.us_date < day], lookups, registry, entry,
                            todays, names_for(todays))
    assert with_today.features == without.features


def test_one_date_at_a_time_and_nothing_to_do_is_fine(project, config, season):
    write_constant_model(project, config.settings)
    results, lookups = season
    registry = Registry.load(project)
    entry = registry.get(VERSION)
    assert predict_games(config.settings, results, lookups, registry, entry, [], {}).predictions == {}
    one, two = results[-1].info, results[-1].info
    two = replace(two, game_id="X", us_date=one.us_date + timedelta(days=1))
    with pytest.raises(ValueError, match="one US date"):
        predict_games(config.settings, results, lookups, registry, entry, [one, two], names_for([one, two]))


def test_the_live_table_has_no_results(season):
    results, _ = season
    games = [r.info for r in results[-3:]]
    values = {g.game_id: {"a": 1.0, "b": None} for g in games}
    data = live_dataset(games, values, ["a", "b"], "fv")
    assert data.X.shape == (3, 2) and np.isnan(data.X[:, 1]).all() and (data.X[:, 0] == 1.0).all()
    assert data.game_ids == [g.game_id for g in games]
