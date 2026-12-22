"""Tests for src/pipeline/lock.py: one job at a time, even across processes, and never a stale lock."""

from __future__ import annotations

import subprocess
import sys

import pytest

import manage
from src.pipeline.lock import JobBusyError, JobLock, command_lock, job_lock
from tests.conftest import REPO


class FakeTime:
    """A clock that moves only when the lock sleeps, so waiting 20 minutes takes no time."""

    def __init__(self, on_sleep=None):
        self.now = 0.0
        self.naps: list[float] = []
        self.on_sleep = on_sleep

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.naps.append(seconds)
        self.now += seconds
        if self.on_sleep is not None:
            self.on_sleep(len(self.naps))


def test_a_second_job_waits_then_gives_up(tmp_path):
    path, told = tmp_path / "job.lock", []
    fake = FakeTime()
    with JobLock(path, "closing", wait_minutes=20):
        second = JobLock(path, "update", wait_minutes=20, poll_seconds=5, sleep=fake.sleep, clock=fake.clock,
                         on_wait=told.append)
        with pytest.raises(JobBusyError, match=r"still running after 20 minutes, so this update run gave up"):
            second.acquire()
    assert fake.now == 20 * 60 and set(fake.naps) == {5}
    assert told == ["Another Project PS5 job is running; update waits for it to finish."]  # said once
    assert not second.held


def test_the_second_job_runs_once_the_first_finishes(tmp_path):
    path = tmp_path / "job.lock"
    first = JobLock(path, "closing", wait_minutes=0)
    first.acquire()
    fake = FakeTime(on_sleep=lambda naps: first.release() if naps == 3 else None)
    with JobLock(path, "update", wait_minutes=20, sleep=fake.sleep, clock=fake.clock) as second:
        assert second.held
    assert len(fake.naps) == 3 and not second.held


def test_sleeping_lets_another_job_run(tmp_path):
    path, ran = tmp_path / "job.lock", []

    def other_job(_naps):
        with JobLock(path, "update", wait_minutes=0):
            ran.append("update")

    fake = FakeTime(on_sleep=other_job)
    with JobLock(path, "closing", wait_minutes=0, sleep=fake.sleep, clock=fake.clock) as closing:
        closing.sleep(600)  # waiting for a wave
        assert closing.held and ran == ["update"]
        with pytest.raises(JobBusyError):
            JobLock(path, "update", wait_minutes=0).acquire()


def test_an_error_inside_the_job_lets_go(tmp_path):
    path = tmp_path / "job.lock"
    with pytest.raises(RuntimeError), JobLock(path, "daily", wait_minutes=0):
        raise RuntimeError("the job broke")
    with JobLock(path, "update", wait_minutes=0) as again:
        assert again.held


HOLDER = """
import os, sys
sys.path.insert(0, sys.argv[2])
from src.pipeline.lock import JobLock
JobLock(sys.argv[1], "closing", wait_minutes=0).acquire()
print("held", flush=True)
sys.stdin.readline()
os._exit(0)  # ends like a crash: the lock is never released by the program
"""


def test_another_process_blocks_and_a_crash_frees_the_lock(tmp_path):
    path = tmp_path / "job.lock"
    holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(path), str(REPO)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        with pytest.raises(JobBusyError):
            JobLock(path, "update", wait_minutes=0).acquire()
        holder.communicate("go\n", timeout=30)
    finally:
        if holder.poll() is None:
            holder.kill()
    with JobLock(path, "update", wait_minutes=0) as after_crash:
        assert after_crash.held


def test_the_lock_sits_next_to_live_db(config, project):
    lock = job_lock(config, "daily")
    assert lock.path == project / "data" / "job.lock" and lock.wait_seconds == 20 * 60


def test_a_telegram_command_waits_only_briefly(config, project):
    lock = command_lock(config, "odds")
    assert lock.path == job_lock(config, "daily").path
    assert lock.wait_seconds == 2 * 60 and lock.job == "/odds"


def test_a_live_job_waits_for_the_lock_but_a_replay_does_not(project, config, monkeypatch, capsys):
    monkeypatch.setattr(manage, "ROOT", project)
    monkeypatch.setenv("PS5_PIPELINE_LOCK_WAIT_MINUTES", "0")
    with JobLock(project / "data" / "job.lock", "closing", wait_minutes=0):
        assert manage.main(["update"]) == 1
        assert "this update run gave up without changing anything" in capsys.readouterr().err
        assert manage.main(["odds", "1", "1.95"]) == 1
        assert "this odds run gave up" in capsys.readouterr().err
        assert isinstance(manage.pipeline_lock(config, "update", replay=True), type(manage.nullcontext()))
