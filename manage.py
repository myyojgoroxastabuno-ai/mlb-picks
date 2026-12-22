"""Project PS5's one command file: every job runs through it.

    python manage.py doctor     check the setup: one green or red line per part
    python manage.py hello      send "Hello from Project PS5" to my Telegram
    python manage.py test       run all the tests (extra words go to pytest, like -k config)
    python manage.py chat-id    list the chats that messaged the bot, to find my chat ID
    python manage.py backfill   fill data/mlb.db with every game from 2015 on (--from, --to, --redo)
    python manage.py game ID    show one stored game, like NYA202404010, to compare with mlb.com
    python manage.py backfill-extra   add day-ahead weather and past odds (--redo, --paid-odds)
    python manage.py odds-check       ask The Odds API which past games it lists (about 5 credits)
    python manage.py health           check every data source; alerts on Telegram (--test-alert)
    python manage.py build-features   build the model's inputs for every game (--from, --to, --date, --game)
    python manage.py train            walk-forward test the models, save the better one, write its report
    python manage.py models           list the saved models; promote <version> and rollback change the live one
    python manage.py predict --date D show one day's chances and reasons from the live model
    python manage.py blend            fit the blend of market and model, write its report (--save)
    python manage.py backtest         replay the seasons with odds day by day (--from, --to)
    python manage.py gate             the go-live gate: PASS or NOT YET, bar by bar
    python manage.py daily            the 3 PM job: picks, price checks and leans, sent to Telegram (--date replays)
    python manage.py closing          the closing odds, in up to 4 waves before first pitch (--date replays)
    python manage.py results          grade finished picks, add CLV and the day's box scores (--date replays)
    python manage.py update           check the day's picks again: new starters, postponements (--date replays)
    python manage.py weekly           the week's summary, Monday to Sunday (the results job sends it on Mondays)
    python manage.py odds N PRICE     log my book's price for pick or price check N, like: odds 3 1.95
    python manage.py placed N PRICE STAKE   log my bet on pick N, with any overbetting warnings
    python manage.py skip N REASON    log that I didn't bet pick N, and why; note N TEXT saves a note
    python manage.py bot              listen for my Telegram commands while the laptop is on
    python manage.py launch-check     is everything set for the paper test?
    python manage.py menu             a numbered menu for all of this (or double-click PS5.bat)
    python manage.py ask /today       answer a Telegram command here, without Telegram (--date rehearses)
    python manage.py tasks            write the Windows Task Scheduler entries for the jobs and the bot

You don't need to activate the virtual environment first: if a .venv folder exists,
this file re-runs itself with the Python inside it.
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import time
import traceback
from contextlib import AbstractContextManager, contextmanager, nullcontext
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from src.config import Config
    from src.pipeline.sources import Job

ROOT = Path(__file__).resolve().parent
NO_SWITCH = "PS5_NO_VENV_SWITCH"  # set to 1 to stop the automatic switch to .venv
PIP_FIX = r".venv\Scripts\python -m pip install -r requirements.txt"


def venv_python(root: Path = ROOT, windows: bool = os.name == "nt") -> Path:
    r"""The project's own Python: .venv\Scripts\python.exe on Windows, .venv/bin/python elsewhere."""
    return root / ".venv" / ("Scripts/python.exe" if windows else "bin/python")


def venv_switch(argv: list[str], root: Path, prefix: str, environ: dict[str, str]) -> list[str] | None:
    """The command that re-runs manage.py with the .venv Python, or None if no switch is needed."""
    python = venv_python(root)
    if environ.get(NO_SWITCH) or not python.exists():
        return None  # switched off, or no .venv yet (the doctor explains how to make one)
    if Path(prefix).resolve() == (root / ".venv").resolve():
        return None  # already inside .venv
    return [str(python), str(root / "manage.py"), *argv]


def use_project_venv() -> None:
    """Re-run this command with the .venv Python if another Python started it."""
    command = venv_switch(sys.argv[1:], ROOT, sys.prefix, dict(os.environ))
    if command is None:
        return
    try:
        code = subprocess.call(command, env={**os.environ, NO_SWITCH: "1"})
    except OSError:
        print(
            "The .venv folder seems broken. Delete it and make it again:\n"
            "  Remove-Item -Recurse -Force .venv\n  py -V:3.12 -m venv .venv\n  " + PIP_FIX,
            file=sys.stderr,
        )
        code = 1
    raise SystemExit(code)


def load() -> Config:
    """Settings and secrets, plus today's log file."""
    from src.config import load_config
    from src.logs import setup_logging

    config = load_config(ROOT)
    setup_logging(config.path(config.settings.paths.logs_dir), redact=config.secrets.redact)
    return config


def cmd_doctor(args: argparse.Namespace) -> int:
    from src.doctor import main as doctor

    return doctor(ROOT)


def cmd_hello(args: argparse.Namespace) -> int:
    from src.bot.send import send_message
    from src.db import job_run, open_databases
    from src.logs import get_logger
    from src.timeutil import format_manila, now_utc

    config = load()
    dbs = open_databases(config)
    try:
        with job_run(dbs.live, "hello", redact=config.secrets.redact) as run:
            send_message(config, f"Hello from Project PS5\nSent {format_manila(now_utc())}, Manila time.")
            run.message = "Sent the hello message"
    finally:
        dbs.dispose()
    get_logger("hello").info("Sent \"Hello from Project PS5\". Check Telegram on your phone.")
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    return subprocess.call([sys.executable, "-m", "pytest", *args.pytest_args], cwd=ROOT)


def cmd_chat_id(args: argparse.Namespace) -> int:
    from src.bot.send import recent_chats

    config = load()
    chats = recent_chats(config.secrets.require("telegram.bot_token"))
    if not chats:
        print(
            "No messages yet. In Telegram, open your bot and press Start (or send it 'hi'),\n"
            "then run this again within 24 hours."
        )
        return 1
    print("Chats that messaged your bot recently, newest first:\n")
    for chat in chats:
        print(f"  {chat.chat_id:>14}  {chat.kind:<10}  {chat.name}   last message: {chat.last_text!r}")
    print(
        "\nYour own chat is the 'private' one with your name. Put its number in config/secrets.toml:\n"
        '  [telegram]\n  chat_id = "123456789"\n'
        "Type it there yourself; never paste it, or the bot token, into Claude."
    )
    return 0


def season_arg(text: str) -> int:
    if not text.isdigit() or len(text) != 4:
        raise argparse.ArgumentTypeError(f"'{text}' isn't a season; use a year like 2015")
    return int(text)


def date_arg(text: str) -> date:
    from src.timeutil import parse_date

    try:
        return parse_date(text)
    except ValueError as err:
        raise argparse.ArgumentTypeError(str(err)) from None


def cmd_backfill(args: argparse.Namespace) -> int:
    from src.data.backfill import run_backfill
    from src.db import job_run, open_databases
    from src.logs import get_logger
    from src.timeutil import manila_today

    config = load()
    history = config.settings.history
    first = args.first if args.first is not None else history.first_season
    last = args.last if args.last is not None else history.last_season
    today = args.date or manila_today()
    log = get_logger("backfill")
    log.info("Backfill of %s to %s%s. A stopped backfill carries on where it left off.",
             first, last, " (again, with fresh downloads)" if args.redo else "")
    dbs = open_databases(config)
    try:
        with job_run(dbs.live, "backfill", for_date=args.date, redact=config.secrets.redact) as run:
            result = run_backfill(config, dbs, first, last, today, redo=args.redo)
            run.message = result.summary()
    finally:
        dbs.dispose()
    log.info("Backfill finished: %s.", result.summary())
    if result.problem_seasons:
        log.warning("The checks found problems in %s. Open %s and fix or explain each one.",
                    ", ".join(map(str, result.problem_seasons)), result.report_path)
    return 0


