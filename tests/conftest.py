"""Shared test helpers.

Two rules hold for every test: no internet (any attempt fails loudly), and no real
settings or secrets from this laptop (each test gets its own throwaway project folder).
"""

from __future__ import annotations

import logging
import os
import shutil
import socket
from collections.abc import Iterator
from pathlib import Path

import pytest

from src.config import Config, load_config

REPO = Path(__file__).resolve().parent.parent

FAKE_SECRETS = """\
[telegram]
bot_token = "123456789:FAKE-TOKEN-FOR-TESTS"
chat_id = "987654321"

[odds_api]
key = "fake-odds-api-key-for-tests"
"""


@pytest.fixture(autouse=True)
def no_internet() -> Iterator[None]:
    """Make any network connection fail, so a test can never call Telegram or a data source.

    It uses its own MonkeyPatch, so a test that calls monkeypatch.undo() can't switch it off.
    """

    def refuse(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Tests must not use the internet. Use a fake or a saved sample in tests/samples/.")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", refuse)
        patch.setattr(socket.socket, "connect_ex", refuse)
        patch.setattr(socket, "create_connection", refuse)
        yield


@pytest.fixture(autouse=True)
def no_ps5_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ignore any PS5_ environment variables on the computer running the tests."""
    for name in list(os.environ):
        if name.startswith("PS5_"):
            monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def fresh_logging() -> Iterator[None]:
    """Remove the project's log handlers after each test, so one test's log files never leak into the next."""
    yield
    root = logging.getLogger("ps5")
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A throwaway project folder with the real settings (but the test blend and no paper test start date), the
    example file and fake secrets."""
    (tmp_path / "config").mkdir()
    for name in ("settings.toml", "secrets.example.toml"):
        shutil.copy(REPO / "config" / name, tmp_path / "config" / name)
    pin_test_blend(tmp_path / "config" / "settings.toml")
    (tmp_path / "config" / "secrets.toml").write_text(FAKE_SECRETS, encoding="utf-8")
    return tmp_path


# The made-up days in the pipeline tests were worked out with this blend (Phase 5's first fit, with its home
# bonus). Tests keep it, so refitting the real [blend] settings between seasons never changes a test's day.
TEST_BLEND = {"home_bonus": "true", "intercept": "0.0765", "market_weight": "0.7036", "model_weight": "0.2295"}
# Tests start with no paper test; each test that needs one sets its own start date.
TEST_SETTINGS = {"[blend]": TEST_BLEND, "[paper_test]": {"start_date": '""'}}


def pin_test_blend(settings_path: Path) -> None:
    """Put TEST_SETTINGS (the test blend, no paper test start date) into a copied settings file."""
    lines = settings_path.read_text(encoding="utf-8").split("\n")
    section = None
    for i, line in enumerate(lines):
        if line.startswith("["):
            section = line.strip()
        key = line.split("=", 1)[0].strip()
        pinned = TEST_SETTINGS.get(section or "", {})
        if "=" in line and key in pinned:
            lines[i] = f"{key} = {pinned[key]}"
    settings_path.write_text("\n".join(lines), encoding="utf-8")


@pytest.fixture
def config(project: Path) -> Config:
    """Settings and fake secrets for the throwaway project."""
    return load_config(project, environ={})
