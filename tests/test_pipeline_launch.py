"""Tests for src/pipeline/launch.py: the launch check before the paper test (no internet: MLB is a fake)."""

from __future__ import annotations

from datetime import date

import pytest

import manage
from src.config import load_config
from src.doctor import FAIL, OK, WARN
from src.model.registry import Registry
from src.pipeline.launch import launch_checks
from src.pipeline.tasks import write_tasks
from tests.pipeline_helpers import write_constant_model

START = "2027-03-24"
BEFORE = date(2026, 12, 22)


def mlb(first_day: date = date(2027, 3, 24), games: int = 1):
    return lambda first: (first_day, games)


def lines(checks) -> dict[str, tuple[str, str]]:
    return {c.name: (c.status, c.detail) for c in checks}


@pytest.fixture
def ready(project):
    """The settings with the start date, a live model and the Task Scheduler files."""
    config = load_config(project, environ={"PS5_PAPER_TEST_START_DATE": START})
    write_constant_model(project, config.settings)
    write_tasks(config.settings, project, project / "data" / "tasks", "2027-03-20")
    return config


def test_everything_set_for_the_paper_test(ready, project):
    found = lines(launch_checks(ready.settings, project, Registry.load(project), BEFORE, mlb()))
    assert found["Paper mode"][0] == OK
    assert found["Paper test"] == (OK, "Wed 24 Mar 2027 to Tue 18 May 2027 (US dates, 8 weeks); the gate's verdict "
                                       "comes with the results at 2 PM Wed 19 May, Manila")
    assert found["Opening Day"] == (OK, "MLB's first day of the season too, with 1 game")
    assert found["Moneyline model"][0] == OK and found["Blend"][0] == OK
    assert found["Task Scheduler"][0] == OK
    assert found["Totals model"] == (WARN, "none is live yet: picks will be moneyline only")


def test_a_moved_or_empty_opening_day_is_flagged(ready, project):
    registry = Registry.load(project)
    moved = lines(launch_checks(ready.settings, project, registry, BEFORE, mlb(date(2027, 4, 1))))
    assert moved["Opening Day"] == (WARN, "MLB now lists the season's first day as Thu 1 Apr 2027, not Wed 24 Mar 2027")
    empty = lines(launch_checks(ready.settings, project, registry, BEFORE, mlb(games=0)))
    assert empty["Opening Day"] == (WARN, "MLB lists no games to play on Wed 24 Mar 2027")

    def offline(first):
        raise ConnectionError("no internet")

    unknown = lines(launch_checks(ready.settings, project, registry, BEFORE, offline))
    assert unknown["Opening Day"] == (WARN, "couldn't ask MLB (ConnectionError: no internet)")


def test_what_is_missing_says_how_to_fix_it(config, project):
    write_constant_model(project, config.settings, status="candidate")
    checks = launch_checks(config.settings, project, Registry.load(project), BEFORE, mlb())
    found = {c.name: c for c in checks}
    assert (found["Paper test"].status, found["Paper test"].detail) == (FAIL, "no start date")
    assert found["Opening Day"].status == WARN
    assert found["Moneyline model"].status == FAIL
    assert found["Moneyline model"].fix.startswith("Before the start: python manage.py promote ")
    assert found["Task Scheduler"].fix.startswith("Run python manage.py tasks")


def test_after_the_paper_test_it_says_so(ready, project):
    found = lines(launch_checks(ready.settings, project, Registry.load(project), date(2027, 5, 19), mlb()))
    assert found["Paper test"][0] == WARN and found["Paper test"][1].endswith(": it's over")


def test_the_launch_check_command(project, monkeypatch, capsys):
    monkeypatch.setattr(manage, "ROOT", project)
    monkeypatch.setattr("src.data.mlb_api.MlbApi.season_start", lambda self, season: date(2027, 3, 24))
    monkeypatch.setattr("src.data.mlb_api.MlbApi.schedule", lambda self, *args, **kwargs: [])
    assert manage.main(["launch-check"]) == 1  # no start date and no live model: red lines
    out = capsys.readouterr().out
    assert out.startswith("Project PS5 launch check")
    assert "Fix them from the top, then run: python manage.py launch-check" in out
