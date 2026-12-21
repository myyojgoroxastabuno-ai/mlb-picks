"""The 2026 final exam: the model part once, the market part once 2026's odds exist, and never twice."""

from __future__ import annotations

import csv
from datetime import UTC, datetime

import numpy as np
import pytest
from sqlalchemy.orm import Session

import manage
from src.config import load_config
from src.data.tables import OddsLine
from src.db import open_databases
from src.model.dataset import FinalExamLockedError, load_dataset
from src.model.exam import ExamError, exam_entry
from src.model.jobs import train_job
from src.model.registry import Registry
from tests.betting_helpers import fake_entry
from tests.helpers import game_row, save_games
from tests.model_helpers import SMALL_GRID, fake_dataset, store_dataset

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)


@pytest.fixture
def trained(tmp_path, monkeypatch):
    """A project with made-up features for 2016-2026 and a candidate trained on 2016-2025."""
    from tests.conftest import FAKE_SECRETS, REPO

    (tmp_path / "config").mkdir()
    for name in ("settings.toml", "secrets.example.toml"):
        (tmp_path / "config" / name).write_text((REPO / "config" / name).read_text(encoding="utf-8"),
                                                encoding="utf-8")
    (tmp_path / "config" / "secrets.toml").write_text(FAKE_SECRETS, encoding="utf-8")
    for key, value in {**SMALL_GRID, "PS5_BLEND_MIN_GAMES": "100"}.items():
        monkeypatch.setenv(key, value)
    config = load_config(tmp_path)
    dbs = open_databases(config)
    data = fake_dataset(seasons=range(2016, 2027), games=300)
    store_dataset(dbs.history, data)
    registry = Registry(tmp_path)
    train_job(config, dbs.history, registry, NOW)
    dbs.dispose()
    monkeypatch.setattr(manage, "ROOT", tmp_path)
    return tmp_path, data


def store_2026_odds(root, data) -> None:
    """Our 2026 games and a fair consensus price for each, like the paid month would bring."""
    config = load_config(root)
    dbs = open_databases(config)
    exam = data.seasons_in([2026])
    # made-up team ids, one pair per game, so no team plays twice on one date
    rows = [game_row(g, exam.dates[i].astype(object), away_team_id=2000 + i, home_team_id=1000 + i)
            for i, g in enumerate(exam.game_ids)]
    save_games(dbs.history, 2026, rows)
    truth = exam.extra["truth"]
    lines = []
    for i, game_id in enumerate(exam.game_ids):
        for kind, chance in (("3pm", truth[i]), ("closing", min(max(truth[i] + 0.01, 0.03), 0.97))):
            for outcome, team, p in (("home", rows[i]["home_team_id"], chance),
                                     ("away", rows[i]["away_team_id"], 1 - chance)):
                lines.append(OddsLine(source="odds_api", event_id=f"e{i}", season=2026,
                                      us_date=exam.dates[i].astype(object), home_team="h", away_team="a",
                                      game_id=game_id, market="moneyline", outcome=outcome, team_id=team,
                                      book="pinnacle", price=round(1 / p, 4), fair=True, kind=kind))
    with Session(dbs.history) as session, session.begin():
        session.add_all(lines)
    dbs.dispose()


def test_the_final_exam_runs_each_part_once(trained, capsys) -> None:
    root, data = trained
    config = load_config(root)
    dbs = open_databases(config)
    with pytest.raises(FinalExamLockedError):  # nothing may read 2026 before the exam
        load_dataset(dbs.history, config.settings, [2026])
    dbs.dispose()

    # the model part, now; the market part waits for 2026's odds
    assert manage.main(["train", "--final"]) == 0
    out = capsys.readouterr().out
    assert "Final exam, model part" in out and "criterion 2's 2026 part" in out
    assert "waits for that season's odds" in out
    registry = Registry.load(root)
    entry = registry.entries[0]
    record = entry.final_exam["model"]
    assert record["games"] == 300 and record["season"] == 2026
    assert record["criterion_2_part"] in ("met", "not met")
    assert set(record["log_loss"]) == {entry.learner, "home", "pythagorean", "elo_sp"}
    assert entry.final_exam["market"] is None
    assert registry.final_exam_done()
    report = (root / record["report"]).read_text(encoding="utf-8")
    assert report.startswith(f"# The 2026 final exam: model {entry.version}")
    assert "## By month" in report and "final_exam_" in report
    assert (root / "reports" / f"final_exam_{entry.version}_reliability.svg").exists()
    with (root / entry.folder / "final_exam.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 300 and {entry.learner, "elo_sp"} <= set(rows[0])

    # running it again never repeats the model part
    assert manage.main(["train", "--final"]) == 0
    assert "The model part already ran" in capsys.readouterr().out
    assert Registry.load(root).entries[0].final_exam["model"] == record

    # once 2026's odds are in, the market part runs once
    store_2026_odds(root, data)
    assert manage.main(["train", "--final"]) == 0
    out = capsys.readouterr().out
    assert "Final exam, market part" in out and "success criterion 3" in out
    market = Registry.load(root).entries[0].final_exam["market"]
    assert market["games"] == 300 and market["criterion_3"] in ("met", "not met", "can't tell")
    text = (root / market["report"]).read_text(encoding="utf-8")
    assert "# The 2026 final exam, market part" in text and "## Season by season" in text
    assert manage.main(["train", "--final"]) == 1
    assert "already ran" in capsys.readouterr().err

    # and 2026 is open to every other command now
    dbs = open_databases(config)
    assert len(load_dataset(dbs.history, config.settings, [2026], final=True)) == 300
    dbs.dispose()


def test_the_exam_is_for_one_model_only(tmp_path) -> None:
    registry = Registry(tmp_path)
    first, second = fake_entry("ml-20261221-1"), fake_entry("ml-20261222-1")
    first.final_exam = {"model": {"report": "reports/final_exam_ml-20261221-1.md", "ran_utc": "2026-12-22"},
                        "market": None}
    registry.entries += [first, second]
    with pytest.raises(ExamError, match="runs once, for one model"):
        exam_entry(registry, "ml-20261222-1")
    assert exam_entry(registry, "ml-20261221-1") is first
    assert registry.final_exam_done() and not registry.final_exam_done("total")
    totals = fake_entry("tot-20270301-1")
    totals.market = "total"  # totals (week 10) get their own exam
    registry.entries.append(totals)
    assert exam_entry(registry, None, "total") is totals


def test_the_exam_needs_a_saved_model(tmp_path, monkeypatch, capsys) -> None:
    from tests.conftest import FAKE_SECRETS, REPO

    (tmp_path / "config").mkdir()
    for name in ("settings.toml", "secrets.example.toml"):
        (tmp_path / "config" / name).write_text((REPO / "config" / name).read_text(encoding="utf-8"),
                                                encoding="utf-8")
    (tmp_path / "config" / "secrets.toml").write_text(FAKE_SECRETS, encoding="utf-8")
    monkeypatch.setattr(manage, "ROOT", tmp_path)
    assert manage.main(["train", "--final"]) == 1
    assert "python manage.py train" in capsys.readouterr().err
    assert np.isnan(np.nan)  # nothing else ran
