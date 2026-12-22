"""Tests for manage.py, the one command file."""

from __future__ import annotations

import sys
from importlib import metadata
from pathlib import Path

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