def cmd_game(args: argparse.Namespace) -> int:
    from sqlalchemy.orm import Session

    from src.data.show import describe_game
    from src.db import open_databases

    config = load()
    dbs = open_databases(config)
    try:
        with Session(dbs.history) as session:
            print(describe_game(session, args.game))
    finally:
        dbs.dispose()
    return 0


def cmd_backfill_extra(args: argparse.Namespace) -> int:
    from src.data.backfill_extra import run_extra
    from src.db import job_run, open_databases
    from src.logs import get_logger
    from src.timeutil import manila_today

    config = load()
    log = get_logger("backfill-extra")
    if args.paid_odds:
        log.info("With --paid-odds: The Odds API's past snapshots use the paid plan's credits "
                 "(about 20 a day; the counter stops before odds_api.history_credit_limit).")
    dbs = open_databases(config)
    try:
        with job_run(dbs.live, "backfill-extra", for_date=args.date, redact=config.secrets.redact) as run:
            result = run_extra(config, dbs, args.date or manila_today(), redo=args.redo, paid_odds=args.paid_odds)
            run.message = result.summary()
    finally:
        dbs.dispose()
    log.info("backfill-extra finished: %s. Report: %s", result.summary(), result.report_path)
    return 0


def cmd_odds_check(args: argparse.Namespace) -> int:
    from sqlalchemy.orm import Session

    from src.data.fetch import Fetcher
    from src.data.odds_api import OddsApi, check_dates, coverage_check, render_check
    from src.data.teams import TeamNames
    from src.db import job_run, open_databases
    from src.logs import get_logger
    from src.timeutil import manila_today

    config = load()
    settings = config.settings.odds_api
    dbs = open_databases(config)
    try:
        with job_run(dbs.live, "odds-check", redact=config.secrets.redact) as run, Session(dbs.history) as session:
            api = OddsApi.from_config(config, Fetcher.from_config(config))
            dates = check_dates(session, settings.history_seasons, settings.coverage_check_dates)
            lines = coverage_check(api, session, TeamNames.load(config.root), dates)
            text = render_check(lines, api.counter.describe())
            run.message = f"{sum(x.matched for x in lines)} of {sum(x.ours for x in lines)} games listed"
    finally:
        dbs.dispose()
    reports = config.path("reports")
    reports.mkdir(parents=True, exist_ok=True)
    path = reports / f"odds_check_{manila_today():%Y-%m-%d}.md"
    path.write_text(text, encoding="utf-8")
    print(text)
    get_logger("odds-check").info("Saved in %s. Show it to Claude before buying the paid month.", path)
    return 0


def cmd_health(args: argparse.Namespace) -> int:
    from src.bot.outbox import outbox_sender
    from src.bot.send import send_message
    from src.data.health import default_checks, practice_alert, render, run_health
    from src.db import job_run, open_databases
    from src.timeutil import format_manila, now_utc, slate_date

    config = load()
    if args.test_alert:
        send_message(config, practice_alert())
        print("Sent a practice alert to your Telegram. Nothing is broken, and picks are unaffected.")
        return 0
    dbs = open_databases(config)
    try:
        with job_run(dbs.live, "health", redact=config.secrets.redact) as run:
            checks = default_checks(config, dbs.history, dbs.live_path, slate_date(), live=dbs.live)
            result = run_health(dbs.live, checks, send=outbox_sender(dbs.live, telegram(config), now_utc()))
            run.message = result.summary()
    finally:
        dbs.dispose()
    print(render(result, f"{format_manila(now_utc())}, Manila"))
    return 1 if result.failed else 0


def cmd_build_features(args: argparse.Namespace) -> int:
    from sqlalchemy.orm import Session

    from src.data.show import find_game
    from src.db import job_run, open_databases
    from src.features.build import Names, build, build_day, day_table, game_detail, leakage_check
    from src.features.timeline import load_history
    from src.logs import get_logger

    config = load()
    log = get_logger("build-features")
    dbs = open_databases(config)
    try:
        if args.game or args.date:
            if args.game:
                with Session(dbs.history) as session:
                    found = find_game(session, args.game)
                    day, game_id = found.us_date, found.game_id
            else:
                day, game_id = args.date, None
            results, lookups = load_history(dbs.history)
            rows = build_day(config, results, lookups, day)
            names = Names.load(dbs.history)
            if game_id is None:
                print(day_table(day, rows, names))
            else:
                game, values = next((g, v) for g, v in rows if g.game_id == game_id)
                print(game_detail(game, values, names, results, config.settings.features.recent_starts))
            return 0
        if args.check_leakage:
            with job_run(dbs.live, "leakage-check", redact=config.secrets.redact) as run:
                check = leakage_check(config, dbs.history, args.check_leakage)
                run.message = check.summary()
            print(f"Leakage check: {check.summary()}.")
            for problem in check.problems:
                print(f"  {problem}")
            return 1 if check.problems else 0
        history = config.settings.history
        first = args.first if args.first is not None else history.first_season
        last = args.last if args.last is not None else history.last_season
        log.info("Building features for %s to %s: each game only sees games finished on earlier US dates.",
                 first, last)
        with job_run(dbs.live, "build-features", redact=config.secrets.redact) as run:
            result = build(config, dbs.history, first, last)
            run.message = result.summary()
    finally:
        dbs.dispose()
    log.info("Features built: %s.", result.summary())
    return 0


def cmd_train(args: argparse.Namespace) -> int:
    from src.db import job_run, open_databases
    from src.logs import get_logger
    from src.model.jobs import train_job
    from src.model.registry import Registry
    from src.timeutil import now_utc

    if args.final:
        return final_exam()
    config = load()
    log = get_logger("train")
    dbs = open_databases(config)
    try:
        registry = Registry.load(ROOT)
        log.info("Training: walk-forward over the development seasons; 2026 stays locked until --final.")
        with job_run(dbs.live, "train", redact=config.secrets.redact) as run:
            result = train_job(config, dbs.history, registry, now_utc(), progress=log.info)
            run.message = result.summary()
    finally:
        dbs.dispose()
    log.info("%s.", result.summary())
    print(f"\nReport: {result.report.relative_to(ROOT) if result.report.is_relative_to(ROOT) else result.report}")
    print(f"Make it the live model before the paper test with: python manage.py promote {result.entry.version}")
    return 0


def final_exam() -> int:
    """The one-time 2026 exam: the model part, then the market part once 2026's odds exist."""
    from src.db import job_run, open_databases
    from src.logs import get_logger
    from src.model.exam import exam_entry, market_part, model_part
    from src.model.registry import Registry
    from src.timeutil import now_utc

    config = load()
    log = get_logger("final-exam")
    dbs = open_databases(config)
    registry = Registry.load(ROOT)
    done = []
    try:
        with job_run(dbs.live, "final-exam", redact=config.secrets.redact) as run:
            entry = exam_entry(registry, None)
            record = entry.final_exam or {}
            if not record.get("model"):
                log.info("The final exam: %s predicts every %s game once.", entry.version,
                         config.settings.success.final_exam_season)
                result = model_part(config, dbs.history, registry, entry, now_utc())
                report = result.report.relative_to(ROOT) if result.report.is_relative_to(ROOT) else result.report
                done += [result.summary(), f"Report: {report}"]
            else:
                done.append(f"The model part already ran for {entry.version} on {record['model']['ran_utc'][:10]}; "
                            f"its report is {record['model']['report']}.")
            market = market_part(config, dbs.history, registry, entry, now_utc())
            done.append("The market part (the blend and the backtest on the final exam's season) waits for that "
                        "season's odds from the paid month; run python manage.py train --final again once they're in."
                        if market is None else market.summary())
            run.message = " ".join(done)[:500]
    finally:
        dbs.dispose()
    print("\n".join(done))
    return 0


