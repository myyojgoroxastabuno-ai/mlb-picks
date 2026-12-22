"""python manage.py menu: a numbered menu for the everyday commands, so nobody has to type them.

Double-click PS5.bat in the project folder to open it on Windows. Each choice runs the same
python manage.py command you could type yourself, in the same window, then comes back to the menu.
Ctrl+C stops the command that is running (like the bot) and returns to the menu.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

PULL = ("git", "pull")  # a step that isn't a manage.py command
OPEN_HELP = ("open", "docs/when-something-breaks.md")
OPEN_LOG = ("open-log",)
STOP_WAIT_SECONDS = 15  # after Ctrl+C, how long a command gets to stop by itself


@dataclass(frozen=True)
class Choice:
    """One line of the menu."""

    group: str
    label: str
    steps: tuple[tuple[str, ...], ...]  # each a manage.py command (or one of the special steps above)


CHOICES = (
    Choice("Every day", "See today's picks and price checks", (("ask", "/today"),)),
    Choice("Every day", "See the paper test so far (bankroll, record, go-live gate)", (("ask", "/stats"),)),
    Choice("Every day", "Make today's picks now, if the 3 PM message didn't come (safe to repeat)", (("daily",),)),
    Choice("Every day", "Grade the latest games now, if the 2 PM results didn't come (safe to repeat)",
           (("results",),)),
    Choice("Checks", "Check that everything works (doctor, then the launch check)", (("doctor",), ("launch-check",))),
    Choice("Checks", "Check the data sources (MLB, The Odds API, the weather)", (("health",),)),
    Choice("Setup and fixes", "Start the Telegram bot in this window (Ctrl+C stops it)", (("bot",),)),
    Choice("Setup and fixes", "Set up the automatic jobs and the bot in Task Scheduler (once)", (("tasks", "--add"),)),
    Choice("Setup and fixes", "Get the latest version of Project PS5 (git pull)", (PULL,)),
    Choice("Setup and fixes", 'Open the "when something breaks" page', (OPEN_HELP,)),
    Choice("Setup and fixes", "Open today's log file", (OPEN_LOG,)),
)


def menu_text(header: Sequence[str] = ()) -> str:
    lines = ["", "=" * 60, *header, "", "What do you want to do?"]
    group = None
    for number, choice in enumerate(CHOICES, start=1):
        if choice.group != group:
            group = choice.group
            lines += ["", f"  {group}"]
        lines.append(f"  {number:>3}  {choice.label}")
    lines += ["", "    0  Quit", ""]
    return "\n".join(lines)


def pick(answer: str) -> Choice | None:
    """The choice for what I typed, or None for anything that isn't a number on the list."""
    text = answer.strip()
    if not text.isdigit():
        return None
    number = int(text)
    return CHOICES[number - 1] if 1 <= number <= len(CHOICES) else None


class Runner:
    """Runs a menu choice's steps in this window, one after another."""

    def __init__(self, root: Path, python: str = sys.executable, call: Callable[[list[str]], int] | None = None,
                 opener: Callable[[Path], None] | None = None, write: Callable[[str], None] = print,
                 log_name: Callable[[], str] | None = None) -> None:
        self.root = root
        self.python = python
        self.call = call or self._call
        self.opener = opener or self._open
        self.write = write
        self.log_name = log_name or _todays_log

    def run(self, choice: Choice) -> None:
        for step in choice.steps:
            if self.step(step) != 0:
                break  # the command explained what went wrong; the next step would only repeat it

    def step(self, step: tuple[str, ...]) -> int:
        if step == PULL:
            return self.pull()
        if step == OPEN_HELP:
            return self.open(self.root / step[1])
        if step == OPEN_LOG:
            return self.open(self.root / "logs" / self.log_name())
        self.write(f"\n> python manage.py {' '.join(step)}\n")
        return self.call([self.python, str(self.root / "manage.py"), *step])

    def pull(self) -> int:
        """git pull, then install the packages again if requirements.txt changed."""
        before = _digest(self.root / "requirements.txt")
        self.write("\n> git pull\n")
        code = self.call(list(PULL))
        if code != 0:
            self.write("git pull didn't work: read the message above. If it mentions your own changes, ask Claude "
                       "before doing anything else, so nothing gets lost.")
            return code
        if _digest(self.root / "requirements.txt") != before:
            self.write("\nThe list of packages changed, so they're installed again:\n")
            return self.call([self.python, "-m", "pip", "install", "-r", str(self.root / "requirements.txt")])
        return 0

    def open(self, path: Path) -> int:
        if not path.exists():
            self.write(f"\n{path.relative_to(self.root).as_posix()} doesn't exist yet: no job has run today.")
            return 1
        self.write(f"\nOpening {path.relative_to(self.root).as_posix()}")
        self.opener(path)
        return 0

    def _call(self, command: list[str]) -> int:
        process = subprocess.Popen(command, cwd=self.root)
        try:
            return process.wait()
        except KeyboardInterrupt:  # Ctrl+C reached the command too: let it stop by itself
            try:
                return process.wait(timeout=STOP_WAIT_SECONDS)
            except (KeyboardInterrupt, subprocess.TimeoutExpired):
                process.kill()
                return process.wait()

    @staticmethod
    def _open(path: Path) -> None:
        if os.name == "nt":
            os.startfile(path)  # type: ignore[attr-defined]  # opens it with its usual program
        else:
            print(f"Open this file: {path}")


def _digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def _todays_log() -> str:
    from src.timeutil import now_utc, to_manila

    return f"{to_manila(now_utc()).date().isoformat()}.log"


def run_menu(runner: Runner, header: Callable[[], Sequence[str]] = tuple, read: Callable[[str], str] | None = None,
             write: Callable[[str], None] = print) -> int:
    """Show the menu until I choose 0. Returns 0."""
    read = read or input  # looked up now, so a test can stand in for the keyboard
    while True:
        write(menu_text(header()))
        try:
            answer = read("Type a number and press Enter: ")
        except (EOFError, KeyboardInterrupt):
            write("")
            return 0
        if answer.strip() in ("0", "q", "quit", "exit"):
            return 0
        choice = pick(answer)
        if choice is None:
            write(f"\n{answer.strip() or 'Nothing'} isn't on the list. Type one of the numbers, like 1.")
            continue
        try:
            runner.run(choice)
        except KeyboardInterrupt:
            write("\nStopped.")
        try:
            read("\nPress Enter to go back to the menu.")
        except (EOFError, KeyboardInterrupt):
            write("")
            return 0
