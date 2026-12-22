"""python manage.py launch-check: is everything set for the paper test? (Phase 7, step 6)

One line each, like the doctor: paper mode, the paper test's dates and the gate's date, MLB's own
first day of the season (a lockout or a new schedule can move it), the live model, the blend and
the Task Scheduler files. It changes nothing. The doctor checks the rest: Python, the packages,
the secrets, the databases and Telegram (python manage.py doctor).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from src.betting.behaviour import day_label
from src.doctor import FAIL, OK, WARN, Check
from src.model.dataset import MONEYLINE
from src.model.registry import Registry

# (the first day MLB lists for the season, how many games it lists on our start date)
Opening = Callable[[date], tuple[date, int]]


def _long(day: date) -> str:
    return f"{day_label(day)} {day.year}"


def check_mode(settings: Any) -> Check:
    if settings.project.mode == "paper":
        return Check("Paper mode", OK, "on: picks go to Telegram, and no real money is involved")
    return Check("Paper mode", WARN, "off: project.mode is live, so the paper test is behind you",
                 "Live mode is only for after the go-live gate passes and you agree.")


def check_dates(settings: Any, today: date) -> Check:
    start = settings.paper_test.start_date
    if not start:
        return Check("Paper test", FAIL, "no start date",
                     'Set paper_test.start_date to Opening Day, like "2027-03-24".')
    first, weeks = date.fromisoformat(start), int(settings.paper_test.weeks)
    last = first + timedelta(days=7 * weeks - 1)
    detail = (f"{_long(first)} to {_long(last)} (US dates, {weeks} weeks); the gate's verdict comes with the results "
              f"at 2 PM {day_label(last + timedelta(days=1))}, Manila")
    if today > last:
        return Check("Paper test", WARN, detail + ": it's over",
                     "Run python manage.py gate. A changed model starts a fresh paper test with a new start date.")
    return Check("Paper test", OK, detail + (" (running now)" if today >= first else ""))


def check_opening_day(settings: Any, opening: Opening) -> Check:
    start = settings.paper_test.start_date
    if not start:
        return Check("Opening Day", WARN, "skipped until the start date is set")
    first = date.fromisoformat(start)
    try:
        season_first, games = opening(first)
    except Exception as err:  # no internet, or MLB changed something: worth a look, not a stop
        return Check("Opening Day", WARN, f"couldn't ask MLB ({type(err).__name__}: {err})",
                     "Check the internet connection and run python manage.py launch-check again.")
    if season_first != first:
        return Check("Opening Day", WARN, f"MLB now lists the season's first day as {_long(season_first)}, not "
                     f"{_long(first)}", f'If that stands, set paper_test.start_date = "{season_first}" before then. '
                     "A lockout or a new schedule moves the season; the paper test should start with it.")
    if games == 0:
        return Check("Opening Day", WARN, f"MLB lists no games to play on {_long(first)}",
                     "The season may be delayed (a lockout?). Move paper_test.start_date to the new Opening Day.")
    return Check("Opening Day", OK, f"MLB's first day of the season too, with {games} game{'s' if games != 1 else ''}")


def check_models(registry: Registry) -> list[Check]:
    checks = []
    live = registry.live(MONEYLINE)
    if live is not None:
        checks.append(Check("Moneyline model", OK, f"{live.version} is live, frozen for the whole paper test"))
    else:
        newest = registry.latest(MONEYLINE)
        fix = (f"Before the start: python manage.py promote {newest.version} (the newest candidate), or train "
               "another first. Once the paper test starts, the model can't change." if newest else
               "Train one first: python manage.py train.")
        checks.append(Check("Moneyline model", FAIL, "none is live yet", fix))
    total = registry.live("total")
    if total is not None:
        checks.append(Check("Totals model", OK, f"{total.version} is live"))
    else:
        checks.append(Check("Totals model", WARN, "none is live yet: picks will be moneyline only",
                            "Totals come with Phase 4, step 7 (planned after Phase 7)."))
    return checks


def check_blend(settings: Any) -> Check:
    blend = settings.blend
    bonus = "with a home bonus" if blend.home_bonus else "no home bonus"
    return Check("Blend", OK, f"market weight {float(blend.market_weight):.3f}, model weight "
                 f"{float(blend.model_weight):+.3f}, {bonus}; frozen during the paper test")


def check_tasks(root: Path) -> Check:
    folder = root / "data" / "tasks"
    found = sorted(p.name for p in folder.glob("ps5-*.xml")) if folder.exists() else []
    if "ps5-bot.xml" in found and len(found) >= 5:
        return Check("Task Scheduler", OK, f"{len(found)} entries written in data/tasks; add them with the schtasks "
                     "lines from python manage.py tasks, if you haven't")
    return Check("Task Scheduler", WARN, "the entries for the jobs and the bot aren't written yet",
                 "Run python manage.py tasks and paste its schtasks lines into PowerShell.")


def launch_checks(settings: Any, root: Path, registry: Registry, today: date, opening: Opening) -> list[Check]:
    return [check_mode(settings), check_dates(settings, today), check_opening_day(settings, opening),
            *check_models(registry), check_blend(settings), check_tasks(root)]