def cmd_models(args: argparse.Namespace) -> int:
    from src.model.jobs import models_table
    from src.model.registry import Registry

    print(models_table(Registry.load(ROOT)))
    return 0


def _challenger_check(config: Config, registry: object, version: str) -> object:
    """In live mode: the challenger against the live model's logged 3 PM chances on the latest finished games."""
    from datetime import date as date_type

    import numpy as np

    from src.db import open_databases
    from src.model.dataset import load_dataset
    from src.model.predict import logged_chances
    from src.model.registry import Registry, challenger_check, load_model

    assert isinstance(registry, Registry)
    entry = registry.get(version)
    live = registry.live(entry.market)
    if live is None or config.settings.project.mode != "live":
        return None
    dbs = open_databases(config)
    try:
        logged = logged_chances(dbs.live, live.version, entry.market)
        seasons = sorted({int(g[3:7]) for g in logged})
        if not seasons:
            return challenger_check({}, {}, {}, {}, date_type.fromisoformat(entry.trained_through),
                                    config.settings.model.challenger_window_games)
        data = load_dataset(dbs.history, config.settings, seasons, entry.market,
                            final=registry.final_exam_done(entry.market))
        chances = load_model(registry, entry).chances(data)
    finally:
        dbs.dispose()
    outcomes = {g: float(y) for g, y in zip(data.game_ids, data.home_win, strict=True) if not np.isnan(y)}
    dates = {g: d.astype(object) for g, d in zip(data.game_ids, data.dates, strict=True)}
    mine = {g: float(c) for g, c in zip(data.game_ids, chances, strict=True)}
    return challenger_check(outcomes, logged, mine, dates, date_type.fromisoformat(entry.trained_through),
                            config.settings.model.challenger_window_games)


def cmd_promote(args: argparse.Namespace) -> int:
    from src.model.registry import Registry, promote
    from src.timeutil import now_utc, to_manila

    config = load()
    registry = Registry.load(ROOT)
    now = now_utc()
    check = _challenger_check(config, registry, args.version)
    print(promote(registry, args.version, config.settings, to_manila(now).date(), now, check))
    return 0


def cmd_rollback(args: argparse.Namespace) -> int:
    from src.model.registry import Registry, rollback
    from src.timeutil import now_utc, to_manila

    config = load()
    now = now_utc()
    print(rollback(Registry.load(ROOT), args.market, config.settings, to_manila(now).date(), now))
    return 0


def cmd_predict(args: argparse.Namespace) -> int:
    from src.db import open_databases
    from src.model.predict import predict_day, render
    from src.model.registry import Registry

    config = load()
    dbs = open_databases(config)
    try:
        entry, predictions = predict_day(dbs.history, config.settings, Registry.load(ROOT), args.date, args.version)
    finally:
        dbs.dispose()
    print(render(args.date, entry, predictions))
    return 0


def cmd_blend(args: argparse.Namespace) -> int:
    from src.betting.jobs import blend_job
    from src.db import job_run, open_databases
    from src.logs import get_logger
    from src.model.registry import Registry
    from src.timeutil import now_utc

    config = load()
    log = get_logger("blend")
    dbs = open_databases(config)
    try:
        with job_run(dbs.live, "blend", redact=config.secrets.redact) as run:
            job = blend_job(config, dbs.history, Registry.load(ROOT), now_utc(), save=args.save,
                            version=args.version)
            run.message = job.summary()
    finally:
        dbs.dispose()
    log.info("%s.", job.summary())
    print(f"\nReport: {job.report.relative_to(ROOT) if job.report.is_relative_to(ROOT) else job.report}")
    if not args.save:
        print("Write these weights into config/settings.toml with: python manage.py blend --save")
    return 0


def cmd_backtest(args: argparse.Namespace) -> int:
    from src.betting.jobs import backtest_job
    from src.db import job_run, open_databases
    from src.logs import get_logger
    from src.model.registry import Registry
    from src.timeutil import now_utc

    config = load()
    log = get_logger("backtest")
    dbs = open_databases(config)
    try:
        with job_run(dbs.live, "backtest", redact=config.secrets.redact) as run:
            job = backtest_job(config, dbs.history, Registry.load(ROOT), now_utc(), args.first, args.last,
                               args.version)
            run.message = job.summary()
    finally:
        dbs.dispose()
    log.info("%s.", job.summary())
    print(f"\nReport: {job.report.relative_to(ROOT) if job.report.is_relative_to(ROOT) else job.report}")
    return 0


def cmd_gate(args: argparse.Namespace) -> int:
    from src.betting.jobs import gate_job
    from src.db import job_run, open_databases
    from src.model.registry import Registry
    from src.timeutil import now_utc

    config = load()
    dbs = open_databases(config)
    try:
        with job_run(dbs.live, "gate", redact=config.secrets.redact) as run:
            job = gate_job(config, dbs.history, Registry.load(ROOT), now_utc(), args.version, live=dbs.live)
            run.message = f"{job.result.verdict} on {job.result.data.source}"
    finally:
        dbs.dispose()
    print(job.note + "\n")
    print(job.result.render())
    print(f"Saved: {job.report.relative_to(ROOT) if job.report.is_relative_to(ROOT) else job.report}")
    return 0


def report(job: str, text: str) -> None:
    """Print a job's report, and keep a copy in today's log file: a scheduled run has no screen."""
    from src.logs import FILE_ONLY, get_logger

    print(text)
    get_logger(job).info("Report:\n%s", text, extra=FILE_ONLY)


def pipeline_lock(config: Config, job: str, replay: bool) -> AbstractContextManager[object]:
    """data/job.lock for a live run, so two jobs never run at once. A replay writes replay.db: no lock needed."""
    from src.logs import get_logger
    from src.pipeline.lock import job_lock

    return nullcontext() if replay else job_lock(config, job, on_wait=get_logger(job).info)


def missed_daily_alert(config: Config, job: Job, now: datetime) -> None:
    """The missed-run alert: sent by the first job after 3:30 PM if the day's picks weren't made."""
    from src.logs import get_logger
    from src.pipeline.alerts import check_missed_daily

    delivery = check_missed_daily(job, now, send=telegram(config))
    if delivery is not None:
        log = get_logger("alerts")
        log.warning(delivery.text.replace("\n", " | "))
        if not delivery.sent:
            log.warning("The alert wasn't sent: %s. The next job tries again.", delivery.error)


@contextmanager
def alert_on_failure(config: Config, job: Job, name: str, day: date, now: datetime) -> Iterator[None]:
    """If a live job stops with an error, send an alert at once (once a job and US date), then let it stop."""
    try:
        yield
    except Exception as err:
        if not job.replay:
            failure_alert(config, job, name, day, now, err)
        raise


