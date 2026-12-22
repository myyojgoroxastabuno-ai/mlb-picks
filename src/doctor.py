"""The doctor: one green or red line for each thing Project PS5 needs.

Run it with `python manage.py doctor`. It checks Python, the installed packages, the
settings, whether each secret is present (never its value), both databases and Telegram.
It changes nothing, except that it creates the two databases if they don't exist yet.
"""

from __future__ import annotations

import os
import re
import sys
import textwrap
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any, TextIO

from src.config import (
    SECRETS_FILE,
    SETTINGS_FILE,
    Config,
    ConfigError,
    env_var_name,
    load_secrets,
    load_settings,
    unknown_env_vars,
)

OK, WARN, FAIL = "ok", "warn", "fail"
REQUIRED_PYTHON = (3, 12)
VENV_SETUP = r"py -V:3.12 -m venv .venv, then .venv\Scripts\python -m pip install -r requirements.txt"


@dataclass(frozen=True)
class Check:
    """One line of the doctor's report."""

    name: str
    status: str  # ok, warn or fail
    detail: str
    fix: str = ""


def check_python(
    root: Path,
    version: tuple[int, int, int] | None = None,
    prefix: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> Check:
    """Python 3.12, running inside the project's .venv."""
    major, minor, micro = version or tuple(sys.version_info[:3])
    env = os.environ if environ is None else environ
    text = f"Python {major}.{minor}.{micro}"
    if (major, minor) != REQUIRED_PYTHON:
        return Check(
            "Python", FAIL, f"{text}, but Project PS5 uses Python 3.12",
            r"Install it with: py install 3.12. Then rebuild the virtual environment: "
            r"Remove-Item -Recurse -Force .venv, and " + VENV_SETUP,
        )
    venv = root / ".venv"
    if Path(prefix or sys.prefix).resolve() == venv.resolve():
        return Check("Python", OK, f"{text}, inside .venv")
    if env.get("CI"):  # GitHub Actions in version 2 installs packages without a .venv
        return Check("Python", OK, f"{text} (cloud run, no .venv needed)")
    if venv.exists():
        return Check("Python", WARN, f"{text}, but not inside .venv", r"Run commands as python manage.py ...")
    return Check("Python", WARN, f"{text}, and there's no .venv folder yet", "Create it: " + VENV_SETUP)


def read_pins(requirements: Path) -> dict[str, str]:
    """The exact versions requirements.txt asks for, like {'sqlalchemy': '2.1.10'}."""
    pins = {}
    for line in requirements.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        match = re.fullmatch(r"([A-Za-z0-9_.\-]+)\s*==\s*([^\s;]+)", line)
        if match:
            pins[_normalize(match.group(1))] = match.group(2)
    return pins


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def check_packages(root: Path) -> Check:
    """Every package in requirements.txt is installed at its pinned version."""
    requirements = root / "requirements.txt"
    if not requirements.exists():
        return Check("Packages", FAIL, "requirements.txt is missing", "Run: git checkout requirements.txt")
    pins = read_pins(requirements)
    missing, wrong = [], []
    for name, wanted in pins.items():
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            missing.append(name)
            continue
        if installed != wanted:
            wrong.append(f"{name} {installed} (wants {wanted})")
    fix = r"Run: .venv\Scripts\python -m pip install -r requirements.txt"
    if missing:
        shown = ", ".join(missing[:4]) + (" and more" if len(missing) > 4 else "")
        return Check("Packages", FAIL, f"{len(missing)} of {len(pins)} not installed: {shown}", fix)
    if wrong:
        return Check("Packages", FAIL, "wrong versions: " + "; ".join(wrong[:3]), fix)
    return Check("Packages", OK, f"all {len(pins)} installed at the pinned versions")


def check_config(root: Path, environ: Mapping[str, str] | None = None) -> tuple[list[Check], Config | None]:
    """Settings load and make sense, and each secret is present (values are never shown)."""
    env = os.environ if environ is None else environ
    try:
        settings = load_settings(root, env)
    except ConfigError as err:
        return [Check("Settings", FAIL, str(err)), Check("Secrets", FAIL, "skipped until the settings load")], None
    try:
        secrets = load_secrets(root, env)
    except ConfigError as err:
        return [Check("Settings", OK, f"{SETTINGS_FILE} loaded"), Check("Secrets", FAIL, str(err))], None
    config = Config(root, settings, secrets)

    checks = []
    overridden = sorted(n for n in settings.flat() if env_var_name(n) in env)
    detail = f"{SETTINGS_FILE} loaded ({len(settings.flat())} values"
    detail += f"; {len(overridden)} overridden by environment variables)" if overridden else ")"
    typos = unknown_env_vars(config, env)
    if typos:
        checks.append(Check(
            "Settings", WARN, detail + f"; {', '.join(typos)} matches no setting",
            "Check the spelling: PS5_ plus the section and key in capitals, like PS5_MONEY_MIN_EDGE.",
        ))
    else:
        checks.append(Check("Settings", OK, detail))

    statuses = secrets.status()
    missing = [s for s in statuses if not s.present]
    if missing:
        names = ", ".join(s.name for s in missing)
        if (root / SECRETS_FILE).exists():
            fix = secrets.missing_message(missing[0].name)
        else:
            fix = (
                r"Make your secrets file: Copy-Item config\secrets.example.toml config\secrets.toml, "
                r"then open it with: code config\secrets.toml, and replace each PASTE-... value. "
                "Never paste the values into Claude."
            )
        checks.append(Check(
            "Secrets", FAIL, f"{len(statuses) - len(missing)} of {len(statuses)} present; missing: {names}", fix
        ))
    else:
        where = sorted({s.source or "" for s in statuses})
        checks.append(Check("Secrets", OK, f"all {len(statuses)} present (from {' and '.join(where)}); values hidden"))
    return checks, config


def check_databases(config: Config) -> list[Check]:
    """Both SQLite files open, with the tables they should have. Creates them if needed."""
    from sqlalchemy import inspect

    from src.db import open_databases, size_mb

    try:
        dbs = open_databases(config)
    except Exception as err:  # a locked or unreadable file, a full disk...
        return [Check("Databases", FAIL, f"couldn't open them: {err}", "Close any program using data/, then retry.")]
    try:
        history = config.settings.paths.history_db
        live = config.settings.paths.live_db
        limit = config.settings.paths.live_db_max_mb
        checks = [Check("History DB", OK, f"{history} ready ({size_mb(dbs.history_path):.1f} MB)")]
        columns = {c["name"] for c in inspect(dbs.live).get_columns("job_runs")}
        needed = {"job", "for_date", "started_at", "ended_at", "status", "message", "host"}
        live_mb = size_mb(dbs.live_path)
        if not needed <= columns:
            checks.append(Check(
                "Live DB", FAIL, f"{live} has an old job_runs table, missing {sorted(needed - columns)}",
                "Ask Claude to add the missing columns; don't delete the file.",
            ))
        elif live_mb > limit:
            checks.append(Check("Live DB", WARN, f"{live} is {live_mb:.1f} MB, over the {limit} MB target",
                                "Ask Claude to move older rows into data/mlb.db."))
        else:
            checks.append(Check("Live DB", OK, f"{live} ready, job_runs table OK ({live_mb:.1f} of {limit} MB)"))
        if "onedrive" in str(config.root).lower():
            checks.append(Check(
                "Folder", WARN, "the project is inside OneDrive, which can damage database files",
                r"Move the mlb-picks folder outside OneDrive, for example to C:\Users\<you>\mlb-picks.",
            ))
        return checks
    finally:
        dbs.dispose()


def check_telegram(config: Config, transport: Any = None) -> Check:
    """The bot token works and the bot can see my chat. Sends nothing."""
    from src.bot.send import Telegram, TelegramError

    secrets = config.secrets
    if not (secrets.has("telegram.bot_token") and secrets.has("telegram.chat_id")):
        return Check("Telegram", FAIL, "skipped: the bot token or chat ID is missing (see Secrets)")
    bot = Telegram.from_config(config, transport)
    try:
        me = bot.get_me()
        bot.get_chat()
    except TelegramError as err:
        return Check("Telegram", FAIL, str(err))
    except Exception as err:  # anything unexpected still gets a line, never a crash
        return Check("Telegram", FAIL, config.secrets.redact(f"couldn't check Telegram: {type(err).__name__}: {err}"))
    username = me.get("username") or (me.get("user") or {}).get("username") or "your bot"
    return Check("Telegram", OK, f"bot @{username} answers and can reach your chat (nothing sent)")


def run_checks(
    root: Path, environ: Mapping[str, str] | None = None, transport: Any = None, prefix: str | None = None
) -> list[Check]:
    """Every check, in the order a beginner should fix them."""
    root = Path(root).resolve()
    checks = [check_python(root, prefix=prefix, environ=environ), check_packages(root)]
    if checks[-1].status == FAIL and "not installed" in checks[-1].detail:
        skipped = "skipped until the packages are installed (see Packages)"
        return checks + [Check(name, FAIL, skipped) for name in ("Settings", "Secrets", "Databases", "Telegram")]
    config_checks, config = check_config(root, environ)
    checks += config_checks
    if config is None:
        return checks + [Check(n, FAIL, "skipped until the settings load") for n in ("Databases", "Telegram")]
    checks += check_databases(config)
    checks.append(check_telegram(config, transport))
    return checks


COLORS = {OK: "\033[32m", WARN: "\033[33m", FAIL: "\033[31m"}
LABELS = {OK: "OK", WARN: "WARN", FAIL: "FAIL"}


def render(checks: list[Check], color: bool = False, now_text: str = "", command: str = "doctor",
           ready: str = "Project PS5 is ready.") -> str:
    """The report as text: one line per check, with the fix under any line that isn't green."""
    lines = [f"Project PS5 {command.replace('-', ' ')}{' · ' + now_text if now_text else ''}", ""]
    width = max(len(c.name) for c in checks)
    indent = " " * (2 + 4 + 2 + width + 2)
    for check in checks:
        label = LABELS[check.status].ljust(4)
        if color:
            label = f"{COLORS[check.status]}{label}\033[0m"
        lines.append(f"  {label}  {check.name.ljust(width)}  {check.detail}")
        if check.fix and check.status != OK:
            lines += textwrap.wrap(check.fix, 100, initial_indent=indent + "-> ", subsequent_indent=indent + "   ",
                                   break_on_hyphens=False, break_long_words=False)
    fails = sum(c.status == FAIL for c in checks)
    warns = sum(c.status == WARN for c in checks)
    lines.append("")
    if fails:
        if fails == 1:
            lines.append(f"1 red line. Fix it, then run: python manage.py {command}")
        else:
            lines.append(f"{fails} red lines. Fix them from the top, then run: python manage.py {command}")
    elif warns:
        lines.append(f"No red lines, {warns} warning{'s' if warns > 1 else ''} to look at.")
    else:
        lines.append(f"All green. {ready}")
    return "\n".join(lines)


def use_color(stream: TextIO, environ: Mapping[str, str] | None = None) -> bool:
    """Colors only on a real screen, and never when NO_COLOR is set."""
    env = os.environ if environ is None else environ
    if env.get("NO_COLOR") or not hasattr(stream, "isatty") or not stream.isatty():
        return False
    if os.name == "nt":
        try:
            from colorama import just_fix_windows_console

            just_fix_windows_console()  # lets older Windows consoles show colors
        except ImportError:
            return False
    return True


def main(
    root: Path, stream: TextIO | None = None, environ: Mapping[str, str] | None = None, transport: Any = None
) -> int:
    """Print the report. Returns 0 when nothing is red, 1 otherwise."""
    stream = stream or sys.stdout
    checks = run_checks(root, environ, transport)
    try:
        from src.timeutil import format_manila, now_utc

        now_text = f"{format_manila(now_utc())}, Manila"
    except Exception:  # time zones need the tzdata package on Windows; the report still runs
        now_text = ""
    print(render(checks, use_color(stream, environ), now_text), file=stream)
    return 1 if any(c.status == FAIL for c in checks) else 0
