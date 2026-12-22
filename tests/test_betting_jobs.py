"""The blend, backtest and gate jobs, on made-up games stored the way the real data is."""

from __future__ import annotations

import tomllib
from collections.abc import Iterator
from datetime import UTC, datetime

import numpy as np
import pytest
from sqlalchemy.orm import Session

import manage
from src.betting.blend import BlendError
from src.betting.jobs import blend_job, load_games
from src.config import Config, load_config
from src.db import Databases, JobRun, open_databases
from tests.betting_helpers import fake_games, store_history, write_model

NOW = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)


@pytest.fixture
def dbs(config: Config) -> Iterator[Databases]:
    databases = open_databases(config)
    yield databases
    databases.dispose()


def test_load_games_joins_the_walk_forward_chances_with_the_stored_odds(config: Config, dbs: Databases) -> None:
    games = fake_games(n=600, seasons=(2024, 2025))
    games.market[:30] = np.nan  # no odds stored for these
    store_history(dbs.history, games.take(np.arange(600) >= 0), style="free")
    registry = write_model(config.root, games)
    loaded = load_games(dbs.history, registry, registry.entries[0])
    assert loaded.game_ids == games.game_ids
    assert np.isnan(loaded.market[:30]).all()
    assert loaded.market[30:] == pytest.approx(games.market[30:], abs=1e-3)
    assert loaded.market_close[30:] == pytest.approx(games.market_close[30:], abs=1e-3)
    # the free set's prices are fair: 1 / price is the chance
    assert 1 / loaded.home_price[30:] == pytest.approx(games.market[30:], abs=1e-3)
    assert (loaded.first_pitch == games.first_pitch).all()


def test_paid_month_prices_keep_their_margin(config: Config, dbs: Databases) -> None:
    games = fake_games(n=300, seasons=(2024,))
    store_history(dbs.history, games, style="api")
    registry = write_model(config.root, games)
    loaded = load_games(dbs.history, registry, registry.entries[0])
    # the middle of three books (overrounds 2%, 4%, 4.5%) is the 4% one
    assert 1 / loaded.home_price == pytest.approx(games.market * 1.04, rel=1e-3)
    assert loaded.market == pytest.approx(games.market, abs=1e-3)  # no-vig, whatever the margin


def test_the_blend_job_writes_its_report_and_saves_only_when_asked(config: Config, dbs: Databases) -> None:
    games = fake_games(n=4000, weights=(0.05, 1.0, 0.9), seasons=(2024, 2025))  # a model the market misses
    store_history(dbs.history, games)
    registry = write_model(config.root, games)
    settings_file = config.root / "config" / "settings.toml"
    before = settings_file.read_text(encoding="utf-8")
    job = blend_job(config, dbs.history, registry, NOW)
    assert job.report.name == "blend_ml-20261221-1.md"
    assert "Success criterion 3" in job.report.read_text(encoding="utf-8")
    assert job.saved is None and settings_file.read_text(encoding="utf-8") == before
    assert "criterion 3: met" in job.summary()
    saved = blend_job(config, dbs.history, registry, NOW, save=True)
    assert saved.saved is not None and not saved.saved.market_only
    blend = tomllib.loads(settings_file.read_text(encoding="utf-8"))["blend"]
    assert blend["model_weight"] == pytest.approx(saved.result.pooled.weights.model_weight, abs=1e-4)
    assert load_config(config.root, environ={}).settings.blend.model_weight == blend["model_weight"]


def test_the_blend_is_frozen_while_the_paper_test_runs(project, dbs: Databases) -> None:
    config = load_config(project, environ={"PS5_PAPER_TEST_START_DATE": "2026-12-01"})
    games = fake_games(n=1200)
    store_history(dbs.history, games)
    registry = write_model(project, games)
    with pytest.raises(BlendError, match="paper test is running"):
        blend_job(config, dbs.history, registry, NOW, save=True)
    assert blend_job(config, dbs.history, registry, NOW).saved is None  # the report alone is fine


def test_the_blend_command_runs_end_to_end(project, monkeypatch, capsys) -> None:
    monkeypatch.setattr(manage, "ROOT", project)
    config = load_config(project, environ={})
    databases = open_databases(config)
    games = fake_games(n=2400)
    store_history(databases.history, games)
    write_model(project, games)
    databases.dispose()
    assert manage.main(["blend"]) == 0
    out = capsys.readouterr().out
    assert "reports/blend_ml-20261221-1.md" in out.replace("\\", "/")
    assert "python manage.py blend --save" in out
    databases = open_databases(config)
    with Session(databases.live) as session:
        runs = session.query(JobRun).filter_by(job="blend").all()
    databases.dispose()
    assert len(runs) == 1 and runs[0].status == "ok"