def failure_alert(config: Config, job: Job, name: str, day: date, now: datetime, err: Exception) -> None:
    from src.bot.notify import send_failure_alert
    from src.logs import get_logger

    log = get_logger("alerts")
    error = config.secrets.redact(f"{type(err).__name__}: {err}")
    try:
        delivery = send_failure_alert(job.dbs.live, name, day, error, now, telegram(config))
        if not delivery.sent:
            log.warning("The failure alert wasn't sent: %s. The next job tries again.", delivery.error)
    except Exception:  # the alert must never hide the job's own error
        log.exception("Couldn't save or send the failure alert")


REPLAY_NOTE = "\n(A replay: saved in {db}, never in the paper test's live.db.)"


def telegram(config: Config) -> Callable[[str], Any]:
    """Send a message to my chat (src/bot/send.py)."""
    from src.bot.send import send_message

    return lambda text: send_message(config, text)


def send_waiting(config: Config, job: Job, now: datetime) -> str:
    """Try again the messages Telegram didn't take in the last few hours (live runs only). Returns a report line."""
    from src.bot.notify import send_waiting as retry
    from src.logs import get_logger

    tried = retry(job, now, telegram(config))
    if not tried:
        return ""
    sent = sum(d.sent for d in tried)
    line = f"Telegram: sent {sent} earlier message{'s' if sent != 1 else ''} that had failed."
    if sent < len(tried):
        line += f" Still failing: {tried[-1].error}"
        get_logger("telegram").warning(line)
    return line


def message_report(text: str | None, describe: str) -> str:
    """The message part of a job's report: the text as Telegram shows it, then whether it went out."""
    if text is None:
        return f"\n\n{describe}"
    return f"\n\nThe Telegram message:\n{'-' * 40}\n{text}\n{'-' * 40}\n{describe}"


def cmd_daily(args: argparse.Namespace) -> int:
    from src.bot.notify import send_daily
    from src.db import job_run
    from src.pipeline.daily import run_daily
    from src.pipeline.sources import open_job, resolve_day
    from src.timeutil import now_utc, prediction_moment

    config = load()
    _, replay = resolve_day(args.date, now_utc(), config.settings)
    if args.send and not replay:
        print("(--send is only for replays: a live run always sends its message.)")
    with pipeline_lock(config, "daily", replay):
        now = now_utc()  # after any wait for the lock
        day, replay = resolve_day(args.date, now, config.settings)
        send = telegram(config) if args.send or not replay else None
        job = open_job(config, ROOT, replay, send=telegram(config))
        moment = prediction_moment(day) if replay else now
        try:
            with alert_on_failure(config, job, "daily", day, now):
                with job_run(job.dbs.live, "daily", day, redact=config.secrets.redact) as run:
                    result = run_daily(job, day, moment)
                    run.message = result.summary()
                waiting = "" if replay else send_waiting(config, job, now)
                delivery = send_daily(job, day, moment, send)
        finally:
            job.dbs.dispose()
    if delivery is None:
        extra = message_report(None, "No Telegram message: nothing is sent on a day without games.")
    else:
        extra = message_report(delivery.text, delivery.describe())
        if not delivery.sent and send is not None:
            from src.logs import get_logger

            get_logger("telegram").warning("The 3 PM message wasn't sent: %s", delivery.error)
    report("daily", result.text + extra + (f"\n{waiting}" if waiting else ""))
    if replay:
        print(REPLAY_NOTE.format(db=config.settings.paths.replay_db))
    return 0


def cmd_closing(args: argparse.Namespace) -> int:
    from src.db import job_run
    from src.pipeline.closing import render_closing, run_closing
    from src.pipeline.lock import JobLock
    from src.pipeline.sources import open_job, resolve_day
    from src.timeutil import now_utc

    config = load()
    _, replay = resolve_day(args.date, now_utc(), config.settings)
    with pipeline_lock(config, "closing", replay) as lock:
        now = now_utc()
        day, replay = resolve_day(args.date, now, config.settings)
        job = open_job(config, ROOT, replay)
        # while it waits for a wave, the closing job lets go of the lock, so the hourly update can run
        wait = lock.sleep if isinstance(lock, JobLock) else time.sleep
        try:
            with alert_on_failure(config, job, "closing", day, now):
                with job_run(job.dbs.live, "closing", day, redact=config.secrets.redact) as run:
                    missed_daily_alert(config, job, now)
                    waiting = send_waiting(config, job, now)
                    result = run_closing(job, day, now, wait=wait)
                    run.message = result.summary()
                text = render_closing(job, day, result)
        finally:
            job.dbs.dispose()
    report("closing", text + (f"\n{waiting}" if waiting else ""))
    if replay:
        print(REPLAY_NOTE.format(db=config.settings.paths.replay_db))
    return 0


def cmd_results(args: argparse.Namespace) -> int:
    from src.bot.notify import send_gate, send_results, send_stop_alert, send_weekly
    from src.db import job_run
    from src.pipeline.results import results_moment, run_results
    from src.pipeline.sources import open_job, resolve_day
    from src.pipeline.weekly import week_of
    from src.timeutil import now_utc

    config = load()
    _, replay = resolve_day(args.date, now_utc(), config.settings)
    weekly = gate = None
    with pipeline_lock(config, "results", replay):
        now = now_utc()
        day, replay = resolve_day(args.date, now, config.settings)
        at = results_moment(day, config.settings) if replay else now
        send = telegram(config) if args.send or not replay else None
        job = open_job(config, ROOT, replay)
        try:
            with alert_on_failure(config, job, "results", day, now):
                with job_run(job.dbs.live, "results", day, redact=config.secrets.redact) as run:
                    missed_daily_alert(config, job, now)
                    waiting = send_waiting(config, job, now)
                    result = run_results(job, day, at)
                    run.message = result.summary()
                delivery = send_results(job, result, at, send)
                stops = send_stop_alert(job, result.ledger, at, send)
                if day.weekday() == 6:  # Sunday's games end the week: Monday's summary goes out too
                    weekly = send_weekly(job, week_of(day), at, send)
                gate = send_gate(job, day, now, send)  # once the paper test's last day is graded
        finally:
            job.dbs.dispose()
    extra = "" if delivery is None else message_report(delivery.text, delivery.describe())
    for stop in stops:
        if not stop.already:  # a stop rule's alert goes out once; later runs don't repeat it
            extra += message_report(stop.text, stop.describe())
    if weekly is not None:
        extra += message_report(weekly.text, weekly.describe())
    if gate is not None and not gate.already:
        extra += message_report(gate.text, gate.describe())
    report("results", result.text + extra + (f"\n{waiting}" if waiting else ""))
    if replay:
        print(f"\n(A replay: saved in {config.settings.paths.replay_db}; data/mlb.db is never changed by a replay.)")
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    from src.bot.notify import send_update
    from src.db import job_run
    from src.pipeline.sources import open_job, resolve_day
    from src.pipeline.update import render_update, run_update, update_moment
    from src.timeutil import now_utc

    config = load()
    _, replay = resolve_day(args.date, now_utc(), config.settings)
    with pipeline_lock(config, "update", replay):
        now = now_utc()
        day, replay = resolve_day(args.date, now, config.settings)
        at = update_moment(day, config.settings) if replay else now
        send = telegram(config) if args.send or not replay else None
        job = open_job(config, ROOT, replay)
        try:
            with alert_on_failure(config, job, "update", day, now):
                with job_run(job.dbs.live, "update", day, redact=config.secrets.redact) as run:
                    missed_daily_alert(config, job, now)
                    waiting = send_waiting(config, job, now)
                    result = run_update(job, day, at)
                    run.message = result.summary()
                delivery = send_update(job, result, at, send)
        finally:
            job.dbs.dispose()
    extra = "" if delivery is None else message_report(delivery.text, delivery.describe())
    report("update", render_update(result, at, replay) + extra + (f"\n{waiting}" if waiting else ""))
    if replay:
        print(REPLAY_NOTE.format(db=config.settings.paths.replay_db))
    return 0


