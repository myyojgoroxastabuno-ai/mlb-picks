"""Tests for src/doctor.py: one green or red line per part, and never a secret on screen."""

from __future__ import annotations

import io
from importlib import metadata

import pytest

from src.doctor import (
    FAIL,
    OK,
    WARN,
    Check,
    check_packages,
    check_python,
    main,
    read_pins,
    render,
    run_checks,
    use_color,
)

GOOD_REPLIES = [
    {"ok": True, "result": {"id": 1, "is_bot": True, "username": "ps5_test_bot"}},
    {"ok": True, "result": {"id": 987654321, "type": "private"}},
]


class FakeTelegram:
    def __init__(self, replies):
        self.replies = list(replies)
        self.methods = []

    def __call__(self, method, token, payload):
        self.methods.append(method)
        return self.replies.pop(0)


@pytest.fixture
def ready(project):
    """A project that should be all green: a .venv folder and requirements pinned to what's installed."""
    (project / ".venv").mkdir()
    (project / "requirements.txt").write_text(f"pytest=={metadata.version('pytest')}\n", encoding="utf-8")
    return project


def statuses(checks):
    return {check.name: check.status for check in checks}


def test_all_green_when_everything_is_set_up(ready):
    fake = FakeTelegram(GOOD_REPLIES)
    checks = run_checks(ready, environ={}, transport=fake, prefix=str(ready / ".venv"))
    assert statuses(checks) == {
        "Python": OK, "Packages": OK, "Settings": OK, "Secrets": OK,
        "History DB": OK, "Live DB": OK, "Telegram": OK,
    }
    assert fake.methods == ["getMe", "getChat"]  # nothing was sent
    assert (ready / "data" / "mlb.db").exists() and (ready / "data" / "live.db").exists()
    assert "All green" in render(checks)


def test_report_never_shows_a_secret(ready):
    stream = io.StringIO()
    main(ready, stream=stream, environ={}, transport=FakeTelegram(GOOD_REPLIES))
    text = stream.getvalue()
    assert "FAKE-TOKEN" not in text and "987654321" not in text and "fake-odds-api-key" not in text
    assert "values hidden" in text


def test_missing_secret_is_red_with_the_fix(ready):
    (ready / "config/secrets.toml").write_text('[telegram]\nbot_token = "123:abcdef"\n', encoding="utf-8")
    stream = io.StringIO()
    code = main(ready, stream=stream, environ={}, transport=FakeTelegram(GOOD_REPLIES))
    text = " ".join(stream.getvalue().split())  # the fix is wrapped over several lines
    assert code == 1
    assert "FAIL Secrets" in text and "1 of 3 present; missing: telegram.chat_id, odds_api.key" in text
    assert "under [telegram] as chat_id" in text
    assert "Telegram" in text and "skipped" in text


def test_wrong_token_turns_telegram_red(ready):
    fake = FakeTelegram([{"ok": False, "error_code": 401, "description": "Unauthorized"}])
    checks = run_checks(ready, environ={}, transport=fake, prefix=str(ready / ".venv"))
    telegram = checks[-1]
    assert telegram.status == FAIL and "bot token is wrong" in telegram.detail


def test_unexpected_telegram_problem_is_a_red_line_not_a_crash(ready):
    def broken(method, token, payload):
        raise RuntimeError(f"boom with {token}")

    telegram = run_checks(ready, environ={}, transport=broken, prefix=str(ready / ".venv"))[-1]
    assert telegram.status == FAIL and "boom" in telegram.detail and "FAKE-TOKEN" not in telegram.detail


def test_settings_typo_skips_the_checks_that_need_settings(ready):
    (ready / "config/settings.toml").write_text("[money\n", encoding="utf-8")
    checks = run_checks(ready, environ={}, transport=FakeTelegram([]), prefix=str(ready / ".venv"))
    assert statuses(checks)["Settings"] == FAIL
    assert [c.detail for c in checks if c.name in ("Databases", "Telegram")] == ["skipped until the settings load"] * 2


