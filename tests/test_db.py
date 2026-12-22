"""Tests for src/db.py: the two databases, job_runs and UTC times."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from src.db import JobRun, job_run, make_engine, open_databases, size_mb
from src.timeutil import MANILA, UTC


@pytest.fixture
def dbs(config):
    databases = open_databases(config)
    yield databases
    databases.dispose()


def test_both_databases_and_job_runs_get_created(config, dbs):
    assert (config.root / "data" / "mlb.db").exists()
    assert (config.root / "data" / "live.db").exists()
    assert "job_runs" in inspect(dbs.live).get_table_names()
    columns = {column["name"] for column in inspect(dbs.live).get_columns("job_runs")}
    assert {"job", "started_at", "ended_at", "status", "message", "for_date", "host"} <= columns


def test_job_runs_lives_only_in_the_live_database(dbs):
    assert "job_runs" not in inspect(dbs.history).get_table_names()


def test_opening_twice_keeps_existing_rows(config, dbs):
    with job_run(dbs.live, "hello"):
        pass
    again = open_databases(config)
    with Session(again.live) as session:
        assert session.query(JobRun).count() == 1
    again.dispose()


def test_a_successful_job_is_recorded(dbs):
    with job_run(dbs.live, "daily", for_date=date(2027, 4, 1)) as run:
        run.message = "3 picks"
    with Session(dbs.live) as session:
        row = session.query(JobRun).one()
    assert (row.job, row.status, row.message, row.for_date) == ("daily", "ok", "3 picks", date(2027, 4, 1))
    assert row.started_at.tzinfo == UTC and row.ended_at >= row.started_at
    assert row.host


def test_a_failed_job_is_recorded_with_its_reason(dbs):
    with pytest.raises(RuntimeError), job_run(dbs.live, "daily"):
        raise RuntimeError("odds feed is down")
    with Session(dbs.live) as session:
        row = session.query(JobRun).one()
    assert row.status == "failed"
    assert row.message == "RuntimeError: odds feed is down"
    assert row.ended_at is not None


def test_failure_messages_are_redacted(dbs):
    with pytest.raises(ConnectionError), job_run(dbs.live, "hello", redact=lambda t: t.replace("TOKEN123", "***")):
        raise ConnectionError("could not reach /botTOKEN123/sendMessage")
    with Session(dbs.live) as session:
        assert "TOKEN123" not in session.query(JobRun).one().message


def test_times_are_stored_in_utc(dbs):
    manila_time = datetime(2027, 4, 1, 15, 0, tzinfo=MANILA)
    with Session(dbs.live) as session:
        session.add(JobRun(job="x", started_at=manila_time, status="ok"))
        session.commit()
    with dbs.live.connect() as connection:
        stored = connection.execute(text("SELECT started_at FROM job_runs")).scalar_one()
    assert str(stored).startswith("2027-04-01 07:00:00")  # 3 PM Manila is 07:00 UTC
    with Session(dbs.live) as session:
        assert session.query(JobRun).one().started_at == datetime(2027, 4, 1, 7, 0, tzinfo=UTC)


def test_a_time_without_a_zone_is_refused(dbs):
    with Session(dbs.live) as session:
        session.add(JobRun(job="x", started_at=datetime(2027, 4, 1, 15, 0), status="ok"))
        with pytest.raises(Exception, match="time zone"):
            session.commit()


def test_foreign_keys_and_busy_timeout_are_on(dbs):
    with dbs.live.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
        assert connection.execute(text("PRAGMA busy_timeout")).scalar_one() == 10000


def test_a_folder_with_spaces_works(tmp_path):
    engine = make_engine(tmp_path / "My Documents" / "data" / "test.db")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar_one() == 1
    engine.dispose()
    assert (tmp_path / "My Documents" / "data" / "test.db").exists()


def test_size_mb(tmp_path):
    assert size_mb(tmp_path / "missing.db") == 0.0
    (tmp_path / "f.db").write_bytes(b"x" * 2_000_000)
    assert size_mb(tmp_path / "f.db") == pytest.approx(2.0)


def test_a_replay_opens_its_own_database_with_the_same_tables(config, dbs):
    from sqlalchemy import inspect

    replay = open_databases(config, replay=True)
    try:
        assert replay.live_path == config.path(config.settings.paths.replay_db)
        assert replay.live_path != dbs.live_path and replay.history_path == dbs.history_path
        tables = set(inspect(replay.live).get_table_names())
        assert {"job_runs", "games", "picks", "parlays", "odds_calls", "odds_quotes", "days", "snapshots",
                "closing_waves", "book_prices", "pick_updates", "risk_events", "alerts", "forecasts"} <= tables
        assert tables == set(inspect(dbs.live).get_table_names())
    finally:
        replay.dispose()
