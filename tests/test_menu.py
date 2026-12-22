"""Tests for src/menu.py: the numbered menu runs the same commands I could type (fakes only, nothing really runs)."""

from __future__ import annotations

from pathlib import Path

import pytest

import manage
from src.menu import CHOICES, OPEN_HELP, PULL, Runner, menu_text, pick, run_menu

PYTHON = "python"


class Fakes:
    """Records each command and file instead of running or opening it."""

    def __init__(self, root: Path, codes: dict[str, int] | None = None, on_pull=None) -> None:
        self.root = root
        self.commands: list[list[str]] = []
        self.opened: list[Path] = []
        self.shown: list[str] = []
        self.codes = codes or {}
        self.on_pull = on_pull

    def call(self, command: list[str]) -> int:
        self.commands.append(command)
        if command == list(PULL) and self.on_pull:
            self.on_pull()
        return self.codes.get(command[-1], 0)

    def runner(self) -> Runner:
        return Runner(self.root, PYTHON, self.call, self.opened.append, self.shown.append, lambda: "2027-04-01.log")

    def typed(self, root: Path, *steps: str) -> list[list[str]]:
        return [[PYTHON, str(root / "manage.py"), *step.split()] for step in steps]


def answers(*typed: str):
    queue = list(typed)

    def read(prompt: str) -> str:
        if not queue:
            raise EOFError
        return queue.pop(0)

    return read


def number(label_start: str) -> str:
    return str(next(i for i, c in enumerate(CHOICES, start=1) if c.label.startswith(label_start)))


def test_the_menu_lists_every_choice_by_number():
    text = menu_text(["Project PS5", "Paper test starts Wed 24 Mar."])
    for i, choice in enumerate(CHOICES, start=1):
        assert f"{i:>3}  {choice.label}" in text
    assert "Paper test starts Wed 24 Mar." in text and "    0  Quit" in text
    assert [line.strip() for line in text.split("\n") if line.strip() in ("Every day", "Checks", "Setup and fixes")] \
        == ["Every day", "Checks", "Setup and fixes"]


def test_only_numbers_on_the_list_count():
    assert pick("1") is CHOICES[0] and pick(" 2 ") is CHOICES[1]
    assert pick(str(len(CHOICES))) is CHOICES[-1]
    assert [pick(x) for x in ("", "abc", "-1", str(len(CHOICES) + 1), "1.5")] == [None] * 5


def test_each_choice_runs_its_commands_then_comes_back(tmp_path):
    fakes, shown = Fakes(tmp_path), []
    read = answers(number("See today's"), "", number("Check that everything"), "", "0")
    assert run_menu(fakes.runner(), read=read, write=shown.append) == 0
    assert fakes.commands == fakes.typed(tmp_path, "ask /today", "doctor", "launch-check")
    assert "\n> python manage.py launch-check\n" in fakes.shown
    assert sum("What do you want to do?" in s for s in shown) == 3  # the menu again after each choice


def test_a_failed_step_stops_the_ones_after_it(tmp_path):
    fakes = Fakes(tmp_path, codes={"doctor": 1})
    run_menu(fakes.runner(), read=answers(number("Check that everything"), "", "0"), write=lambda s: None)
    assert fakes.commands == fakes.typed(tmp_path, "doctor")


def test_anything_else_gets_a_hint_and_the_menu_again(tmp_path):
    fakes, shown = Fakes(tmp_path), []
    run_menu(fakes.runner(), read=answers("hello", "99", "q"), write=shown.append)
    assert "\nhello isn't on the list. Type one of the numbers, like 1." in shown
    assert "\n99 isn't on the list. Type one of the numbers, like 1." in shown
    assert fakes.commands == []


def test_closing_the_input_or_ctrl_c_quits_cleanly(tmp_path):
    def interrupted(prompt: str) -> str:
        raise KeyboardInterrupt

    assert run_menu(Fakes(tmp_path).runner(), read=answers(), write=lambda s: None) == 0
    assert run_menu(Fakes(tmp_path).runner(), read=interrupted, write=lambda s: None) == 0


def test_ctrl_c_during_a_command_goes_back_to_the_menu(tmp_path):
    class Stopping(Fakes):
        def call(self, command):
            super().call(command)
            raise KeyboardInterrupt

    fakes, shown = Stopping(tmp_path), []
    run_menu(fakes.runner(), read=answers(number("Start the Telegram bot"), "", "0"), write=shown.append)
    assert fakes.commands == fakes.typed(tmp_path, "bot") and "\nStopped." in shown


def test_getting_the_latest_version_reinstalls_packages_only_when_they_changed(tmp_path):
    requirements = tmp_path / "requirements.txt"
    requirements.write_text("pytest==8.0\n", encoding="utf-8")
    same = Fakes(tmp_path)
    same.runner().run(pick(number("Get the latest")))
    assert same.commands == [["git", "pull"]]
    changed = Fakes(tmp_path, on_pull=lambda: requirements.write_text("pytest==8.1\n", encoding="utf-8"))
    changed.runner().run(pick(number("Get the latest")))
    assert changed.commands == [["git", "pull"], [PYTHON, "-m", "pip", "install", "-r", str(requirements)]]


def test_a_failed_pull_says_to_ask_before_anything_else(tmp_path):
    fakes = Fakes(tmp_path, codes={"pull": 1})
    fakes.runner().run(pick(number("Get the latest")))
    assert fakes.commands == [["git", "pull"]]
    assert any("ask Claude before doing anything else" in s for s in fakes.shown)


def test_the_help_page_and_todays_log_open_with_their_usual_program(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / OPEN_HELP[1]).write_text("# When something breaks\n", encoding="utf-8")
    fakes = Fakes(tmp_path)
    fakes.runner().run(pick(number('Open the "when')))
    assert fakes.opened == [tmp_path / "docs" / "when-something-breaks.md"]
    fakes.runner().run(pick(number("Open today's log")))  # no job has written today's log yet
    assert fakes.opened == [tmp_path / "docs" / "when-something-breaks.md"]
    assert "\nlogs/2027-04-01.log doesn't exist yet: no job has run today." in fakes.shown
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "2027-04-01.log").write_text("ok\n", encoding="utf-8")
    fakes.runner().run(pick(number("Open today's log")))
    assert fakes.opened[-1] == tmp_path / "logs" / "2027-04-01.log"


def test_the_menu_command_shows_the_paper_test_line(project, monkeypatch, capsys):
    monkeypatch.setattr(manage, "ROOT", project)
    monkeypatch.setattr("builtins.input", answers("0"))
    assert manage.main(["menu"]) == 0
    out = capsys.readouterr().out
    assert "Project PS5 · " in out and "Paper test not started yet." in out and "What do you want to do?" in out


def test_the_double_click_file_opens_the_menu():
    launcher = (Path(__file__).parents[1] / "PS5.bat").read_bytes()
    assert b"\r\n" in launcher and b"\n" not in launcher.replace(b"\r\n", b"")  # Windows line endings only
    text = launcher.decode("ascii")
    assert 'cd /d "%~dp0"' in text  # runs from the project folder, wherever it was double-clicked from
    assert '".venv\\Scripts\\python.exe" manage.py menu' in text


@pytest.mark.parametrize("choice", CHOICES, ids=lambda c: c.label[:30])
def test_every_command_in_the_menu_exists(choice):
    commands = set(manage.build_parser()._subparsers._group_actions[0].choices)
    for step in choice.steps:
        if step[0] not in ("git", "open", "open-log"):
            assert step[0] in commands