def cmd_weekly(args: argparse.Namespace) -> int:
    from src.bot.notify import send_weekly, weekly_message
    from src.pipeline.sources import current_slate, open_job
    from src.pipeline.weekly import last_full_week, week_of
    from src.timeutil import now_utc

    config = load()
    now = now_utc()
    first = week_of(args.date) if args.date else last_full_week(current_slate(now, config.settings))
    job = open_job(config, ROOT, args.replay)
    try:
        if args.send:
            delivery = send_weekly(job, first, now, telegram(config))
            text = None if delivery is None else message_report(delivery.text, delivery.describe()).lstrip()
        else:
            text = weekly_message(job, first, now)
    finally:
        job.dbs.dispose()
    db = config.settings.paths.replay_db if args.replay else config.settings.paths.live_db
    report("weekly", text or f"No games in the week from {first:%a %d %b %Y} in {db}: nothing to sum up.")
    return 0


def cmd_odds(args: argparse.Namespace) -> int:
    from datetime import timedelta

    from src.pipeline.book_price import log_book_price
    from src.pipeline.sources import open_job, resolve_day
    from src.timeutil import now_utc, prediction_moment

    config = load()
    _, replay = resolve_day(args.date, now_utc(), config.settings)
    with pipeline_lock(config, "odds", replay):
        now = now_utc()
        day, replay = resolve_day(args.date, now, config.settings)
        at = prediction_moment(day) + timedelta(minutes=30) if replay else now  # a replay: 3:30 PM that day
        job = open_job(config, ROOT, replay)
        try:
            logged = log_book_price(job, day, args.number, args.price, at)
        finally:
            job.dbs.dispose()
    report("odds", logged.text)
    return 0


def log_action(args: argparse.Namespace, job_name: str, action: Callable[[Job, date, datetime], Any]) -> int:
    """Run a bet-log action (placed, skip or note) on today's slate, or a replayed day's, one job at a time."""
    from datetime import timedelta

    from src.pipeline.sources import open_job, resolve_day
    from src.timeutil import now_utc, prediction_moment

    config = load()
    _, replay = resolve_day(args.date, now_utc(), config.settings)
    with pipeline_lock(config, job_name, replay):
        now = now_utc()
        day, replay = resolve_day(args.date, now, config.settings)
        at = prediction_moment(day) + timedelta(minutes=30) if replay else now  # a replay: 3:30 PM that day
        job = open_job(config, ROOT, replay)
        try:
            logged = action(job, day, at)
        finally:
            job.dbs.dispose()
    report(job_name, logged.text)
    return 0


def cmd_placed(args: argparse.Namespace) -> int:
    from src.pipeline.bet_log import log_placed

    return log_action(args, "placed", lambda job, day, at: log_placed(job, day, args.number, args.price,
                                                                       args.stake, at))


def cmd_skip(args: argparse.Namespace) -> int:
    from src.pipeline.bet_log import log_skip

    return log_action(args, "skip", lambda job, day, at: log_skip(job, day, args.number, " ".join(args.reason), at))


def cmd_note(args: argparse.Namespace) -> int:
    from src.pipeline.bet_log import log_note

    return log_action(args, "note", lambda job, day, at: log_note(job, day, args.number, " ".join(args.text), at))


def bot_context(config: Config, job: Job, replay_day: date | None) -> Callable[..., Any]:
    """What each bot command works on: the latest 3 PM message's US date when I sent it (a rehearsal: the
    replayed day, at 3:30 PM)."""
    from datetime import timedelta

    from sqlalchemy.orm import Session

    from src.bot.commands import Context, latest_day
    from src.timeutil import now_utc, prediction_moment

    def lock(name: str) -> AbstractContextManager[object]:
        from src.pipeline.lock import command_lock

        return nullcontext() if job.replay else command_lock(config, name)  # a rehearsal writes replay.db only

    def make(sent_at: datetime | None = None) -> Context:
        if replay_day is not None:  # a rehearsal: 3:30 PM that day, as the other replayed commands use
            return Context(job, replay_day, prediction_moment(replay_day) + timedelta(minutes=30), lock)
        now = now_utc()
        sent = min(sent_at, now) if sent_at is not None else now
        with Session(job.dbs.live) as session:
            return Context(job, latest_day(session, sent, config.settings), sent, lock, read_at=now)

    return make


def cmd_ask(args: argparse.Namespace) -> int:
    from src.bot.commands import answer
    from src.pipeline.sources import open_job, resolve_day
    from src.timeutil import now_utc

    config = load()
    day, replay = resolve_day(args.date, now_utc(), config.settings) if args.date else (None, False)
    job = open_job(config, ROOT, replay)
    try:
        reply = answer(" ".join(args.words), "here", "here", bot_context(config, job, day if replay else None))
    finally:
        job.dbs.dispose()
    report("ask", reply or "")
    return 0


def cmd_bot(args: argparse.Namespace) -> int:
    from src.data.errors import DataError
    from src.pipeline.lock import JobBusyError, JobLock
    from src.pipeline.sources import resolve_day
    from src.timeutil import now_utc

    config = load()
    replay_day = None
    if args.replay:
        replay_day, replay = resolve_day(args.replay, now_utc(), config.settings)
        if not replay:
            raise DataError("--replay rehearses on a past US date; leave it out to listen for today's commands.")
    folder = config.path(config.settings.paths.live_db).parent
    single = JobLock(folder / "bot.lock", "bot", 0)  # one listener at a time (Task Scheduler starts it often)
    try:
        single.acquire()
    except JobBusyError:
        print("The bot is already listening on this laptop (data/bot.lock is taken). Nothing to do.")
        return 0
    try:
        return listen(config, args, replay_day, folder)
    finally:
        single.release()


def listen(config: Config, args: argparse.Namespace, replay_day: date | None, folder: Path) -> int:
    """The bot's work, once it holds data/bot.lock."""
    from src.bot.commands import answer
    from src.bot.listener import Listener, OffsetStore
    from src.bot.send import Telegram
    from src.logs import get_logger
    from src.pipeline.lock import JobBusyError, JobLock
    from src.pipeline.sources import open_job

    bot = Telegram.from_config(config)
    job = open_job(config, ROOT, replay_day is not None)
    make = bot_context(config, job, replay_day)

    def respond(text: str, chat: Any, sent: datetime) -> str | None:
        return answer(text, chat, bot.chat_id, lambda: make(sent))

    def flush(now: datetime) -> None:
        try:  # only while no job runs: a job sends the waiting messages itself, and none may go twice
            with JobLock(folder / "job.lock", "outbox", 0):
                line = send_waiting(config, job, now)
            if line:
                get_logger("bot").info(line)
        except JobBusyError:
            pass

    listener = Listener(bot, OffsetStore(folder / "telegram_offset.txt"), respond,
                        None if replay_day is not None else flush)
    try:
        if args.once:
            listener.maybe_flush()
            listener.poll(wait=0)
            report("bot", f"Answered {listener.handled} message(s); ignored {listener.ignored} from other chats.")
            return 0
        what = f"rehearsing on {replay_day} (data/replay.db)" if replay_day else "for your commands"
        print(f"The bot is listening {what}. Leave this window open; press Ctrl+C to stop.")
        listener.run()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        job.dbs.dispose()
    return 0


