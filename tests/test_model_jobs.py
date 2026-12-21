"""Tests for training end to end, the report, predictions and the model commands."""

from __future__ import annotations

import csv
from datetime import UTC, date, datetime

import numpy as np
import pytest

import manage
from src.config import load_config
from src.db import open_databases
from src.model.dataset import load_dataset
from src.model.jobs import models_table, train_job, training_seasons
from src.model.predict import (
    check_features,
    day_data,
    log_predictions,
    logged_chances,
    predict_data,
    predict_day,
    render,
)
from src.model.registry import Registry, RegistryError, load_model
from src.model.report import reliability_svg
from tests.model_helpers import SMALL_GRID, fake_dataset, feature_rows, store_dataset, store_features

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    """A project with made-up features for 2016-2025 (plus 2026 rows that must stay unread), trained once."""
    from tests.conftest import FAKE_SECRETS, REPO

    root = tmp_path_factory.mktemp("project")
    (root / "config").mkdir()
    for name in ("settings.toml", "secrets.example.toml"):
        (root / "config" / name).write_text((REPO / "config" / name).read_text(encoding="utf-8"), encoding="utf-8")
    (root / "config" / "secrets.toml").write_text(FAKE_SECRETS, encoding="utf-8")
    config = load_config(root, environ=SMALL_GRID)
    dbs = open_databases(config)
    data = fake_dataset(seasons=range(2016, 2026), games=300)
    store_dataset(dbs.history, data)
    store_features(dbs.history, feature_rows(2026, 5, elo_home_win_prob=0.99), version=data.feature_version)
    registry = Registry(root)
    result = train_job(config, dbs.history, registry, NOW)
    yield config, dbs, registry, result, data
    dbs.dispose()


def test_training_reads_2016_to_2025_only(trained):
    config, *_ = trained
    assert training_seasons(config) == list(range(2016, 2026))


def test_train_saves_a_candidate_a_report_and_the_walk_forward_chances(trained):
    config, _, _, result, data = trained
    entry = result.entry
    assert entry.status == "candidate" and entry.report == f"reports/model_report_{entry.version}.md"
    text = result.report.read_text(encoding="utf-8")
    for heading in ("## In plain words", "Success criterion 2", "## Log loss by season", "## By month",
                    "## By team", "## Calibration", "## Tuning", "## The candidate model"):
        assert heading in text
    assert "2020 (not counted)" in text and "2026" in text
    assert (config.root / "reports" / f"model_report_{entry.version}_reliability.svg").exists()
    with (config.root / entry.folder / "walk_forward.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == len(data.seasons_in(range(2019, 2026)))
    assert {r["season"] for r in rows} == {str(s) for s in range(2019, 2026)}
    assert all(0 < float(r[result.walk.winner]) < 1 for r in rows)
    assert "candidate" in models_table(Registry.load(config.root))
    assert result.summary().startswith(f"{entry.version} saved as a candidate")


def test_predictions_match_the_saved_model_and_give_reasons(trained):
    _, _, registry, result, data = trained
    saved = load_model(registry, result.entry)
    day = data.seasons_in([2025])
    one_day = day.take(day.dates == day.dates[0])
    predictions = predict_data(saved, one_day, {})
    assert [p.game_id for p in predictions] == one_day.game_ids
    assert np.allclose([p.home_chance for p in predictions], saved.chances(one_day))
    for p in predictions:
        assert p.chance("home") + p.chance("away") == pytest.approx(1.0)
        assert 1 <= len(p.reasons["home" if p.home_chance >= 0.5 else "away"]) <= 3
    text = render(one_day.dates[0].astype(object), result.entry, predictions)
    assert "Why" in text and "the home team" in text


def test_the_final_exam_season_stays_locked_for_predictions(trained):
    config, dbs, registry, *_ = trained
    from src.model.dataset import FinalExamLockedError

    with pytest.raises(FinalExamLockedError):
        predict_day(dbs.history, config.settings, registry, date(2026, 4, 1))
    assert len(day_data(dbs.history, config.settings, date(2026, 4, 1), final_done=True)) == 1


def test_a_model_refuses_features_it_did_not_learn_from(trained):
    _, _, _, result, data = trained
    other = data.take(np.array([0]))
    other.feature_version = "different00"
    with pytest.raises(RegistryError, match="features changed"):
        check_features(result.entry, other)


def test_predictions_are_logged_once(trained):
    _, dbs, registry, result, data = trained
    saved = load_model(registry, result.entry)
    one = data.seasons_in([2025]).take(np.array([0, 1]))
    predictions = predict_data(saved, one, {})
    assert log_predictions(dbs.live, predictions, "moneyline", "3pm", NOW) == 2
    log_predictions(dbs.live, predictions, "moneyline", "3pm", NOW)  # a repeat run keeps the first record
    logged = logged_chances(dbs.live, result.entry.version)
    assert logged == pytest.approx({p.game_id: p.home_chance for p in predictions})


def test_the_chart_is_a_readable_svg():
    rng = np.random.default_rng(3)
    p = rng.uniform(0.3, 0.7, 4000)
    y = (rng.random(4000) < p).astype(float)
    svg = reliability_svg("Test chart", [("Model", y, p), ("Elo + starters", y, np.clip(p + 0.05, 0, 1))])
    assert svg.startswith("<svg") and svg.rstrip().endswith("</svg>")
    assert "Perfectly honest" in svg and svg.count("<polyline") == 2 and "Elo + starters" in svg


def test_the_model_commands(trained, monkeypatch, capsys):
    config, _, _, result, _ = trained
    monkeypatch.setattr(manage, "ROOT", config.root)
    for name, value in SMALL_GRID.items():
        monkeypatch.setenv(name, value)
    assert manage.main(["models"]) == 0
    assert result.entry.version in capsys.readouterr().out
    assert manage.main(["train", "--final"]) == 1
    assert "comes with Phase 5" in capsys.readouterr().out
    assert manage.main(["promote", result.entry.version]) == 0
    assert "now the live moneyline model" in capsys.readouterr().out
    assert manage.main(["predict", "--date", "2025-04-01"]) == 0
    assert f"Model {result.entry.version} (live" in capsys.readouterr().out
    assert manage.main(["rollback"]) == 1  # nothing earlier to roll back to
    assert "nothing to roll back to" in capsys.readouterr().err


def test_load_dataset_still_refuses_2026_in_training(trained):
    config, dbs, *_ = trained
    from src.model.dataset import FinalExamLockedError

    with pytest.raises(FinalExamLockedError):
        load_dataset(dbs.history, config.settings, [2025, 2026])