def test_environment_override_is_counted_and_a_typo_is_flagged(ready):
    env = {"PS5_MONEY_MIN_EDGE": "0.04", "PS5_MONEY_MIN_EGDE": "0.04"}
    checks = run_checks(ready, environ=env, transport=FakeTelegram(GOOD_REPLIES), prefix=str(ready / ".venv"))
    settings = next(c for c in checks if c.name == "Settings")
    assert settings.status == WARN
    assert "1 overridden by environment variables" in settings.detail
    assert "PS5_MONEY_MIN_EGDE matches no setting" in settings.detail


def test_python_must_be_3_12(tmp_path):
    check = check_python(tmp_path, version=(3, 13, 1), prefix=str(tmp_path), environ={})
    assert check.status == FAIL and "py install 3.12" in check.fix
    no_venv = check_python(tmp_path, version=(3, 12, 10), prefix="/usr", environ={})
    assert no_venv.status == WARN and "no .venv folder yet" in no_venv.detail
    (tmp_path / ".venv").mkdir()
    outside = check_python(tmp_path, version=(3, 12, 10), prefix="/usr", environ={})
    assert outside.status == WARN and "not inside .venv" in outside.detail
    inside = check_python(tmp_path, version=(3, 12, 10), prefix=str(tmp_path / ".venv"), environ={})
    assert inside.status == OK and inside.detail == "Python 3.12.10, inside .venv"
    assert check_python(tmp_path, version=(3, 12, 10), prefix="/usr", environ={"CI": "true"}).status == OK


def test_packages_missing_or_wrong_version(tmp_path):
    pytest_version = metadata.version("pytest")
    (tmp_path / "requirements.txt").write_text(
        f"# comment line\npytest=={pytest_version}  # tests\nno-such-package-ps5==1.0\n", encoding="utf-8"
    )
    check = check_packages(tmp_path)
    assert check.status == FAIL and "no-such-package-ps5" in check.detail
    assert "pip install -r requirements.txt" in check.fix
    (tmp_path / "requirements.txt").write_text("pytest==0.0.1\n", encoding="utf-8")
    assert "wrong versions" in check_packages(tmp_path).detail


def test_missing_packages_skip_everything_after(ready):
    (ready / "requirements.txt").write_text("no-such-package-ps5==1.0\n", encoding="utf-8")
    checks = run_checks(ready, environ={}, transport=FakeTelegram([]), prefix=str(ready / ".venv"))
    assert all(c.status == FAIL and "skipped" in c.detail for c in checks[2:])


def test_read_pins_normalizes_names(tmp_path):
    (tmp_path / "requirements.txt").write_text("SQLAlchemy==2.1.10\ntyping_extensions==4.16.0\n\n", encoding="utf-8")
    assert read_pins(tmp_path / "requirements.txt") == {"sqlalchemy": "2.1.10", "typing-extensions": "4.16.0"}


def test_onedrive_folder_gets_a_warning(tmp_path, project):
    import shutil

    onedrive = tmp_path / "OneDrive" / "mlb-picks"
    shutil.copytree(project, onedrive)
    (onedrive / ".venv").mkdir()
    (onedrive / "requirements.txt").write_text(f"pytest=={metadata.version('pytest')}\n", encoding="utf-8")
    checks = run_checks(onedrive, environ={}, transport=FakeTelegram(GOOD_REPLIES), prefix=str(onedrive / ".venv"))
    assert statuses(checks).get("Folder") == WARN


def test_render_lists_fixes_only_for_lines_that_are_not_green():
    text = render([Check("Python", OK, "Python 3.12.10", "never shown"), Check("Secrets", FAIL, "missing", "do this")])
    assert "never shown" not in text
    assert "-> do this" in text
    assert "1 red line. Fix it" in text


def test_no_colors_when_not_on_a_screen_or_when_asked():
    assert use_color(io.StringIO(), environ={}) is False

    class Screen(io.StringIO):
        def isatty(self):
            return True

    assert use_color(Screen(), environ={"NO_COLOR": "1"}) is False