def cmd_menu(args: argparse.Namespace) -> int:
    from src.menu import Runner, run_menu

    def header() -> list[str]:
        try:  # the menu works even when the settings don't load: the doctor then says why
            from src.bot.messages import paper_test_line
            from src.config import load_settings
            from src.timeutil import format_manila, now_utc, slate_date

            settings, now = load_settings(ROOT), now_utc()
            return [f"Project PS5 · {format_manila(now)}, Manila", paper_test_line(settings, slate_date(now))]
        except Exception:
            return ["Project PS5"]

    return run_menu(Runner(ROOT), header)


def cmd_launch_check(args: argparse.Namespace) -> int:
    from src.data.mlb_api import MlbApi
    from src.doctor import FAIL, render, use_color
    from src.model.registry import Registry
    from src.pipeline.launch import launch_checks
    from src.pipeline.paper_test import CALLED_OFF
    from src.timeutil import format_manila, now_utc, slate_date

    config = load()
    now = now_utc()
    api = MlbApi.from_config(config)

    def opening(first: date) -> tuple[date, int]:
        games = api.schedule(first, first, f"schedule/launch-{first}.json", 0.0)
        return api.season_start(first.year), sum(g.state not in CALLED_OFF for g in games)

    checks = launch_checks(config.settings, ROOT, Registry.load(ROOT), slate_date(now), opening)
    print(render(checks, use_color(sys.stdout), f"{format_manila(now)}, Manila", "launch-check",
                 "Set for the paper test. Run python manage.py doctor too (secrets, databases, Telegram)."))
    return 1 if any(c.status == FAIL for c in checks) else 0


def cmd_tasks(args: argparse.Namespace) -> int:
    from pathlib import PureWindowsPath

    from src.pipeline.tasks import instructions, write_tasks
    from src.timeutil import manila_today

    config = load()
    out = ROOT / "data" / "tasks"
    written = write_tasks(config.settings, ROOT, out, manila_today().isoformat())
    if not on_windows():
        print(instructions(written, PureWindowsPath(out)))
        print("\n(This isn't Windows: the files name this computer's folders. Run the command on the laptop.)")
        return 0
    if not args.add:
        print(instructions(written, PureWindowsPath(out)))
        return 0
    return add_tasks(written, PureWindowsPath(out))


def on_windows() -> bool:
    return os.name == "nt"


