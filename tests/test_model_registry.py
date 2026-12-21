"""Tests for saved models: exact reloads, promotion rules and rollback."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import numpy as np
import pytest

from src.config import load_config
from src.model.registry import (
    Registry,
    RegistryError,
    challenger_check,
    load_model,
    paper_test_running,
    promote,
    rollback,
    save_candidate,
)
from src.model.train import Trainer, train_candidate, walk_forward
from tests.model_helpers import SMALL_GRID, fake_dataset

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
TODAY = date(2026, 12, 21)


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    """Two candidates from a small walk-forward on made-up games (module-wide: training takes a few seconds)."""
    from tests.conftest import FAKE_SECRETS, REPO

    folder = tmp_path_factory.mktemp("project")
    (folder / "config").mkdir()
    for name in ("settings.toml", "secrets.example.toml"):
        (folder / "config" / name).write_text((REPO / "config" / name).read_text(encoding="utf-8"), encoding="utf-8")
    (folder / "config" / "secrets.toml").write_text(FAKE_SECRETS, encoding="utf-8")
    settings = load_config(folder, environ=SMALL_GRID).settings
    data = fake_dataset(seasons=range(2016, 2026), games=300)
    trainer = Trainer(data, settings)
    wf = walk_forward(data, settings, trainer=trainer)
    first = train_candidate(trainer, "lightgbm")
    second = train_candidate(trainer, "logistic")
    return folder, data, wf, first, second


def settings_with(folder, **env):
    return load_config(folder, environ={**SMALL_GRID, **env}).settings


@pytest.fixture
def registry(trained, tmp_path):
    _, data, wf, first, second = trained
    reg = Registry(tmp_path)
    save_candidate(reg, first, wf, data, "moneyline", NOW)
    save_candidate(reg, second, wf, data, "moneyline", NOW)
    return reg


def test_a_saved_model_gives_exactly_the_same_chances(trained, registry):
    _, data, _, first, second = trained
    test = data.seasons_in([2025])
    for entry, candidate in zip(registry.entries, (first, second), strict=True):
        saved = load_model(Registry.load(registry.root), entry)
        assert np.array_equal(saved.chances(test), candidate.chances(test))
        assert np.array_equal(saved.baselines["elo_sp"].predict(test), candidate.baselines["elo_sp"].predict(test))


def test_the_registry_records_what_the_model_learned_from(registry):
    entry = registry.entries[0]
    assert entry.version == "ml-20261221-1" and registry.entries[1].version == "ml-20261221-2"
    assert entry.status == "candidate" and entry.trained_seasons == [2016, 2025]
    assert entry.tuned_on == 2025 and entry.trained_through.startswith("2025-")
    assert entry.feature_version == "testversion1" and "diff_sp_game_score" in entry.inputs
    assert entry.walk_forward["criterion_2"]["seasons"] == 6
    raw = json.loads(registry.path.read_text(encoding="utf-8"))
    assert [m["version"] for m in raw["models"]] == ["ml-20261221-1", "ml-20261221-2"]
    assert (registry.root / "models" / "ml-20261221-1" / "model.txt").exists()
    assert (registry.root / "models" / "ml-20261221-2" / "model.json").exists()


def test_the_first_model_may_always_go_live(trained, registry):
    folder = trained[0]
    settings = settings_with(folder, PS5_PAPER_TEST_START_DATE="2026-12-01")
    message = promote(registry, "ml-20261221-1", settings, TODAY, NOW)
    assert "now the live moneyline model" in message
    assert Registry.load(registry.root).live().version == "ml-20261221-1"


def test_the_model_is_frozen_during_the_paper_test(trained, registry):
    folder = trained[0]
    promote(registry, "ml-20261221-1", settings_with(folder), TODAY, NOW)
    running = settings_with(folder, PS5_PAPER_TEST_START_DATE="2026-12-01")
    assert paper_test_running(running, TODAY)
    with pytest.raises(RegistryError, match="frozen"):
        promote(registry, "ml-20261221-2", running, TODAY, NOW)
    assert registry.live().version == "ml-20261221-1"


def test_after_the_paper_test_a_changed_model_starts_a_fresh_one(trained, registry):
    folder = trained[0]
    promote(registry, "ml-20261221-1", settings_with(folder), TODAY, NOW)
    ended = settings_with(folder, PS5_PAPER_TEST_START_DATE="2026-09-01")  # 8 weeks ended in October
    assert not paper_test_running(ended, TODAY)
    message = promote(registry, "ml-20261221-2", ended, TODAY, NOW)
    assert "fresh paper test" in message
    assert registry.get("ml-20261221-1").status == "retired"


def test_in_live_mode_a_challenger_must_beat_the_logged_chances(trained, registry):
    folder = trained[0]
    promote(registry, "ml-20261221-1", settings_with(folder), TODAY, NOW)
    live = settings_with(folder, PS5_PROJECT_MODE="live")
    with pytest.raises(RegistryError, match="no comparison could be made"):
        promote(registry, "ml-20261221-2", live, TODAY, NOW)
    games = {f"G{i}": float(i % 2) for i in range(1000)}
    dates = {g: date(2027, 5, 1) for g in games}
    logged = dict.fromkeys(games, 0.5)
    better = {g: 0.6 if y else 0.4 for g, y in games.items()}
    lost = challenger_check(games, logged, dict.fromkeys(games, 0.5), dates, date(2027, 4, 1), 1000)
    with pytest.raises(RegistryError, match="isn't promoted"):
        promote(registry, "ml-20261221-2", live, TODAY, NOW, lost)
    won = challenger_check(games, logged, better, dates, date(2027, 4, 1), 1000)
    assert won.won and won.games == 1000
    assert "It won" in promote(registry, "ml-20261221-2", live, TODAY, NOW, won)


def test_a_challenger_that_trained_on_the_games_or_has_too_few_cannot_win():
    games = {f"G{i}": float(i % 2) for i in range(10)}
    dates = {g: date(2027, 5, 1) for g in games}
    better = {g: 0.6 if y else 0.4 for g, y in games.items()}
    peeked = challenger_check(games, dict.fromkeys(games, 0.5), better, dates, date(2027, 6, 1), 10)
    assert not peeked.trained_before and not peeked.won
    few = challenger_check(games, dict.fromkeys(games, 0.5), better, dates, date(2027, 4, 1), 1000)
    assert few.games == 10 and not few.won


def test_rollback_restores_the_previous_model_and_its_exact_chances(trained, registry):
    folder, data, _, _, _ = trained
    settings = settings_with(folder)
    test = data.seasons_in([2025])
    promote(registry, "ml-20261221-1", settings, TODAY, NOW)
    before = load_model(registry, registry.live()).chances(test)
    promote(registry, "ml-20261221-2", settings, TODAY, datetime(2026, 12, 21, 11, tzinfo=UTC))
    assert not np.array_equal(load_model(registry, registry.live()).chances(test), before)
    message = rollback(registry, "moneyline", settings, TODAY, datetime(2026, 12, 21, 12, tzinfo=UTC))
    assert "ml-20261221-1 is the live moneyline model again" in message
    again = Registry.load(registry.root)
    assert again.live().version == "ml-20261221-1"
    assert np.array_equal(load_model(again, again.live()).chances(test), before)
    with pytest.raises(RegistryError, match="Only a candidate"):
        promote(again, "ml-20261221-2", settings, TODAY, NOW)


def test_rollback_needs_an_earlier_live_model(trained, registry):
    settings = settings_with(trained[0])
    with pytest.raises(RegistryError, match="no live"):
        rollback(registry, "moneyline", settings, TODAY, NOW)
    promote(registry, "ml-20261221-1", settings, TODAY, NOW)
    with pytest.raises(RegistryError, match="nothing to roll back to"):
        rollback(registry, "moneyline", settings, TODAY, NOW)


def test_unknown_versions_and_broken_files_are_explained(registry):
    with pytest.raises(RegistryError, match="No model 'ml-1999'"):
        registry.get("ml-1999")
    registry.path.write_text("{not json", encoding="utf-8")
    with pytest.raises(RegistryError, match=r"git checkout models/registry\.json"):
        Registry.load(registry.root)
