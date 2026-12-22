"""Tests for src/bot/commands.py: only my chat gets answers, commands parse, and bad input gets a friendly reply."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.betting.risk import Risk
from src.bot import commands
from src.bot.commands import (
    NOTE_USAGE,
    ODDS_USAGE,
    PLACED_USAGE,
    RESUME_USAGE,
    SKIP_USAGE,
    Context,
    answer,
    latest_day,
)
from src.bot.messages import HELP, REPLAY_LINE
from src.bot.notify import send_daily
from src.config import load_config
from src.db import open_databases
from src.model.registry import Registry
from src.pipeline.daily import run_daily
from src.pipeline.ledger import Ledger, ledger_now
from src.pipeline.sources import Job
from src.pipeline.tables import PLACED, SKIPPED, Bet, DayRun, Note, Pick, RiskEvent
from tests.pipeline_helpers import (
    REPLAY_DAY,
    FakeSources,
    constant,
    slate_game,
    us_day,
    utc,
    with_static,
    write_constant_model,
)

DAY = us_day(REPLAY_DAY)
NOW = utc("2026-06-15T07:00")  # 3 PM Manila
AT = utc("2026-06-15T08:00")  # 4 PM Manila: after the 3 PM message, before first pitch
MY_CHAT = "987654321"
GAMES = [slate_game("NYA202606150", "2026-06-15T23:05"),
         slate_game("ATL202606150", "2026-06-15T23:20", away=121, home=144)]
MARKET = {"NYA202606150": 0.50, "ATL202606150": 0.62}


@pytest.fixture
def make_job(project, config):
    with_static(project)
    write_constant_model(project, config.settings)
    dbs = open_databases(config)
    yield lambda sources, cfg=config: Job(cfg, project, dbs, Registry.load(project), sources)
    dbs.dispose()


@pytest.fixture
def made(make_job):
    """After the 3 PM job: pick 1 is the Yankees, price check 2 the Braves."""
    job = make_job(FakeSources(list(GAMES), dict(MARKET)))
    run_daily(job, DAY, NOW, predict=constant(0.65))
    return job


class Asker:
    """Sends commands as if from my chat, and records which commands took the job lock."""

    def __init__(self, job: Job, at=AT, day=DAY):
        self.job, self.at, self.day = job, at, day
        self.locked: list[str] = []

    def lock(self, name: str):
        self.locked.append(name)
        return nullcontext()

    def __call__(self, text: str, chat: str = MY_CHAT) -> str | None:
        return answer(text, chat, MY_CHAT, lambda: Context(self.job, self.day, self.at, self.lock))


def test_other_chats_get_no_reply_at_all():
    def never():
        raise AssertionError("a stranger's message must not even open the databases")

    assert answer("/today", "111222333", MY_CHAT, never) is None
    assert answer("/odds 1 2.10", -100123, MY_CHAT, never) is None
    assert answer("hello", 987654321, MY_CHAT, lambda: None) is not None  # my chat, as a number


def test_help_unknown_commands_and_plain_text(made):
    ask = Asker(made)
    assert ask("/help") == HELP == ask("/start") == ask("/HELP@ps5_bot")
    assert ask("/bet 1") == "I don't know /bet. Send /help for the list."
    assert ask("thanks!") == "Send a command, like /today. /help lists them all."
    assert ask("") == "Send a command, like /today. /help lists them all."


def test_bad_input_gets_a_friendly_reply_and_writes_nothing(made):
    ask = Asker(made)
    assert ask("/odds 4") == ODDS_USAGE
    assert ask("/odds x 2.10") == ODDS_USAGE
    assert ask("/odds 1 two") == ODDS_USAGE
    assert ask("/odds 9 2.10") == "There's no number 9 for Mon 15 Jun: the numbers are 1 to 2."
    assert ask("/placed 1 +150 100") == ("Odds must be decimal, from 1.01 to 50, like 2.50. +150 looks like American "
                                         "odds: that's 2.50 in decimal.")
    assert ask("/placed 1 2.10") == PLACED_USAGE
    assert ask("/placed 1 2.10 lots") == PLACED_USAGE
    assert ask("/placed 1 2.10 99.5").startswith("A stake is a whole number of pesos")
    assert ask("/skip 1") == SKIP_USAGE
    assert ask("/note 2") == NOTE_USAGE
    assert ask("/resume now") == RESUME_USAGE
    with Session(made.dbs.live) as session:
        assert session.scalars(select(Bet)).all() == [] and session.scalars(select(Note)).all() == []


def test_today_shows_each_number_with_its_status(made):
    ask = Asker(made)
    lines = ask("/today").split("\n")
    assert lines[0] == "Mon 15 Jun (US date), as of 4:00 PM Mon 15 Jun Manila"
    assert lines[1] == "1) Yankees to win vs Red Sox: strong pick, 100 PHP."
    assert lines[2].startswith("   Bet only at ") and lines[2].endswith("or better. First pitch 7:05 AM Tue 16 Jun.")
    assert lines[3].startswith("2) Braves to win vs Mets: price check, needs ")
    assert lines[-1] == "Your bets so far: 0 PHP. The daily cap is 600 PHP."
    ask("/placed 1 2.10 100")
    ask("/skip 2 price too low")
    lines = ask("/today").split("\n")
    assert lines[1] == "1) Yankees to win vs Red Sox: you placed 100 at 2.10."
    assert lines[2] == "2) Braves to win vs Mets: you skipped it."
    assert lines[-1] == "Your bets so far: 100 PHP. The daily cap is 600 PHP."
    started = Asker(made, at=utc("2026-06-15T23:10"))("/today").split("\n")
    assert started[1] == "1) Yankees to win vs Red Sox: you placed 100 at 2.10."
    assert ask.locked == ["placed", "skip"]  # reading needs no lock


def test_today_before_the_3_pm_run_and_on_a_day_without_picks(make_job):
    job = make_job(FakeSources(list(GAMES), dict(MARKET)))
    assert Asker(job)("/today") == "Mon 15 Jun (US date), as of 4:00 PM Mon 15 Jun Manila: no 3 PM message for " \
                                   "this date yet."
    job.sources.refuse = "this month's odds budget is spent"
    run_daily(job, DAY, NOW, predict=constant(0.65))  # no 3 PM odds: a blocked day
    assert Asker(job)("/today").split("\n") == [
        "Mon 15 Jun (US date), as of 4:00 PM Mon 15 Jun Manila: no strong picks or price checks.",
        "Why: no 3 PM odds (this month's odds budget is spent). Without the market's prices there's no edge to judge."]


def test_odds_logs_my_books_price_under_the_lock(made):
    ask = Asker(made)
    reply = ask("/odds 2 5.00")
    assert reply.startswith("Pick 2 (Home team to win vs Away team): at your book's 5.00 the edge is +")
    assert reply.endswith(", so it's now a strong pick. Stake 100 PHP. Logged for CLV.")
    assert ask.locked == ["odds"]
    with Session(made.dbs.live) as session:
        assert session.scalars(select(Pick).where(Pick.number == 2)).one().kind == "pick"
    assert "2) Braves to win vs Mets: strong pick, 100 PHP." in ask("/today")


def test_placed_skip_and_note_write_their_rows(made):
    ask = Asker(made)
    placed = ask("/placed 1 2.10 100php")
    assert placed.startswith("Logged: 100 PHP on pick 1 (Home team to win vs Away team) at 2.10")
    assert ask("/skip 2 price   too low") == ("Logged: you skipped pick 2 (Home team to win vs Away team): price too "
                                               "low.")
    assert ask("/note 1 ArenaPlus only had 2.05") == "Note saved on pick 1 (Home team to win vs Away team)."
    assert ask("/skip 1 changed my mind").startswith("You logged a bet on pick 1 (100 PHP at 2.10)")
    with Session(made.dbs.live) as session:
        assert sorted(b.action for b in session.scalars(select(Bet))) == [PLACED, SKIPPED]
        assert [n.text for n in session.scalars(select(Note))] == ["ArenaPlus only had 2.05"]
    assert ask.locked == ["placed", "skip", "note", "skip"]


def test_a_bigger_stake_gets_the_overbetting_warning(made):
    reply = Asker(made)("/placed 1 2.10 300")
    assert "Warning: the suggested stake is 100 PHP and you bet 300." in reply


def test_pause_and_resume(made):
    ask = Asker(made)
    assert ask("/resume") == "Picks aren't paused."
    assert ask("/pause exams week") == ("Picks are paused (exams week). The 3 PM message will say \"no picks today\" "
                                        "and why; shadow leans are still logged for the gate. Send /resume to start "
                                        "again.")
    assert ask("/pause").startswith("Picks are already paused (you paused picks (exams week)).")
    with Session(made.dbs.live) as session:
        assert ledger_now(session, made.settings, until=AT).paused == "you paused picks (exams week)"
    assert ask("/resume") == "Picks are back on from the next 3 PM run."
    with Session(made.dbs.live) as session:
        assert ledger_now(session, made.settings, until=AT).paused is None
        assert [e.kind for e in session.scalars(select(RiskEvent).order_by(RiskEvent.id))] == ["pause", "resume"]
    assert ask.locked == ["resume", "pause", "pause", "resume"]


def stopped_ledger(review: bool = False, drawdown: bool = False, bankroll: float = 9_500, manual: str | None = None):
    risk = Risk(10_000, 0.25, 5)
    risk.review_needed, risk.stopped, risk.bankroll = review, drawdown, bankroll
    return Ledger(risk, manual)


def test_resume_after_the_stop_rules(made, monkeypatch):
    ask = Asker(made)
    ledger = stopped_ledger(review=True)
    monkeypatch.setattr(commands, "ledger_now", lambda session, settings, until=None: ledger)
    assert ask("/resume") == ("Picks are paused by a stop rule: 5 losses in a row. Answer the self-review questions "
                              "in the alert, then send /resume reviewed")
    assert ask("/resume restart") == "Picks weren't stopped by the 25% drop, so there's nothing to restart."
    assert ask("/resume reviewed") == ("Self-review noted. Picks are back on from the next 3 PM run, and the losing "
                                       "streak starts at 0.")
    ledger = stopped_ledger()
    assert ask("/resume reviewed") == "There's no self-review waiting: picks aren't paused for losses in a row."
    ledger = stopped_ledger(drawdown=True, bankroll=7_400)
    assert ask("/resume") == ("Picks are paused by a stop rule: the bankroll fell 25% below its start. Read the "
                              "checklist in Part C of docs/master-prompt.md, then send /resume restart")
    assert ask("/resume restart") == ("Restarted: picks are back on from the next 3 PM run. The bankroll is still 26% "
                                      "below its start, so the next graded pick stops picks again. The usual way "
                                      "back is the Part C checklist and a fresh 8-week paper test.")
    ledger = stopped_ledger(review=True, drawdown=True, bankroll=7_400)
    assert ask("/resume reviewed") == ("Self-review noted, and the losing streak starts at 0. But picks stay paused: "
                                       "the bankroll fell 25% below its start. Read the checklist in Part C of "
                                       "docs/master-prompt.md, then send /resume restart")
    ledger = stopped_ledger(review=True, manual="you paused picks (exams)")
    assert ask("/resume") == ("Your pause is over, but picks are still paused by a stop rule: 5 losses in a row. "
                              "Answer the self-review questions in the alert, then send /resume reviewed")
    with Session(made.dbs.live) as session:
        kinds = [e.kind for e in session.scalars(select(RiskEvent).order_by(RiskEvent.id))]
    assert kinds == ["review_done", "restart", "review_done", "resume"]


def test_stats_before_and_during_the_paper_test(made, make_job, project):
    before = Asker(made)("/stats").split("\n")
    assert before[:2] == ["The paper test hasn't started (paper_test.start_date in the settings). Everything logged "
                          "so far:", "Bankroll 10,000 PHP (start 10,000, +0.0%)."]
    assert "Strong picks: none graded yet." in before and before[-1].startswith("The go-live gate starts counting")
    started = load_config(project, environ={"PS5_PAPER_TEST_START_DATE": REPLAY_DAY})
    send_daily(made, DAY, utc("2026-06-15T07:01"), lambda text: None)  # the 3 PM message reached Telegram
    during = Asker(make_job(made.sources, started), at=utc("2026-06-15T13:00"))("/stats").split("\n")
    assert during[0] == "Paper test: day 1 of 56 (started Mon 15 Jun)."
    assert "Go-live gate so far (all four must pass at week 8):" in during
    assert "a) Shadow leans: none with a closing price yet." in during
    assert "b) Your book's prices: 0 of 100 logged." in during
    assert "c) The model's chances: no finished games yet." in during
    assert during[-1] == "d) On time 1 of 1 day. Closing prices for 0 of 0 games. No data incidents."


def test_a_rehearsal_marks_every_reply(make_job):
    job = make_job(FakeSources(list(GAMES), dict(MARKET), replay=True))
    run_daily(job, DAY, NOW, predict=constant(0.65))
    reply = Asker(job)("/today")
    assert reply.startswith(f"{REPLAY_LINE}\nMon 15 Jun (US date), as of 4:00 PM")


def test_an_unexpected_error_never_shows_a_traceback(made, monkeypatch, caplog):
    def broken(ctx, args):
        raise RuntimeError("database is locked")

    monkeypatch.setitem(commands.HANDLERS, "today", broken)
    reply = Asker(made)("/today")
    assert reply == "Sorry, /today didn't work: something unexpected went wrong. It's in today's log file."
    assert "database is locked" not in reply and "The command /today failed" in caplog.text


def test_the_numbers_mean_the_latest_3_pm_message(made):
    with Session(made.dbs.live) as session, session.begin():
        assert latest_day(session, utc("2026-06-16T06:00"), made.settings) == DAY  # 2 PM next day: still today's
        assert latest_day(session, utc("2026-06-16T07:00"), made.settings) == DAY  # tomorrow's run is late
        session.add(DayRun(us_date=date(2026, 6, 16), made_at=utc("2026-06-16T07:00"), status="no_games",
                           on_time=True))
        assert latest_day(session, utc("2026-06-16T08:00"), made.settings) == DAY  # a day off sends nothing
        assert latest_day(session, utc("2026-06-01T08:00"), made.settings) == date(2026, 6, 1)  # nothing earlier


def test_a_running_job_makes_a_command_wait_then_say_so(made):
    from src.pipeline.lock import JobBusyError

    class Busy(Asker):
        def lock(self, name):
            raise JobBusyError("another job held the lock")

    assert Busy(made)("/odds 2 5.00") == ("A Project PS5 job is running right now, so /odds changed nothing. Send it "
                                         "again in a few minutes.")
    with Session(made.dbs.live) as session:
        assert session.scalars(select(Pick).where(Pick.number == 2)).one().book_price is None


def test_an_unreadable_database_gets_a_plain_reply():
    def broken():
        raise RuntimeError("database is locked")

    reply = answer("/today", MY_CHAT, MY_CHAT, broken)
    assert reply == "Sorry, /today didn't work: something unexpected went wrong. It's in today's log file."
