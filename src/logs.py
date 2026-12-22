"""Plain-English logs, shown on the screen and saved to logs/, one file per day.

Each file is named by its Manila date, like logs/2027-04-01.log, and every line shows
Manila time. A program that keeps running past midnight moves on to the next day's file.

Use it like this:
    from src.logs import get_logger, setup_logging
    setup_logging(config.path(config.settings.paths.logs_dir))
    log = get_logger("daily")
    log.info("Found 15 games for 1 April")
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TextIO

from src.timeutil import MANILA, now_utc

ROOT_LOGGER = "ps5"
FILE_ONLY = {"file_only": True}  # log.error("...", extra=FILE_ONLY) writes to the file but not the screen


def get_logger(name: str) -> logging.Logger:
    """A logger for one part of the project, such as 'daily' or 'bot'."""
    return logging.getLogger(f"{ROOT_LOGGER}.{name}")


class ManilaFormatter(logging.Formatter):
    """Writes each line with Manila time, whatever the computer's own clock zone."""

    def __init__(self, fmt: str, with_date: bool) -> None:
        super().__init__(fmt)
        self._time_format = "%Y-%m-%d %H:%M:%S" if with_date else "%H:%M:%S"

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:  # noqa: N802
        return datetime.fromtimestamp(record.created, MANILA).strftime(self._time_format)


class ConsoleFormatter(ManilaFormatter):
    """Short screen lines: the time and the message, plus the level for warnings and errors."""

    def __init__(self) -> None:
        super().__init__("%(asctime)s  %(message)s", with_date=False)

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        if record.levelno >= logging.WARNING:
            clock, _, rest = line.partition("  ")
            line = f"{clock}  {record.levelname}: {rest}"
        return line


def shown_on_screen(record: logging.LogRecord) -> bool:
    """False for lines logged with extra=FILE_ONLY, which the screen already shows another way."""
    return not getattr(record, "file_only", False)


class RedactFilter(logging.Filter):
    """Hides secrets (like the bot token inside a web address) before a line is written."""

    def __init__(self, redact: Callable[[str], str]) -> None:
        super().__init__()
        self._redact = redact

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        cleaned = self._redact(message)
        if cleaned != message:
            record.msg, record.args = cleaned, None
        if record.exc_info and not record.exc_text:
            record.exc_text = self._redact(logging.Formatter().formatException(record.exc_info))
        return True


class DailyFileHandler(logging.Handler):
    """Appends to logs/<Manila date>.log and switches files when the Manila date changes."""

    def __init__(self, logs_dir: Path, clock: Callable[[], datetime] = now_utc) -> None:
        super().__init__()
        self.logs_dir = Path(logs_dir)
        self._clock = clock
        self._path: Path | None = None
        self._stream: TextIO | None = None

    def current_path(self) -> Path:
        return self.logs_dir / f"{self._clock().astimezone(MANILA).date().isoformat()}.log"

    def emit(self, record: logging.LogRecord) -> None:
        try:
            path = self.current_path()
            if path != self._path or self._stream is None:
                self._close_stream()
                self.logs_dir.mkdir(parents=True, exist_ok=True)
                self._stream = path.open("a", encoding="utf-8")
                self._path = path
            self._stream.write(self.format(record) + "\n")
            self._stream.flush()
        except Exception:  # a logging problem must never crash a job
            self.handleError(record)

    def _close_stream(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None

    def close(self) -> None:
        self.acquire()
        try:
            self._close_stream()
        finally:
            self.release()
        super().close()


def setup_logging(
    logs_dir: Path,
    level: int = logging.INFO,
    console: bool = True,
    stream: TextIO | None = None,
    clock: Callable[[], datetime] = now_utc,
    redact: Callable[[str], str] | None = None,
) -> logging.Logger:
    """Send the project's log lines to the screen and to today's file. Safe to call twice.

    Pass redact=config.secrets.redact so a secret can never end up in a log line.
    """
    root = logging.getLogger(ROOT_LOGGER)
    for handler in list(root.handlers):  # calling it again replaces the old handlers
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)
    root.propagate = False

    to_file = DailyFileHandler(logs_dir, clock=clock)
    to_file.setFormatter(ManilaFormatter("%(asctime)s  %(levelname)-7s  %(name)s: %(message)s", with_date=True))
    handlers: list[logging.Handler] = [to_file]
    screen = stream or sys.stderr  # None under pythonw.exe (a scheduled job): then the file only
    if console and screen is not None:
        to_screen = logging.StreamHandler(screen)
        to_screen.setFormatter(ConsoleFormatter())
        to_screen.addFilter(shown_on_screen)
        handlers.append(to_screen)
    for handler in handlers:
        if redact is not None:
            handler.addFilter(RedactFilter(redact))  # on each handler, so child loggers are covered too
        root.addHandler(handler)
    return root
