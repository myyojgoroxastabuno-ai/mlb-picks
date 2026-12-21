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
    """A throwaway project folder with the real settings, the example file and fake secrets."""
    (tmp_path / "config").mkdir()
    for name in ("settings.toml", "secrets.example.toml"):
        shutil.copy(REPO / "config" / name, tmp_path / "config" / name)
    (tmp_path / "config" / "secrets.toml").write_text(FAKE_SECRETS, encoding="utf-8")
    return tmp_path


@pytest.fixture
def config(project: Path) -> Config:
    """Settings and fake secrets for the throwaway project."""
    return load_config(project, environ={})
