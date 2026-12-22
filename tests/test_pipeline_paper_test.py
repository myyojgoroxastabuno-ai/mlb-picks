"""Tests for src/pipeline/paper_test.py: the paper test's span, and the go-live gate's inputs from live.db."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from src.betting.gate import evaluate
from src.bot.notify import send_daily, send_waiting
from src.config import load_config
from src.data.odds_live import Quote, record_call
from src.data.starters_live import save_slate
from src.db import Incident, ShadowLean, open_databases
from src.model.registry import Registry
from src.pipeline.book_price import log_book_price
from src.pipeline.daily import run_daily
from src.pipeline.paper_test import gate_data, paper_span, paper_stats
from src.pipeline.sources import Job
from src.pipeline.tables import BookPrice, DayRun, Message
from tests.pipeline_helpers import (
    REPLAY_DAY,
    FakeSources,
    constant,
    slate_game,
    us_day,
    utc,
    with_static,
    write_constant_model,
)

DAY = us_day(REPLAY_DAY)
NOW = utc("2026-06-15T07:00")
GAMES = [slate_game("NYA202606150", "2026-06-15T23:05"),
         slate_game("ATL202606150", "2026-06-15T23:20", away=121, home=144)]
MARKET = {"NYA202606150": 0.50, "ATL202606150": 0.62}
NEXT_DAY = utc("2026-06-16T06:00")  # 2 PM Manila the next day: both games are over


@pytest.fixture
def started(project):
    """The paper test starts on Mon 15 Jun 2026."""
    config = load_config(project, environ={"PS5_PAPER_TEST_START_DATE": REPLAY_DAY})
    with_static(project)
    write_constant_model(project, config.settings)
    dbs = open_databases(config)
    yield Job(config, project, dbs, Registry.load(project), FakeSources(list(GAMES), dict(MARKET)))
    dbs.dispose()


def test_the_span_counts_days_from_the_first_us_date(config, project):
    assert paper_span(config.settings, DAY) is None  # no start date set
    settings = load_config(project, environ={"PS5_PAPER_TEST_START_DATE": REPLAY_DAY}).settings
    assert paper_span(settings, DAY - timedelta(days=1)) is None  # not started yet
    first = paper_span(settings, DAY)
    assert (first.day, first.days, first.last, first.over) == (1, 56, date(2026, 8, 9), False)
    assert paper_span(settings, date(2026, 8, 9)).day == 56
    end = paper_span(settings, date(2026, 8, 20))
    assert (end.upto, end.day, end.over) == (date(2026, 8, 9), 56, True)


def finish(job: Job) -> None:
    """Both games end (home wins the first, away the second), with closing odds for the first only."""
    finals = [replace(GAMES[0], state="final", status="Final", away_score=2, home_score=5),
              replace(GAMES[1], state="final", status="Final", away_score=4, home_score=1)]
    with Session(job.dbs.live) as session, session.begin():
        save_slate(session, finals, NEXT_DAY)
        record_call(session, us_date=DAY, kind="closing", taken_at=utc("2026-06-15T23:00"), source="odds_api",
                    quotes=[Quote("NYA202606150", "moneyline", None, 1.9, 2.0, 0.52, 3)])


def test_the_gate_reads_the_paper_tests_own_data(started):
    run_daily(started, DAY, NOW, predict=constant(0.65))
    send_daily(started, DAY, utc("2026-06-15T07:01"), lambda text: None)  # reached Telegram at 3:01 PM
    log_book_price(started, DAY, 2, 5.00, utc("2026-06-15T08:00"))
    finish(started)
    with Session(started.dbs.live) as session, session.begin():
        for lean in session.scalars(select(ShadowLean)):
            lean.clv = 0.02
        for price in session.scalars(select(BookPrice)):
            price.clv = 0.05
        session.add(Incident(source="mlb", severity="fail", opened_at=utc("2026-06-14T07:00"),
                             closed_at=utc("2026-06-14T09:00"), detail="it didn't answer"))
        session.add(Incident(source="odds", severity="warn", opened_at=utc("2026-06-15T07:00"), detail="low credits"))
        span = paper_span(started.settings, DAY)
        data = gate_data(session, started.settings, span, NEXT_DAY)
    assert data.source == "the paper test so far (day 1 of 56; only its end can pass the gate)"
    assert data.lean_clvs == [0.02, 0.02] and data.book_clvs == [0.05]
    # the model gave both home teams 65%: the Yankees won at home, the Braves lost at home
    assert (data.calibration.games, data.calibration.predicted, data.calibration.actual) == (2, 0.65, 0.5)
    assert (data.game_days, data.on_time_days) == (1, 1)
    assert (data.games, data.games_with_close) == (2, 1)
    assert data.incidents == 1  # the broken source of yesterday counts; the credits warning doesn't
    result = evaluate(data, started.settings)
    assert result.verdict == "NOT YET"
    assert [b.passed for b in result.bars] == [True, False, False, False]


def test_a_game_day_without_its_3_pm_run_counts_against_bar_d(started):
    with Session(started.dbs.live) as session, session.begin():
        save_slate(session, GAMES, NOW)
        span = paper_span(started.settings, DAY)
        assert gate_data(session, started.settings, span, utc("2026-06-15T07:20")).game_days == 0  # 3:20 PM: not due
        data = gate_data(session, started.settings, span, utc("2026-06-15T08:00"))
        assert (data.game_days, data.on_time_days) == (1, 0)
        session.add(DayRun(us_date=DAY, made_at=utc("2026-06-15T07:45"), status="picks", on_time=False))
        assert gate_data(session, started.settings, span, utc("2026-06-15T08:00")).on_time_days == 0  # late


def test_a_day_counts_as_on_time_only_once_its_message_reached_telegram_by_3_30(started):
    def offline(text):
        raise ConnectionError("no internet")

    run_daily(started, DAY, NOW, predict=constant(0.65))  # saved at 3 PM, on time
    send_daily(started, DAY, utc("2026-06-15T07:01"), offline)  # but Telegram couldn't be reached
    span = paper_span(started.settings, DAY)
    with Session(started.dbs.live) as session:
        assert gate_data(session, started.settings, span, NEXT_DAY).on_time_days == 0
        # a replay sends nothing unless asked, so its saved run alone counts
        assert gate_data(session, started.settings, span, NEXT_DAY, replay=True).on_time_days == 1
    send_waiting(started, utc("2026-06-15T07:31"), lambda text: None)  # it went out at 3:31 PM: late
    with Session(started.dbs.live) as session:
        assert gate_data(session, started.settings, span, NEXT_DAY).on_time_days == 0
        session.execute(update(Message).values(sent_at=utc("2026-06-15T07:29")))  # had it gone at 3:29 PM
        assert gate_data(session, started.settings, span, NEXT_DAY).on_time_days == 1


def test_the_stats_count_the_paper_tests_picks(started, monkeypatch):
    import src.pipeline.results as results
    from src.pipeline.results import run_results

    monkeypatch.setattr(results, "add_box_scores", lambda job, until, now, graded: None)
    run_daily(started, DAY, NOW, predict=constant(0.65))
    started.sources.games = [replace(GAMES[0], state="final", away_score=2, home_score=5),
                             replace(GAMES[1], state="final", away_score=4, home_score=1)]
    run_results(started, DAY, NEXT_DAY)
    with Session(started.dbs.live) as session:
        stats = paper_stats(session, started.settings, DAY, NEXT_DAY)
    assert (stats.span.day, stats.graded, stats.won, stats.lost) == (1, 1, 1, 0)
    assert stats.profit > 0 and stats.roi is not None and stats.bankroll == pytest.approx(10_000 + stats.profit)
    assert stats.gate is not None and stats.gate.games == 2
