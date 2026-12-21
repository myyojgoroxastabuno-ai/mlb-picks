"""The repo's own safety rules: what git keeps off GitHub, and what Claude Code may not open."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

needs_git = pytest.mark.skipif(
    shutil.which("git") is None or not (REPO / ".git").exists(),
    reason="needs git and a clone of the repo",
)


def ignored(path: str) -> bool:
    """True if git leaves this path out of commits, so it never reaches GitHub."""
    result = subprocess.run(["git", "check-ignore", "-q", path], cwd=REPO, check=False)
    if result.returncode not in (0, 1):
        pytest.skip("git check-ignore doesn't work in this folder")
    return result.returncode == 0


@needs_git
@pytest.mark.parametrize(
    "path",
    [
        "config/secrets.toml", "data/mlb.db", "data/live.db", "data/raw/retrosheet/2021csvs.zip",
        "logs/2027-04-01.log", ".venv/pyvenv.cfg",
    ],
)
def test_secrets_and_local_files_stay_off_github(path: str) -> None:
    assert ignored(path), f"{path} would be committed"


@needs_git
@pytest.mark.parametrize(
    "path",
    [
        "config/settings.toml",
        "config/secrets.example.toml",
        "src/data/__init__.py",  # our data-source code shares the name data/ with the ignored data folder
        "src/data/retrosheet.py",
        "data/static/teams.csv",  # small files we write by hand live in data/static/ and are committed
        "data/static/parks.csv",
        "tests/samples/telegram_getupdates.json",
        "tests/samples/retrosheet_2021/gameinfo.csv",
    ],
)
def test_project_files_are_committed(path: str) -> None:
    assert not ignored(path), f"{path} would be left out of git"


def test_claude_code_may_not_open_the_secrets_file() -> None:
    settings = json.loads((REPO / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert "Read(./config/secrets.toml)" in settings["permissions"]["deny"]
