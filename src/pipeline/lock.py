"""One job at a time: a lock file, so two scheduled jobs never run over each other.

The results, daily, update, closing and odds jobs all write data/live.db, and some also spend
The Odds API's credits. Two at once could trip over each other: the hourly update and the
closing job start together at the top of each hour, and both may want odds. So every live run
first takes data/job.lock (next to live.db). A job that finds it taken waits, checking every few
seconds, for up to pipeline.lock_wait_minutes, then gives up with a clear message.

The lock is held by the operating system, not by the file being there: when a job ends, even by
crashing, Windows lets go of it, so a stale lock can't block the next night. A replay writes
data/replay.db instead, so it doesn't need the lock.

    with JobLock(path, job="update", wait_minutes=20):
        ...the job...
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.data.errors import DataError

if os.name == "nt":
    import msvcrt

    def _try_lock(fd: int) -> bool:
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)  # the file's first byte; fails at once if another job has it
        except OSError:
            return False
        return True

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


class JobBusyError(DataError):
    """Another job held the lock for longer than this one was willing to wait."""


class JobLock:
    """data/job.lock, held while a job runs."""

    def __init__(self, path: Path, job: str, wait_minutes: float, *, poll_seconds: float = 5.0,
                 sleep: Callable[[float], Any] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 on_wait: Callable[[str], Any] | None = None) -> None:
        self.path = Path(path)
        self.job = job
        self.wait_seconds = float(wait_minutes) * 60
        self.poll_seconds = poll_seconds
        self._sleep = sleep
        self._clock = clock
        self._on_wait = on_wait
        self._fd: int | None = None

    @property
    def held(self) -> bool:
        return self._fd is not None

    def acquire(self) -> None:
        """Take the lock, waiting for another job to finish if need be."""
        if self._fd is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        started, told = self._clock(), False
        while not _try_lock(fd):
            waited = self._clock() - started
            if waited >= self.wait_seconds:
                os.close(fd)
                raise JobBusyError(
                    f"Another Project PS5 job was still running after {waited / 60:.0f} minutes, so this {self.job} "
                    "run gave up without changing anything. If it keeps happening, look in Task Manager for a "
                    "python or pythonw process that seems stuck, end it, and run the job again."
                )
            if not told and self._on_wait is not None:
                self._on_wait(f"Another Project PS5 job is running; {self.job} waits for it to finish.")
                told = True
            self._sleep(self.poll_seconds)
        self._fd = fd

    def release(self) -> None:
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            _unlock(fd)
        finally:
            os.close(fd)

    def sleep(self, seconds: float) -> None:
        """Wait without the lock, so another job can run meanwhile, then take it back."""
        self.release()
        self._sleep(seconds)
        self.acquire()

    def __enter__(self) -> JobLock:
        self.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


def job_lock(config: Any, job: str, on_wait: Callable[[str], Any] | None = None) -> JobLock:
    """The lock for a live run of one job: data/job.lock, next to live.db."""
    path = config.path(config.settings.paths.live_db).with_name("job.lock")
    return JobLock(path, job, config.settings.pipeline.lock_wait_minutes, on_wait=on_wait)


def command_lock(config: Any, command: str) -> JobLock:
    """The lock for a Telegram command that writes: it waits for a running job only briefly (a few minutes)."""
    path = config.path(config.settings.paths.live_db).with_name("job.lock")
    return JobLock(path, f"/{command}", config.settings.pipeline.command_wait_minutes)
