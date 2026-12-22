"""Tests for src/pipeline/tasks.py: the Windows Task Scheduler entries for the jobs and the bot."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import timedelta
from pathlib import PureWindowsPath

import pytest

import manage
from src.pipeline.tasks import FOLDER, NAMESPACE, TaskPlan, instructions, plans, write_tasks

NS = {"t": NAMESPACE}
LAPTOP = PureWindowsPath(r"C:\Users\Myyo & Co\mlb-picks")  # a space and an & that XML must escape


@pytest.fixture
def written(config, project, tmp_path):
    return write_tasks(config.settings, project, tmp_path / "tasks", "2027-03-25", windows_repo=LAPTOP)


def parsed(path) -> ET.Element:
    data = path.read_bytes()
    assert data[:2] == b"\xff\xfe"  # UTF-16 with its byte-order mark, as schtasks wants
    return ET.fromstring(data)


def text(root: ET.Element, where: str) -> str | None:
    found = root.find(where, NS)
    return None if found is None else found.text


def test_the_schedule_comes_from_the_settings(config):
    found = {p.job: p for p in plans(config.settings)}
    assert list(found) == ["results", "daily", "update", "closing", "bot"]
    assert (found["results"].start, found["results"].every_minutes) == ("14:00", None)
    assert (found["daily"].start, found["daily"].every_minutes) == ("15:00", None)
    assert (found["update"].start, found["update"].every_minutes, found["update"].until) == ("21:00", 60, "10:00")
    assert (found["closing"].start, found["closing"].every_minutes, found["closing"].until) == ("22:30", 15, "10:30")
    # each job's limit leaves room to wait 20 minutes for another job first; the bot keeps running
    assert all(p.time_limit_minutes > 20 for job, p in found.items() if job != "bot")
    assert (found["bot"].start, found["bot"].every_minutes, found["bot"].time_limit_minutes) == ("00:00", 5, 0)


def test_repeats_run_past_midnight_and_include_the_last_time():
    assert TaskPlan("update", "21:00", 60, "10:00").repeat_for() == timedelta(hours=13, minutes=1)
    assert TaskPlan("closing", "22:30", 15, "10:30").repeat_for() == timedelta(hours=12, minutes=1)
    assert TaskPlan("x", "08:00", 30, "09:00").repeat_for() == timedelta(hours=1, minutes=1)
    assert TaskPlan("daily", "15:00").repeat_for() is None


def test_every_job_wakes_the_laptop_and_catches_up(written):
    assert [p.job for p, _ in written] == ["results", "daily", "update", "closing", "bot"]
    for plan, path in written:
        root = parsed(path)
        assert path.name == f"ps5-{plan.job}.xml"
        # wake the computer to run a job; not for the bot, or its 5-minute starts would keep the laptop awake
        assert text(root, "t:Settings/t:WakeToRun") == ("false" if plan.job == "bot" else "true")
        assert text(root, "t:Settings/t:StartWhenAvailable") == "true"  # run as soon as possible after a miss
        assert text(root, "t:Settings/t:DisallowStartIfOnBatteries") == "false"
        assert text(root, "t:Settings/t:StopIfGoingOnBatteries") == "false"
        assert text(root, "t:Principals/t:Principal/t:LogonType") == "InteractiveToken"
        start = text(root, "t:Triggers/t:CalendarTrigger/t:StartBoundary")
        assert start == f"2027-03-25T{plan.start}:00+08:00"  # Manila time, whatever the laptop's time zone
        assert text(root, "t:Triggers/t:CalendarTrigger/t:ScheduleByDay/t:DaysInterval") == "1"
        assert text(root, "t:Actions/t:Exec/t:Command") == r"C:\Users\Myyo & Co\mlb-picks\.venv\Scripts\pythonw.exe"
        assert text(root, "t:Actions/t:Exec/t:Arguments") == f"manage.py {plan.job}"
        assert text(root, "t:Actions/t:Exec/t:WorkingDirectory") == str(LAPTOP)


def test_the_repeating_jobs(written):
    roots = {plan.job: parsed(path) for plan, path in written}
    repeat = "t:Triggers/t:CalendarTrigger/t:Repetition/"
    assert text(roots["update"], repeat + "t:Interval") == "PT1H"
    assert text(roots["update"], repeat + "t:Duration") == "PT13H1M"
    assert text(roots["closing"], repeat + "t:Interval") == "PT15M"
    assert text(roots["closing"], repeat + "t:Duration") == "PT12H1M"
    assert text(roots["closing"], repeat + "t:StopAtDurationEnd") == "false"
    assert roots["daily"].find("t:Triggers/t:CalendarTrigger/t:Repetition", NS) is None
    policy = {job: text(root, "t:Settings/t:MultipleInstancesPolicy") for job, root in roots.items()}
    assert policy == {"results": "IgnoreNew", "daily": "IgnoreNew", "update": "Queue", "closing": "Queue",
                      "bot": "IgnoreNew"}
    assert text(roots["closing"], "t:Settings/t:ExecutionTimeLimit") == "PT45M"
    assert text(roots["results"], "t:Settings/t:ExecutionTimeLimit") == "PT2H"


def test_the_bot_is_started_every_5_minutes_and_keeps_running(written):
    root = {plan.job: parsed(path) for plan, path in written}["bot"]
    repeat = "t:Triggers/t:CalendarTrigger/t:Repetition/"
    assert text(root, repeat + "t:Interval") == "PT5M"
    assert text(root, repeat + "t:Duration") == "PT24H"  # all day, every day
    assert text(root, "t:Settings/t:ExecutionTimeLimit") == "PT0S"  # no time limit: it listens all day
    # while it runs, the 5-minute starts are skipped, so only a bot that stopped starts again
    assert text(root, "t:Settings/t:MultipleInstancesPolicy") == "IgnoreNew"


def test_the_instructions_name_each_file(written):
    shown = instructions(written, LAPTOP / "data" / "tasks")
    for plan, path in written:
        assert f'schtasks /Create /TN "{FOLDER}\\{plan.job}" /XML "{LAPTOP}\\data\\tasks\\{path.name}" /F' in shown
    assert "update   every hour from 21:00 to 10:00" in shown
    assert "closing  every 15 minutes from 22:30 to 10:30" in shown
    assert "daily    every day at 15:00" in shown
    assert "bot      started every 5 minutes" in shown
    assert "add the 5 entries" in shown
    assert "Allow wake timers" in shown and "logs/" in shown


def test_the_tasks_command_writes_the_files(project, monkeypatch, capsys):
    monkeypatch.setattr(manage, "ROOT", project)
    assert manage.main(["tasks"]) == 0
    out = capsys.readouterr().out
    assert sorted(p.name for p in (project / "data" / "tasks").iterdir()) == [
        "ps5-bot.xml", "ps5-closing.xml", "ps5-daily.xml", "ps5-results.xml", "ps5-update.xml"]
    assert "schtasks /Create" in out
