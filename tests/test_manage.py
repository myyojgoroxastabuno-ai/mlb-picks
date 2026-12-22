"""Tests for manage.py, the one command file."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime, timedelta
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

import manage
from src.bot.send import TelegramNetworkError
from src.config import MissingSecretError
from src.db import JobRun, open_databases


class FakeTelegram:
    def __init__(self):
        self.sent = []

    def __call__(self, method, token, payload):
        if method == "sendMessage":
            self.sent.append(payload)
            return {"ok": True, "result": {"message_id": len(self.sent)}}
        if method == "getUpdates":
            return {"ok": True, "result": []}
        return {"ok": True, "result": {"username": "ps5_test_bot", "type": "private"}}


@pytest.fixture
def fake_telegram(monkeypatch):
    fake = FakeTelegram()
    monkeypatch.setattr("src.bot.send.requests_transport", fake)
    return fake


@pytest.fixture
def at_project(project, monkeypatch):
    """Point manage.py at the throwaway project instead of this repo."""
    (project / "requirements.txt").write_text(f"pytest=={metadata.version('pytest')}\n", encoding="utf-8")
    monkeypatch.setattr(manage, "ROOT", project)
    return project


def test_no_command_prints_the_help(capsys):
    assert manage.main([]) == 0
    out = capsys.readouterr().out
    for command in ("doctor", "hello", "test", "chat-id", "backfill"):
        assert command in out


def test_hello_sends_the_message_and_records_the_run(at_project, fake_telegram, config):
    assert manage.main(["hello"]) == 0
    assert fake_telegram.sent[0]["text"].startswith("Hello from Project PS5")
    assert fake_telegram.sent[0]["chat_id"] == "987654321"
    dbs = open_databases(config)
    with Session(dbs.live) as session:
        run = session.query(JobRun).one()
    dbs.dispose()
    assert (run.job, run.status) == ("hello", "ok")
    assert list((at_project / "logs").glob("*.log"))  # the run was logged too


def test_hello_without_secrets_explains_and_fails(at_project, fake_telegram, capsys):
    (at_project / "config/secrets.toml").unlink()
    assert manage.main(["hello"]) == 1
    err = capsys.readouterr().err
    assert "The secret telegram.bot_token is missing" in err
    assert "Traceback" not in err
    assert fake_telegram.sent == []


def test_hello_when_telegram_is_unreachable_explains_once(at_project, monkeypatch, capsys, config):
    def unreachable(method, token, payload):
        raise TelegramNetworkError("Couldn't reach Telegram (ConnectionError). Check the internet connection.")

    monkeypatch.setattr("src.bot.send.requests_transport", unreachable)
    monkeypatch.setattr("src.bot.send.time.sleep", lambda seconds: None)  # skip the waits between retries
    assert manage.main(["hello"]) == 1
    err = capsys.readouterr().err
    assert err.count("Couldn't reach Telegram") == 1  # one plain message on screen, not a log line as well
    assert "Traceback" not in err
    log_text = next((at_project / "logs").glob("*.log")).read_text(encoding="utf-8")
    assert "hello failed: TelegramNetworkError" in log_text  # the log file still has it
    dbs = open_databases(config)
    with Session(dbs.live) as session:
        run = session.query(JobRun).one()
    dbs.dispose()
    assert run.status == "failed" and "Couldn't reach Telegram" in run.message


def test_doctor_runs_against_the_project(at_project, fake_telegram, capsys):
    code = manage.main(["doctor"])
    out = capsys.readouterr().out
    assert "Project PS5 doctor" in out and "Secrets" in out and "Telegram" in out
    assert code == 0  # the throwaway project has no .venv, which is only a warning


def test_chat_id_with_no_messages_explains_what_to_do(at_project, fake_telegram, capsys):
    assert manage.main(["chat-id"]) == 1
    assert "press Start" in capsys.readouterr().out


def test_test_command_passes_extra_words_to_pytest(monkeypatch):
    seen = {}

    def fake_call(command, cwd):
        seen["command"], seen["cwd"] = command, cwd
        return 0

    monkeypatch.setattr(manage.subprocess, "call", fake_call)
    assert manage.main(["test", "-k", "config"]) == 0
    assert seen["command"] == [sys.executable, "-m", "pytest", "-k", "config"]
    assert seen["cwd"] == manage.ROOT


def test_unexpected_errors_show_details_and_ask_for_help(monkeypatch, capsys):
    def broken(args):
        raise ZeroDivisionError("oops")

    monkeypatch.setattr(manage, "cmd_doctor", broken)
    assert manage.main(["doctor"]) == 1
    err = capsys.readouterr().err
    assert "ZeroDivisionError" in err and "Copy everything above into Claude" in err


def test_friendly_errors_have_no_traceback(monkeypatch, capsys):
    def missing(args):
        raise MissingSecretError("The secret telegram.chat_id is missing.")

    monkeypatch.setattr(manage, "cmd_hello", missing)
    assert manage.main(["hello"]) == 1
    err = capsys.readouterr().err
    assert "telegram.chat_id is missing" in err and "Traceback" not in err


def test_missing_package_says_how_to_install(monkeypatch, capsys):
    def missing(args):
        raise ModuleNotFoundError("No module named 'sqlalchemy'", name="sqlalchemy")

    monkeypatch.setattr(manage, "cmd_hello", missing)
    assert manage.main(["hello"]) == 1
    assert "pip install -r requirements.txt" in capsys.readouterr().err


def test_venv_python_location():
    root = Path("/project")
    assert manage.venv_python(root, windows=True) == root / ".venv" / "Scripts" / "python.exe"
    assert manage.venv_python(root, windows=False) == root / ".venv" / "bin" / "python"


def test_switches_to_the_project_venv_only_when_needed(tmp_path):
    python = manage.venv_python(tmp_path)
    assert manage.venv_switch(["doctor"], tmp_path, "/usr", {}) is None  # no .venv yet
    python.parent.mkdir(parents=True)
    python.write_text("")
    assert manage.venv_switch(["doctor"], tmp_path, "/usr", {}) == [str(python), str(tmp_path / "manage.py"), "doctor"]
    assert manage.venv_switch(["doctor"], tmp_path, str(tmp_path / ".venv"), {}) is None  # already inside
    assert manage.venv_switch(["doctor"], tmp_path, "/usr", {"PS5_NO_VENV_SWITCH": "1"}) is None


def test_a_job_report_also_goes_to_the_log_file(project, monkeypatch, capsys):
    from src.logs import setup_logging

    setup_logging(project / "logs")
    manage.report("daily", "No picks today.\nThe edges were too small.")
    assert capsys.readouterr().out == "No picks today.\nThe edges were too small.\n"
    [log_file] = (project / "logs").iterdir()
    assert "ps5.daily: Report:\nNo picks today.\nThe edges were too small." in log_file.read_text(encoding="utf-8")


def test_scheduled_runs_have_no_screen(monkeypatch):
    # pythonw.exe gives no sys.stdout or sys.stderr: printing and the UTF-8 switch must not fail
    monkeypatch.setattr("sys.stdout", None)
    monkeypatch.setattr("sys.stderr", None)
    manage.utf8_output()
    print("nowhere")
    assert manage.explain_error(RuntimeError("boom"), ["daily"]) == 1


def test_a_live_job_that_fails_alerts_at_once_without_secrets(config, fake_telegram):
    dbs = open_databases(config)
    try:
        job = SimpleNamespace(replay=False, dbs=dbs)
        day, now = date(2027, 4, 1), datetime(2027, 4, 1, 7, 1, tzinfo=UTC)
        with pytest.raises(ValueError, match="FAKE-TOKEN"), manage.alert_on_failure(config, job, "daily", day, now):
            raise ValueError("the reply to bot123456789:FAKE-TOKEN-FOR-TESTS was empty")
        [alert] = [m["text"] for m in fake_telegram.sent]
        assert alert.startswith("⚠️ PS5 alert: the daily job failed for US date Thu 1 Apr")
        assert "What broke: ValueError: the reply to bot*** was empty." in alert and "FAKE-TOKEN" not in alert
        with pytest.raises(ValueError), manage.alert_on_failure(config, job, "daily", day, now):
            raise ValueError("again")  # the same job and day: no second alert
        assert len(fake_telegram.sent) == 1
        replay = SimpleNamespace(replay=True, dbs=dbs)
        with pytest.raises(ValueError), manage.alert_on_failure(config, replay, "results", day, now):
            raise ValueError("replay")  # a replay shows its error on the screen only
        assert len(fake_telegram.sent) == 1
    finally:
        dbs.dispose()


def test_a_broken_outbox_never_hides_the_jobs_own_error(config, fake_telegram):
    job = SimpleNamespace(replay=False, dbs=SimpleNamespace(live=None))  # no database to save the alert in
    at = datetime(2027, 4, 1, 13, tzinfo=UTC)
    with pytest.raises(KeyError, match="gamePk"), manage.alert_on_failure(config, job, "update", date(2027, 4, 1), at):
        raise KeyError("gamePk")
    assert fake_telegram.sent == []


def test_ask_answers_a_bot_command_here_without_telegram(at_project, fake_telegram, capsys):
    from tests.pipeline_helpers import with_static

    with_static(at_project)
    assert manage.main(["ask", "/help"]) == 0
    assert capsys.readouterr().out.startswith("Commands (numbers are from the 3 PM message):")
    assert manage.main(["ask", "/odds", "4"]) == 0
    assert "I couldn't read that. Send the number, then your book's decimal odds" in capsys.readouterr().out
    assert manage.main(["ask", "/today"]) == 0
    assert "no 3 PM message for this date yet." in capsys.readouterr().out
    assert fake_telegram.sent == []  # nothing goes to Telegram


class BotTelegram(FakeTelegram):
    """FakeTelegram with messages waiting for the bot."""

    def __init__(self, updates):
        super().__init__()
        self.updates, self.polls = updates, []

    def __call__(self, method, token, payload):
        if method == "getUpdates":
            self.polls.append(payload)
            updates, self.updates = self.updates, []
            return {"ok": True, "result": updates}
        return super().__call__(method, token, payload)


def message(number, text, chat="987654321"):
    sent = int(datetime.now(UTC).timestamp())
    return {"update_id": number, "message": {"date": sent, "chat": {"id": int(chat)}, "text": text}}


def test_the_bot_answers_my_waiting_commands_once(at_project, monkeypatch, capsys):
    from tests.pipeline_helpers import with_static

    with_static(at_project)
    fake = BotTelegram([message(7, "/help"), message(8, "/help", chat="555")])
    monkeypatch.setattr("src.bot.send.requests_transport", fake)
    assert manage.main(["bot", "--once"]) == 0
    assert [payload["text"].split(" (")[0] for payload in fake.sent] == ["Commands"]  # nothing to the stranger
    assert fake.polls == [{"timeout": 0, "allowed_updates": ["message"]}]
    assert (at_project / "data" / "telegram_offset.txt").read_text(encoding="utf-8") == "9"
    assert "Answered 1 message(s); ignored 1 from other chats." in capsys.readouterr().out
    assert manage.main(["bot", "--once"]) == 0
    assert fake.polls[-1]["offset"] == 9  # the same messages are never answered twice


def test_the_bot_sends_what_telegram_refused_earlier(at_project, config, monkeypatch):
    from src.bot.outbox import deliver, unsent
    from tests.pipeline_helpers import with_static

    with_static(at_project)

    def offline(text):
        raise TelegramNetworkError("Couldn't reach Telegram (ConnectionError). Check the internet connection.")

    dbs = open_databases(config)
    deliver(dbs.live, "daily:2027-04-01", "daily", date(2027, 4, 1), "⚾ PS5 picks", datetime.now(UTC)
            - timedelta(minutes=3), offline)
    fake = BotTelegram([])
    monkeypatch.setattr("src.bot.send.requests_transport", fake)
    assert manage.main(["bot", "--once"]) == 0
    assert [payload["text"] for payload in fake.sent] == ["⚾ PS5 picks"]
    assert unsent(dbs.live) == []
    dbs.dispose()


def test_only_one_bot_listens_at_a_time(at_project, config, fake_telegram, capsys):
    from src.pipeline.lock import JobLock

    with JobLock(config.path(config.settings.paths.live_db).with_name("bot.lock"), "bot", 0):
        assert manage.main(["bot", "--once"]) == 0
    assert "The bot is already listening on this laptop" in capsys.readouterr().out


def test_the_bot_rehearses_only_on_a_past_date(at_project, fake_telegram, capsys):
    assert manage.main(["bot", "--replay", "2099-04-01"]) != 0
    assert "hasn't come yet" in capsys.readouterr().err