def test_the_blend_command_without_a_model_explains(project, monkeypatch, capsys) -> None:
    monkeypatch.setattr(manage, "ROOT", project)
    assert manage.main(["blend"]) == 1
    assert "python manage.py train" in capsys.readouterr().err


def test_the_backtest_job_writes_its_report_chart_and_bets(config: Config, dbs: Databases) -> None:
    from src.betting.jobs import backtest_job

    games = fake_games(n=4800, weights=(0.0, 1.0, 1.0), seasons=(2024, 2025), close_drift=0.5)
    store_history(dbs.history, games.take(games.seasons == 2025))  # odds for 2025 only, like now
    registry = write_model(config.root, games)
    job = backtest_job(config, dbs.history, registry, NOW)
    reports = config.root / "reports"
    assert job.report == reports / "backtest_2026-12-22.md"  # the Manila date: 2 AM on Dec 22
    assert (reports / "backtest_2026-12-22_2025.svg").exists()
    assert (reports / "backtest_2026-12-22_bets.csv").exists()
    assert list(job.backtest.runs) == [2025] and 2024 in job.backtest.waiting
    assert job.summary().startswith("Backtest for ml-20261221-1 on 2025: ")
    assert "Waiting for odds (the paid month): 2019, 2021, 2022, 2023, 2024." in job.report.read_text(encoding="utf-8")


def test_the_backtest_never_replays_the_final_exam(config: Config) -> None:
    from src.betting.jobs import backtest_seasons

    assert backtest_seasons(config, None, None) == [2019, 2021, 2022, 2023, 2024, 2025]
    assert backtest_seasons(config, 2021, 2025) == [2021, 2022, 2023, 2024, 2025]
    with pytest.raises(BlendError, match="final exam"):
        backtest_seasons(config, 2025, 2026)
    with pytest.raises(BlendError, match="No development season"):
        backtest_seasons(config, 2016, 2018)


def test_the_backtest_command_runs_end_to_end(project, monkeypatch, capsys) -> None:
    monkeypatch.setattr(manage, "ROOT", project)
    config = load_config(project, environ={})
    databases = open_databases(config)
    games = fake_games(n=2400, seasons=(2025,))
    store_history(databases.history, games)
    write_model(project, games)
    databases.dispose()
    assert manage.main(["backtest", "--from", "2021", "--to", "2025"]) == 0
    assert "reports/backtest_" in capsys.readouterr().out.replace("\\", "/")


def test_the_gate_command_rehearses_on_the_backtest(project, monkeypatch, capsys) -> None:
    monkeypatch.setattr(manage, "ROOT", project)
    config = load_config(project, environ={})
    databases = open_databases(config)
    games = fake_games(n=2400, seasons=(2025,), close_drift=0.5)
    store_history(databases.history, games)
    write_model(project, games)
    databases.dispose()
    assert manage.main(["gate"]) == 0
    out = capsys.readouterr().out
    assert "rehearsal on the backtest" in out
    assert "Go-live gate on the 2025 backtest" in out and "NOT YET" in out
    assert "(b) my book's prices beat the close: CAN'T MEASURE HERE" in out
    saved = list((project / "reports").glob("gate_*.md"))
    assert len(saved) == 1 and "NOT YET" in saved[0].read_text(encoding="utf-8")


def test_once_the_paper_test_starts_the_gate_judges_its_own_data(project, monkeypatch, capsys) -> None:
    from src.db import ShadowLean

    monkeypatch.setattr(manage, "ROOT", project)
    monkeypatch.setenv("PS5_PAPER_TEST_START_DATE", "2026-04-06")
    monkeypatch.setattr("src.timeutil.now_utc", lambda: datetime(2026, 4, 20, 8, 0, tzinfo=UTC))
    config = load_config(project, environ={})
    databases = open_databases(config)
    with Session(databases.live) as session, session.begin():
        session.add(ShadowLean(game_id="NYA202604100", us_date=datetime(2026, 4, 10).date(), market="moneyline",
                               side="home", model_version="ml-test", model_chance=0.6, market_3pm=0.55,
                               market_close=0.57, clv=0.02, made_at=datetime(2026, 4, 10, 7, tzinfo=UTC)))
    databases.dispose()
    assert manage.main(["gate"]) == 0
    out = capsys.readouterr().out
    assert "The paper test started on 2026-04-06 (day 15 of 56): this is its gate so far." in out
    assert "Go-live gate on the paper test so far (day 15 of 56; only its end can pass the gate): NOT YET" in out
    assert "(a) shadow leans beat the 3 PM market: PASS" in out and "+2.00 points over 1 leans" in out
    assert "(b) my book's prices beat the close: FAIL" in out
    saved = list((project / "reports").glob("gate_*.md"))
    assert len(saved) == 1 and "on the paper test's own data" in saved[0].read_text(encoding="utf-8")