def add_tasks(written: list[Any], out: Any) -> int:
    """Run the schtasks lines: add (or replace) each Task Scheduler entry. Returns 1 if any failed."""
    from src.pipeline.tasks import FOLDER, instructions, schtasks_lines

    failed = 0
    for (plan, _), line in zip(written, schtasks_lines(written, out), strict=True):
        done = subprocess.run(line, capture_output=True, text=True, check=False)
        if done.returncode == 0:
            print(f"Added to Task Scheduler: {FOLDER}\\{plan.job}")
        else:
            failed += 1
            print(f"Couldn't add {FOLDER}\\{plan.job}: {(done.stderr or done.stdout).strip() or 'no reason given'}")
    if failed:
        print("\nSome entries weren't added. These are the lines to try by hand in PowerShell:\n")
        print(instructions(written, out))
        return 1
    print("\nAll set: the jobs run by themselves now, and the bot starts within 5 minutes. Keep the laptop plugged "
          "in and signed in on game nights. To check one: schtasks /Query /TN \"Project PS5\\daily\" /V /FO LIST")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python manage.py",
        description="Project PS5: MLB picks assistant. Pick a command below.",
        epilog="Example: python manage.py doctor",
    )
    commands = parser.add_subparsers(title="commands", metavar="<command>")
    doctor = commands.add_parser("doctor", help="check the setup: one green or red line per part")
    doctor.set_defaults(func=cmd_doctor)
    hello = commands.add_parser("hello", help='send "Hello from Project PS5" to my Telegram')
    hello.set_defaults(func=cmd_hello)
    test = commands.add_parser("test", help="run the tests; extra words go to pytest, like: test -k config")
    test.set_defaults(func=cmd_test, pytest_args=[])
    chat_id = commands.add_parser("chat-id", help="list the chats that messaged the bot, to find my chat ID")
    chat_id.set_defaults(func=cmd_chat_id)
    backfill = commands.add_parser(
        "backfill", help="fill data/mlb.db with every game from 2015 on; carries on after a stop",
        description="Download and store every MLB game, player and ballpark from Retrosheet, the MLB Stats API "
                    "and the Chadwick register, then write a data report in reports/.",
    )
    backfill.add_argument("--from", dest="first", type=season_arg, help="first season (default: settings)")
    backfill.add_argument("--to", dest="last", type=season_arg, help="last season (default: settings)")
    backfill.add_argument("--redo", action="store_true",
                          help="download and load these seasons again, like after a Retrosheet correction")
    backfill.add_argument("--date", type=date_arg, help="act as if today were this date (YYYY-MM-DD)")
    backfill.set_defaults(func=cmd_backfill)
    game = commands.add_parser("game", help="show one stored game (score, starters, lineups) to compare with mlb.com")
    game.add_argument("game", help="our game ID, like NYA202404010, or MLB's game number, like 745444")
    game.set_defaults(func=cmd_game)
    extra = commands.add_parser(
        "backfill-extra", help="add day-ahead weather (2024 on) and past odds; carries on after a stop",
        description="Add Open-Meteo's day-ahead weather for every game from 2024 and the free 2025 odds set, link "
                    "the odds to our games and write a coverage report in reports/. Needs the backfill first.",
    )
    extra.add_argument("--redo", action="store_true", help="build every part again from the saved downloads")
    extra.add_argument("--paid-odds", action="store_true",
                       help="also download The Odds API's past snapshots (needs the paid month; uses credits)")
    extra.add_argument("--date", type=date_arg, help="act as if today were this date (YYYY-MM-DD)")
    extra.set_defaults(func=cmd_backfill_extra)
    check = commands.add_parser(
        "odds-check", help="ask The Odds API which past games it lists at 3 PM (about 5 credits)",
        description="The free coverage check: one 1-credit call per date asks The Odds API which games it listed at "
                    "07:00 UTC, and compares them with our games. Run it before buying the paid month.",
    )
    check.set_defaults(func=cmd_odds_check)
    health = commands.add_parser(
        "health", help="check every data source; a broken one alerts Telegram and turns its picks off",
        description="Check that each data source answers, is fresh and looks normal. A broken source sends a plain "
                    "Telegram alert and turns off the picks that need it until a later check finds it working.",
    )
    health.add_argument("--test-alert", action="store_true",
                        help="send a practice alert to Telegram, to see that alerts reach your phone")
    health.set_defaults(func=cmd_health)
    features = commands.add_parser(
        "build-features", help="build the model's inputs (features) for every stored game; --date shows one day",
        description="Build one row of features per game, each made only from games finished on earlier US dates, "
                    "with its labels, into the features table of data/mlb.db. Needs the backfill first.",
    )
    features.add_argument("--from", dest="first", type=season_arg, help="first season (default: settings)")
    features.add_argument("--to", dest="last", type=season_arg, help="last season (default: settings)")
    features.add_argument("--date", type=date_arg, help="show one day's games and features as a table (YYYY-MM-DD)")
    features.add_argument("--game", help="show every feature of one game, like NYA202607040, with its starters' "
                                         "last 5 starts")
    features.add_argument("--check-leakage", type=int, metavar="N",
                          help="rebuild N random stored games from only what was known at the time; all must match")
    features.set_defaults(func=cmd_build_features)
    train = commands.add_parser(
        "train", help="walk-forward test LightGBM and the logistic regression; save the better one with a report",
        description="Predict each development season (2019-2025) with models trained only on earlier seasons, keep "
                    "LightGBM only if it beats the logistic regression, train the candidate through 2025, save it in "
                    "models/ and write reports/model_report_<version>.md. 2026 is never read here, except by "
                    "--final: the one-time final exam, which predicts every 2026 game once with the saved model.",
    )
    train.add_argument("--final", action="store_true",
                       help="the one-time 2026 final exam: the model part now, the market part once 2026's odds exist")
    train.set_defaults(func=cmd_train)
    models = commands.add_parser("models", help="list the saved models and which one is live")
    models.set_defaults(func=cmd_models)
    promote_cmd = commands.add_parser(
        "promote", help="make a candidate the live model (refused while the paper test runs)",
        description="Make a saved candidate the live model. Refused during the paper test; in live mode the "
                    "candidate must beat the live model's logged 3 PM chances on the latest 1,000 finished games.",
    )
    promote_cmd.add_argument("version", help="the model's version, like ml-20261221-1 (see python manage.py models)")
    promote_cmd.set_defaults(func=cmd_promote)
    rollback_cmd = commands.add_parser("rollback", help="make the model that was live before the current one live "
                                                        "again")
    rollback_cmd.add_argument("--market", default="moneyline", choices=["moneyline"], help="which model (moneyline)")
    rollback_cmd.set_defaults(func=cmd_rollback)
    predict = commands.add_parser("predict", help="show one day's chances and reasons from the live model")
    predict.add_argument("--date", type=date_arg, required=True, help="the US date of the games (YYYY-MM-DD)")
    predict.add_argument("--version", help="use this saved model instead of the live one")
    predict.set_defaults(func=cmd_predict)
    blend = commands.add_parser(
        "blend", help="fit the blend of the market's chance and the model's; report success criterion 3",
        description="Fit outcome ~ logit(market's no-vig chance at 3 PM) + logit(model's chance) on every development "
                    "game with odds, using the model's walk-forward chances, and write reports/blend_<version>.md. "
                    "--save writes the weights into config/settings.toml (refused while the paper test runs).",
    )
    blend.add_argument("--save", action="store_true", help="write the fitted weights into config/settings.toml")
    blend.add_argument("--version", help="use this saved model instead of the live one (or the newest)")
    blend.set_defaults(func=cmd_blend)
    backtest = commands.add_parser(
        "backtest", help="replay each development season with odds day by day, as if the system had been live",
        description="Replay picks, price checks, leans, stakes, results and the bankroll day by day for each "
                    "development season with odds, and write reports/backtest_<date>.md with bankroll charts and "
                    "every bet in a CSV. Nothing is written to live.db.",
    )
    backtest.add_argument("--from", dest="first", type=season_arg, help="first season (default: the first "
                                                                         "development season)")
    backtest.add_argument("--to", dest="last", type=season_arg, help="last season (default: the last development "
                                                                      "season)")
    backtest.add_argument("--version", help="use this saved model instead of the live one (or the newest)")
    backtest.set_defaults(func=cmd_backtest)
    gate = commands.add_parser(
        "gate", help="the go-live gate: PASS or NOT YET, with each bar's number, range and bar",
        description="Check the Brief's four strict go-live bars (lean CLV, CLV at my book's prices, honest chances, "
                    "reliable runs). Until the paper test logs its data it rehearses on the backtest, where it says "
                    "NOT YET by design. Profit is shown but never decides; you make the final call.",
    )
    gate.add_argument("--version", help="use this saved model instead of the live one (or the newest)")
    gate.set_defaults(func=cmd_gate)
    daily = commands.add_parser(
        "daily", help="the 3 PM job: today's picks, price checks and leans (--date replays a past day)",
        description="Make today's picks, price checks and shadow leans from the frozen model, the 3 PM odds and the "
                    "money rules, save each with a snapshot of its features and odds, and send the 3 PM message to "
                    "Telegram. A second run shows the saved picks again and sends nothing new. --date replays a past "
                    "day into data/replay.db; its message is shown, and sent only with --send.",
    )
    daily.add_argument("--date", type=date_arg, help="replay this past US date, like 2026-06-15")
    daily.add_argument("--send", action="store_true",
                       help="send a replay's message to Telegram too, marked as a replay (a live run always sends)")
    daily.set_defaults(func=cmd_daily)
    closing = commands.add_parser(
        "closing", help="the closing odds, in up to 4 waves just before first pitch (--date replays a past day)",
        description="Take the closing odds for the current slate: the games are grouped into at most 4 waves by "
                    "start time, and each wave's odds are taken 5 minutes before its first game. Task Scheduler "
                    "runs it every 15 minutes overnight; it calls The Odds API only when a wave is due.",
    )
    closing.add_argument("--date", type=date_arg, help="replay this past US date's waves, like 2026-06-15")
    closing.set_defaults(func=cmd_closing)
    results = commands.add_parser(
        "results", help="grade finished picks, add CLV and the day's box scores (--date replays a past day)",
        description="Grade every pick and parlay whose game is over (win, loss, push or void), add closing prices "
                    "and CLV for picks, price checks, book prices and shadow leans, add the season's new box scores "
                    "to data/mlb.db, and check the stop rules. Task Scheduler runs it at 2:00 PM Manila.",
    )
    results.add_argument("--date", type=date_arg, help="replay this past US date's grading, like 2026-06-15")
    results.add_argument("--send", action="store_true",
                         help="send a replay's results to Telegram too, marked as a replay (a live run always sends)")
    results.set_defaults(func=cmd_results)
    update = commands.add_parser(
        "update", help="check the day's picks again: new starters, postponements (--date replays a past day)",
        description="Read the day's games from MLB again. A postponed or cancelled game cancels its picks; a new "
                    "starting pitcher re-runs that game with the frozen model and a fresh odds check, and marks each "
                    "pick still good or changed. Each change goes to Telegram once. Task Scheduler runs it every "
                    "hour from 9 PM to 10 AM Manila.",
    )
    update.add_argument("--date", type=date_arg, help="replay this past US date's update, like 2026-06-15")
    update.add_argument("--send", action="store_true",
                        help="send a replay's update to Telegram too, marked as a replay (a live run always sends)")
    update.set_defaults(func=cmd_update)
    weekly = commands.add_parser(
        "weekly", help="the week's summary (Mon to Sun US dates): picks, CLV, leans, baselines (--send)",
        description="Sum up a week of US dates, Monday to Sunday: strong picks with ROI and CLV and their likely "
                    "ranges, shadow leans' CLV, price checks, parlays, every home team and every favorite at the "
                    "same prices, and what you placed and skipped. The results job sends it every Monday by itself; "
                    "this shows it (and --send sends it, once).",
    )
    weekly.add_argument("--date", type=date_arg, help="the week holding this US date (default: the last full week)")
    weekly.add_argument("--replay", action="store_true", help="read data/replay.db instead of the paper test's live.db")
    weekly.add_argument("--send", action="store_true", help="send it to Telegram too (only once a week)")
    weekly.set_defaults(func=cmd_weekly)
    odds = commands.add_parser(
        "odds", help="log my book's price for a pick or price check, like: odds 3 1.95",
        description="Log my book's decimal price for today's pick or price check NUMBER (the numbers are in the 3 PM "
                    "report). The edge is worked out again at that price: a pick below 3% is dropped (don't bet "
                    "it), and a price check at 3% or more becomes a strong pick if the day's limits allow. Every "
                    "price is kept to measure its CLV.",
    )
    odds.add_argument("number", type=int, help="the pick's or price check's number, like 3")
    odds.add_argument("price", type=float, help="my book's decimal odds, like 1.95")
    odds.add_argument("--date", type=date_arg, help="a replayed US date's pick, like 2026-06-15 (in data/replay.db)")
    odds.set_defaults(func=cmd_odds)
    placed = commands.add_parser(
        "placed", help="log my bet on a pick or price check, like: placed 1 3.10 100",
        description="Log that I bet today's pick or price check NUMBER at my book's decimal PRICE for STAKE PHP. "
                    "It warns me if the price is below the lowest odds worth taking, or if I bet more, or more "
                    "often, than the plan suggests. If I didn't log my book's price with odds first, this price "
                    "counts as my book's price too. Nothing is bet anywhere: it's my own record.",
    )
    placed.add_argument("number", type=int, help="the pick's or price check's number, like 1")
    placed.add_argument("price", type=float, help="my book's decimal odds, like 3.10")
    placed.add_argument("stake", type=float, help="my stake in PHP, like 100")
    placed.add_argument("--date", type=date_arg, help="a replayed US date's pick, like 2026-06-15 (in data/replay.db)")
    placed.set_defaults(func=cmd_placed)
    skip = commands.add_parser(
        "skip", help="log that I didn't bet a pick, and why, like: skip 1 price too low",
        description="Log that I didn't bet today's pick or price check NUMBER, with my reason. A skipped pick is "
                    "still graded on paper, so we can see later whether skipping helped.",
    )
    skip.add_argument("number", type=int, help="the pick's or price check's number, like 1")
    skip.add_argument("reason", nargs="+", help="why, like: price too low")
    skip.add_argument("--date", type=date_arg, help="a replayed US date's pick, like 2026-06-15 (in data/replay.db)")
    skip.set_defaults(func=cmd_skip)
    menu = commands.add_parser(
        "menu", help="a numbered menu for the everyday commands (or double-click PS5.bat)",
        description="Choose what to do by number: today's picks, the stats, the checks, a job by hand, the bot, "
                    "Task Scheduler, the latest version. Each choice runs the same command you could type.",
    )
    menu.set_defaults(func=cmd_menu)
    launch = commands.add_parser(
        "launch-check", help="is everything set for the paper test? (dates, Opening Day, model, blend, tasks)",
        description="One line for each thing the paper test needs: paper mode, the start date and the gate's date, "
                    "MLB's own Opening Day (asked fresh), the live model, the blend and the Task Scheduler files. "
                    "It changes nothing.",
    )
    launch.set_defaults(func=cmd_launch_check)
    bot = commands.add_parser(
        "bot", help="listen for my Telegram commands while the laptop is on (Ctrl+C stops it)",
        description="Read my Telegram commands and answer them, and every minute send the messages Telegram "
                    "didn't take earlier. Task Scheduler starts it when I sign in (python manage.py tasks).",
    )
    bot.add_argument("--replay", type=date_arg, help="rehearse the commands on a replayed US date, like 2025-07-02 "
                                                    "(in data/replay.db)")
    bot.add_argument("--once", action="store_true", help="answer the waiting messages once, then stop")
    bot.set_defaults(func=cmd_bot)
    ask = commands.add_parser(
        "ask", help="answer a Telegram command here, without Telegram, like: ask /today",
        description="Answer one of the bot's commands on this laptop, exactly as the bot would in Telegram: "
                    "/today, /odds 4 2.15, /placed 1 3.10 100, /skip 1 reason, /note 1 text, /stats, /pause, "
                    "/resume or /help. Commands that write take data/job.lock, like the jobs.",
    )
    ask.add_argument("words", nargs="+", help="the command and its words, like /odds 4 2.15")
    ask.add_argument("--date", type=date_arg, help="rehearse on a replayed US date, like 2025-07-02 "
                                                  "(in data/replay.db)")
    ask.set_defaults(func=cmd_ask)
    note = commands.add_parser(
        "note", help="save a note on a pick, like: note 1 ArenaPlus only had 3.00",
        description="Save a note on today's pick or price check NUMBER.",
    )
    note.add_argument("number", type=int, help="the pick's or price check's number, like 1")
    note.add_argument("text", nargs="+", help="the note")
    note.add_argument("--date", type=date_arg, help="a replayed US date's pick, like 2026-06-15 (in data/replay.db)")
    note.set_defaults(func=cmd_note)
    tasks = commands.add_parser(
        "tasks", help="write the Windows Task Scheduler entries for the jobs and the bot, and how to add them",
        description="Write data/tasks/ps5-results.xml, ps5-daily.xml, ps5-update.xml, ps5-closing.xml and "
                    "ps5-bot.xml, with the times from the [pipeline] settings. Prints the schtasks lines that add "
                    "them to Windows, or runs them with --add.",
    )
    tasks.add_argument("--add", action="store_true", help="add the entries to Windows' Task Scheduler now")
    tasks.set_defaults(func=cmd_tasks)
    return parser


