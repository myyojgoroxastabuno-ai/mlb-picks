"""Tests for src/logs.py: plain-English lines on the screen and in one file per Manila day."""

from __future__ import annotations

import io
from datetime import datetime

from src.logs import FILE_ONLY, get_logger, setup_logging
from src.timeutil import MANILA, UTC


class Clock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment


def test_lines_go_to_the_screen_and_to_todays_file(tmp_path):
    screen = io.StringIO()
    clock = Clock(datetime(2027, 4, 1, 7, 0, tzinfo=UTC))  # 3 PM in Manila
    setup_logging(tmp_path / "logs", stream=screen, clock=clock)
    get_logger("daily").info("Found 15 games")
    log_file = tmp_path / "logs" / "2027-04-01.log"
    assert log_file.exists()
    assert "INFO     ps5.daily: Found 15 games" in log_file.read_text(encoding="utf-8")
    assert "Found 15 games" in screen.getvalue()
    assert "INFO" not in screen.getvalue()  # the screen stays short for ordinary lines


def test_file_is_named_by_the_manila_date(tmp_path):
    clock = Clock(datetime(2027, 4, 1, 17, 0, tzinfo=UTC))  # already 2 April, 1 AM in Manila
    setup_logging(tmp_path, console=False, clock=clock)
    get_logger("update").info("Re-checked 2 games")
    assert (tmp_path / "2027-04-02.log").exists()


def test_a_long_running_program_moves_to_the_next_days_file(tmp_path):
    clock = Clock(datetime(2027, 4, 1, 15, 59, tzinfo=UTC))  # 11:59 PM in Manila
    setup_logging(tmp_path, console=False, clock=clock)
    log = get_logger("bot")
    log.info("before midnight")
    clock.moment = datetime(2027, 4, 1, 16, 1, tzinfo=UTC)  # 12:01 AM in Manila
    log.info("after midnight")
    assert "before midnight" in (tmp_path / "2027-04-01.log").read_text(encoding="utf-8")
    assert "after midnight" in (tmp_path / "2027-04-02.log").read_text(encoding="utf-8")


def test_warnings_show_their_level_on_screen(tmp_path):
    screen = io.StringIO()
    setup_logging(tmp_path, stream=screen)
    get_logger("health").warning("Odds are stale")
    assert "WARNING: Odds are stale" in screen.getvalue()


def test_lines_show_manila_time(tmp_path):
    setup_logging(tmp_path, console=False)
    record_time = datetime.now(MANILA)
    get_logger("x").info("hello")
    text = next(tmp_path.glob("*.log")).read_text(encoding="utf-8")
    assert text.startswith(record_time.strftime("%Y-%m-%d %H"))


def test_secrets_are_hidden_in_every_line_and_traceback(tmp_path):
    screen = io.StringIO()
    setup_logging(tmp_path, stream=screen, redact=lambda text: text.replace("SECRET-TOKEN", "***"))
    log = get_logger("bot")
    log.info("calling https://api.telegram.org/botSECRET-TOKEN/getMe")
    try:
        raise ConnectionError("failed to reach /botSECRET-TOKEN/sendMessage")
    except ConnectionError:
        log.exception("Telegram failed")
    written = next(tmp_path.glob("*.log")).read_text(encoding="utf-8") + screen.getvalue()
    assert "SECRET-TOKEN" not in written
    assert written.count("***") >= 3


def test_calling_setup_twice_does_not_double_lines(tmp_path):
    screen = io.StringIO()
    setup_logging(tmp_path, stream=screen)
    setup_logging(tmp_path, stream=screen)
    get_logger("x").info("once")
    assert screen.getvalue().count("once") == 1
    assert next(tmp_path.glob("*.log")).read_text(encoding="utf-8").count("once") == 1


def test_file_only_lines_skip_the_screen(tmp_path):
    screen = io.StringIO()
    setup_logging(tmp_path, stream=screen)
    get_logger("hello").error("hello failed: Telegram refused", extra=FILE_ONLY)
    assert "Telegram refused" in next(tmp_path.glob("*.log")).read_text(encoding="utf-8")
    assert screen.getvalue() == ""


def test_without_a_screen_lines_still_reach_the_file(tmp_path, monkeypatch):
    # pythonw.exe (how Task Scheduler runs the jobs) has no screen: sys.stderr is None
    monkeypatch.setattr("sys.stderr", None)
    clock = Clock(datetime(2027, 4, 1, 7, 0, tzinfo=UTC))
    root = setup_logging(tmp_path / "logs", clock=clock)
    get_logger("daily").warning("No odds yet")
    assert len(root.handlers) == 1  # the file only
    assert "WARNING  ps5.daily: No odds yet" in (tmp_path / "logs" / "2027-04-01.log").read_text(encoding="utf-8")
