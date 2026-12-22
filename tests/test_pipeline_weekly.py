"""Tests for src/pipeline/weekly.py: the Monday summary of a week of US dates."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy.orm import Session

from src.config import load_config
from src.db import open_databases
from src.model.registry import Registry
from src.pipeline.bet_log import log_placed, log_skip
from src.pipeline.daily import run_daily
from src.pipeline.results import run_results
from src.pipeline.sources import Job
from src.pipeline.weekly import last_full_week, week_of, weekly_summary
from tests.pipeline_helpers import REPLAY_DAY, FakeSources, constant, slate_game, us_day, utc, write_constant_model

DAY = us_day(REPLAY_DAY)  # Mon 15 Jun 2026
GAMES = [slate_game("NYA202606150", "2026-06-15T23:05"),
         slate_game("ATL202606150", "2026-06-15T23:20", away=121, home=144)]
MARKET = {"NYA202606150": 0.50, "ATL202606150": 0.62}  # NYA at even odds; the Braves favored at home


@pytest.fixture
def week(project, config, monkeypatch):
    """Monday's pick 1 (Yankees) won and price check 2 (Braves) lost; I bet pick 1 and skipped 2."""
    import src.pipeline.results as results

    monkeypatch.setattr(results, "add_box_scores", lambda job, until, now, graded: None)
    write_constant_model(project, config.settings)
    dbs = open_databases(config)
    sources = FakeSources(list(GAMES), dict(MARKET))
    job = Job(config, project, dbs, Registry.load(project), sources)
    run_daily(job, DAY, utc("2026-06-15T07:00"), predict=constant(0.65))
    log_placed(job, DAY, 1, 2.10, 100, utc("2026-06-15T08:00"))
    log_skip(job, DAY, 2, "price too low", utc("2026-06-15T08:01"))
    sources.games[0] = replace(GAMES[0], state="final", away_score=2, home_score=5)
    sources.games[1] = replace(GAMES[1], state="final", away_score=4, home_score=1)
    run_results(job, DAY, utc("2026-06-16T06:00"))
    yield job
    dbs.dispose()


def test_weeks_run_monday_to_sunday():
    assert week_of(date(2026, 6, 21)) == date(2026, 6, 15)  # a Sunday ends the week that began on Monday
    assert week_of(date(2026, 6, 15)) == date(2026, 6, 15)
    assert last_full_week(date(2026, 6, 22)) == date(2026, 6, 15) == last_full_week(date(2026, 6, 28))


def summary(job, first=DAY, settings=None):
    with Session(job.dbs.live) as session:
        return weekly_summary(session, settings or job.settings, first, lambda pick, game: pick.label,
                              utc("2026-06-22T06:00"))


def test_a_weeks_picks_bets_and_baselines(week):
    found = summary(week)
    assert (found.first, found.last, found.strong, found.picks, found.won, found.lost) == (
        DAY, date(2026, 6, 21), 1, 1, 1, 0)
    assert found.staked == 100 and found.profit > 0 and found.roi.count == 1
    assert found.roi.mean == pytest.approx(found.profit / 100)
    assert found.checks == 1 and found.checks_clv is None  # no closing prices were taken
    assert found.pick_clv is None and found.leans is None and found.best is None
    assert found.games == 2
    # every home team: the Yankees won at 2.00 x 0.97 (+0.94), the Braves lost (-1); the favorite: the Braves only
    assert found.baselines == {"home": pytest.approx(-0.03), "favorite": pytest.approx(-1.0)}
    assert (found.placed, found.skipped, found.skipped_low, found.book_prices) == (1, 1, 0, 1)
    assert found.bankroll == pytest.approx(10000 + found.profit) and found.start == 10000 and found.streak == 0
    assert found.test_week is None and found.stake == 100 and found.book_prices_needed == 100


def test_a_week_without_games_has_no_summary(week):
    assert summary(week, date(2026, 6, 22)) is None


def test_the_paper_tests_week_number(week, project):
    def starting(day: str):
        return load_config(project, environ={"PS5_PAPER_TEST_START_DATE": day}).settings

    assert summary(week, settings=starting("2026-05-25")).test_week == 4  # a Monday start: weeks line up
    assert summary(week, settings=starting("2026-05-27")).test_week == 4  # the week holding Sunday 21 Jun
    assert summary(week, settings=starting("2026-06-18")).test_week == 1  # started that Thursday
    assert summary(week, settings=starting("2026-03-01")).test_week is None  # the 8 weeks are over