def explain_error(err: BaseException, argv: list[str]) -> int:
    """Print a plain-English message for expected problems, and the full details for anything else."""
    from src.bot.send import TelegramError
    from src.config import ConfigError
    from src.data.errors import DataError
    from src.logs import FILE_ONLY

    expected = isinstance(err, (ConfigError, TelegramError, DataError))
    log = logging.getLogger("ps5")
    if log.handlers:  # once logging is set up, the problem also goes into today's log file
        # an expected problem is printed below in plain words, so its log line skips the screen
        log.error(
            "%s failed: %s: %s", " ".join(argv) or "command", type(err).__name__, err,
            extra=FILE_ONLY if expected else None,
        )
    if expected:
        print(f"\n{err}", file=sys.stderr)
    elif isinstance(err, ModuleNotFoundError):
        print(f"\nA package is missing ({err.name}). Install the project's packages:\n  {PIP_FIX}", file=sys.stderr)
    else:
        traceback.print_exc()
        print("\nSomething unexpected went wrong. Copy everything above into Claude.", file=sys.stderr)
    return 1


def utf8_output() -> None:
    """Make printed text UTF-8 even when it's sent to a file, so Windows never chokes on a symbol."""
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", "") or "").lower().replace("-", "")
        if hasattr(stream, "reconfigure") and encoding != "utf8":
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    utf8_output()
    argv = sys.argv[1:] if argv is None else argv
    parser = build_parser()
    if argv[:1] == ["test"]:  # everything after "test" goes to pytest untouched, like -k config
        args = argparse.Namespace(func=cmd_test, pytest_args=argv[1:])
    else:
        args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130
    except Exception as err:  # every error ends with a clear message, never a silent failure
        return explain_error(err, argv)


if __name__ == "__main__":
    use_project_venv()
    raise SystemExit(main())
