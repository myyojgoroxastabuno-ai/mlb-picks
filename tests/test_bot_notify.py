"""Tests for src/bot/notify.py: the jobs' messages go to the outbox once, and failed ones are tried again."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.betting.risk import Risk
from src.bot.messages import REPLAY_LINE
from src.bot.notify import (
    daily_key,
    send_daily,
    send_failure_alert,
    send_gate,
    send_results,
    send_stop_alert,
    send_update,
    send_waiting,
    send_weekly,
    team_codes,
)
from src.config import load_config
from src.db import Incident, open_databases
from src.model.registry import Registry
from src.pipeline.bet_log import log_placed
from src.pipeline.daily import run_daily
from src.pipeline.ledger import Ledger, add_event
from src.pipeline.results import run_results
from src.pipeline.sources import Job
from src.pipeline.tables import Message
from src.pipeline.update import run_update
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
NOW = utc("2026-06-15T07:00")
GAMES = [slate_game("NYA202606150", "2026-06-15T23:05"),
         slate_game("ATL202606150", "2026-06-15T23:20", away=121, home=144)]
MARKET = {"NYA202606150": 0.50, "ATL202606150": 0.62}


class Phone:
    def __init__(self):
        self.got: list[str] = []
        self.down = False

    def __call__(self, text: str) -> None:
        if self.down:
            raise RuntimeError("no internet")
        self.got.append(text)


@pytest.fixture
def make_job(project, config):
    with_static(project)
    write_constant_model(project, config.settings)
    dbs = open_databases(config)
    yield lambda sources: Job(config, project, dbs, Registry.load(project), sources)
    dbs.dispose()


def keys(job) -> list[str]:
    with Session(job.dbs.live) as session:
        return [m.key for m in session.scalars(select(Message).order_by(Message.id))]


def test_the_3_pm_message_goes_out_once(make_job):
    job, phone = make_job(FakeSources(GAMES, MARKET)), Phone()
    assert send_daily(job, DAY, NOW, phone) is None  # the daily job hasn't run
    run_daily(job, DAY, NOW, predict=constant(0.65))
    first = send_daily(job, DAY, NOW, phone)
    assert first.sent and first.key == "daily:2026-06-15" and phone.got == [first.text]
    assert phone.got[0].startswith("MLB for Mon 15 Jun (US date): 1 strong pick")
    again = send_daily(job, DAY, NOW + timedelta(minutes=10), phone)
    assert again.already and len(phone.got) == 1


def test_a_blocked_days_message_doesnt_stop_the_later_picks(make_job):
    sources, phone = FakeSources(GAMES, MARKET, fail="odds"), Phone()
    job = make_job(sources)
    run_daily(job, DAY, NOW, predict=constant(0.65))
    blocked = send_daily(job, DAY, NOW, phone)
    assert blocked.key == "daily-blocked:2026-06-15" and "no picks today" in blocked.text
    with Session(job.dbs.live) as session, session.begin():
        for incident in session.scalars(select(Incident)):
            incident.closed_at = utc("2026-06-15T07:20")
    sources.fail = None
    later = utc("2026-06-15T07:25")
    run_daily(job, DAY, later, predict=constant(0.65))
    picks = send_daily(job, DAY, later, phone)
    assert picks.sent and picks.key == "daily:2026-06-15" and "1 strong pick" in picks.text
    assert len(phone.got) == 2 and keys(job) == ["daily-blocked:2026-06-15", "daily:2026-06-15"]


def test_no_message_on_a_day_without_games(make_job):
    job, phone = make_job(FakeSources([], {})), Phone()
    run_daily(job, DAY, NOW, predict=constant(0.65))
    assert send_daily(job, DAY, NOW, phone) is None and phone.got == [] and keys(job) == []


def test_a_replay_keeps_its_message_and_marks_it(make_job):
    job, phone = make_job(FakeSources(GAMES, MARKET, replay=True)), Phone()
    run_daily(job, DAY, NOW, predict=constant(0.65))
    kept = send_daily(job, DAY, NOW, None)
    assert not kept.sent and kept.text.startswith("REPLAY of a past day, not real picks.\n")
    assert send_waiting(job, NOW, phone) == [] and phone.got == []  # replays never retry by themselves


def test_failed_messages_are_tried_again_by_the_next_job(make_job):
    job, phone = make_job(FakeSources(GAMES, MARKET)), Phone()
    run_daily(job, DAY, NOW, predict=constant(0.65))
    phone.down = True
    assert not send_daily(job, DAY, NOW, phone).sent
    phone.down = False
    tried = send_waiting(job, utc("2026-06-15T13:00"), phone)  # the 9 PM update
    assert [d.sent for d in tried] == [True] and phone.got[0].startswith("(Sent late: this was written at 3:00 PM")
    assert send_waiting(job, utc("2026-06-15T14:00"), None) == []


def test_without_the_teams_file_the_saved_labels_are_used(make_job, project):
    job, phone = make_job(FakeSources(GAMES, MARKET)), Phone()
    (project / "data" / "static" / "teams.csv").unlink()
    assert team_codes(job) is None
    run_daily(job, DAY, NOW, predict=constant(0.65))
    delivery = send_daily(job, DAY, NOW, phone)
    assert "1) Home team to win vs Away team (moneyline)" in delivery.text  # the label the 3 PM run saved


def test_the_keys():
    assert daily_key(DAY, "picks") == "daily:2026-06-15" == daily_key(DAY, "no_picks")
    assert daily_key(DAY, "blocked") == "daily-blocked:2026-06-15"


@pytest.fixture
def made(make_job):
    """A live day after the 3 PM job: pick 1 is the Yankees, price check 2 the Braves."""
    sources = FakeSources(list(GAMES), dict(MARKET))
    job = make_job(sources)
    run_daily(job, DAY, NOW, predict=constant(0.65))
    return job, sources


def test_an_update_goes_out_once_with_short_names(made):
    job, sources = made
    phone, at = Phone(), utc("2026-06-15T13:00")  # 9 PM Manila
    sources.games[0] = replace(GAMES[0], home_probable_id=503, home_probable_name="New Guy")
    result = run_update(job, DAY, at, predict=constant(0.70))
    delivery = send_update(job, result, at, phone)
    assert delivery.key.startswith("update:") and phone.got == [delivery.text]
    assert delivery.text.startswith("Update, 9:00 PM Mon 15 Jun (Manila)\n\n"
                                    "Pick 1 still good: the Yankees' starter changed (pitcher 502 out, New Guy in).\n"
                                    "Yankees now: model 70%, blend ")
    assert send_update(job, result, at, phone).already and len(phone.got) == 1
    later = utc("2026-06-15T14:00")
    assert send_update(job, run_update(job, DAY, later), later, phone) is None  # nothing new: nothing sent


def test_a_postponement_names_the_game_and_cancels_its_picks(made):
    job, sources = made
    phone, at = Phone(), utc("2026-06-15T13:00")
    sources.games[1] = replace(GAMES[1], state="postponed", status="Postponed")
    delivery = send_update(job, run_update(job, DAY, at), at, phone)
    assert delivery.text.split("\n\n")[1] == (
        "Game postponed: Mets at Braves, Mon 15 Jun.\n"
        "Price check 2 is cancelled. If you already bet, check your book's rules; most void the bet.")


def test_the_results_go_out_once_with_my_bets(made, monkeypatch):
    import src.pipeline.results as results

    monkeypatch.setattr(results, "add_box_scores", lambda job, until, now, graded: None)
    job, sources = made
    log_placed(job, DAY, 1, 2.10, 100, utc("2026-06-15T08:00"))
    sources.games[0] = replace(GAMES[0], state="final", away_score=2, home_score=5)
    sources.games[1] = replace(GAMES[1], state="final", away_score=4, home_score=1)
    at, phone = utc("2026-06-16T06:00"), Phone()  # 2 PM Manila the next day
    delivery = send_results(job, run_results(job, DAY, at), at, phone)
    assert delivery.key == "results:2026-06-15" and phone.got == [delivery.text]
    blocks = delivery.text.split("\n\n")
    assert blocks[0] == "Results for Mon 15 Jun (US date)"
    assert blocks[1].startswith("1) Yankees to win vs Red Sox at ")
    assert ": WON, +" in blocks[1] and "You placed 100 at 2.10: +110 PHP." in blocks[1]
    assert blocks[2].startswith("Day: 1 won, +") and "Closing prices: 0 of 2 games" in blocks[2]
    assert send_results(job, run_results(job, DAY, at), at, phone).already and len(phone.got) == 1


def test_the_weekly_summary_goes_out_once(made):
    job, _ = made
    phone, at = Phone(), utc("2026-06-22T06:00")
    delivery = send_weekly(job, DAY, at, phone)
    assert delivery.key == "weekly:2026-06-15" and phone.got == [delivery.text]
    assert delivery.text.startswith("Week of Mon 15 to Sun 21 Jun (US dates)\n\nStrong picks: 1 (1 not graded yet).")
    assert "Price checks: 1." in delivery.text
    assert send_weekly(job, DAY, at, phone).already and len(phone.got) == 1
    assert send_weekly(job, DAY - timedelta(days=7), at, phone) is None  # a week without games


# ---------------------------------------------------------------- alerts


def stopped(review: bool = False, drawdown: bool = False, streak: int = 5, bankroll: float = 9_200) -> Ledger:
    risk = Risk(10_000, 0.25, 5)
    risk.review_needed, risk.stopped, risk.streak, risk.bankroll = review, drawdown, streak, bankroll
    return Ledger(risk)


def test_a_stop_rule_alerts_once_each_time_it_fires(make_job):
    job, phone = make_job(FakeSources(GAMES, MARKET)), Phone()
    assert send_stop_alert(job, stopped(), NOW, phone) == []  # no stop rule holds
    [first] = send_stop_alert(job, stopped(review=True), NOW, phone)
    assert first.sent and first.key == "alert:stop:review:0"
    assert phone.got[0].startswith("⛔ PS5: picks are paused after 5 losses in a row.")
    [again] = send_stop_alert(job, stopped(review=True, streak=6), NOW + timedelta(days=1), phone)
    assert again.already and len(phone.got) == 1  # still the same stop: no new alert every afternoon
    with Session(job.dbs.live) as session, session.begin():  # I finish the self-review (/resume reviewed)
        add_event(session, "review_done", NOW + timedelta(days=2))
    [later] = send_stop_alert(job, stopped(review=True), NOW + timedelta(days=9), phone)
    assert later.sent and later.key == "alert:stop:review:1" and len(phone.got) == 2


def test_both_stop_rules_send_their_own_alert(make_job):
    job, phone = make_job(FakeSources(GAMES, MARKET)), Phone()
    both = send_stop_alert(job, stopped(review=True, drawdown=True, bankroll=7_480), NOW, phone)
    assert [d.key for d in both] == ["alert:stop:drawdown:0", "alert:stop:review:0"]
    assert phone.got[0].startswith("⛔ PS5: all picks are paused. The bankroll is 7,480 PHP, 25% below its start")
    assert phone.got[0].endswith("Picks restart only when you send /resume restart")
    assert phone.got[1].endswith("When you're done, send /resume reviewed")


def test_a_replays_stop_alert_is_marked_and_kept_unless_sent(make_job):
    job = make_job(FakeSources(GAMES, MARKET, replay=True))
    [kept] = send_stop_alert(job, stopped(review=True), NOW, None)
    assert not kept.sent and kept.text.startswith(f"{REPLAY_LINE}\n⛔ PS5: picks are paused")


def test_a_failed_job_alerts_once_a_day(make_job):
    job, phone = make_job(FakeSources(GAMES, MARKET)), Phone()
    first = send_failure_alert(job.dbs.live, "update", DAY, "KeyError: 'gamePk'", NOW, phone)
    assert first.sent and first.key == "alert:update-failed:2026-06-15"
    assert phone.got == [first.text] and first.text.startswith("⚠️ PS5 alert: the update job failed for US date Mon")
    assert send_failure_alert(job.dbs.live, "update", DAY, "KeyError: 'gamePk'", NOW + timedelta(hours=1),
                              phone).already
    assert len(phone.got) == 1


# ---------------------------------------------------------------- the go-live gate's verdict


@pytest.fixture
def one_week(project):
    """A 1-week paper test from Mon 15 Jun 2026, with its first day's picks made."""
    config = load_config(project, environ={"PS5_PAPER_TEST_START_DATE": REPLAY_DAY, "PS5_PAPER_TEST_WEEKS": "1"})
    with_static(project)
    write_constant_model(project, config.settings)
    dbs = open_databases(config)
    job = Job(config, project, dbs, Registry.load(project), FakeSources(list(GAMES), dict(MARKET)))
    run_daily(job, DAY, NOW, predict=constant(0.65))
    yield job
    dbs.dispose()


def test_the_gate_verdict_goes_out_once_after_the_last_days_results(one_week, project):
    phone, last, at = Phone(), DAY + timedelta(days=6), utc("2026-06-22T06:00")  # 2 PM Manila after Sun 21 Jun
    assert send_gate(one_week, DAY, NOW, phone) is None  # day 1 of 7: the test isn't over
    delivery = send_gate(one_week, last, at, phone)
    assert delivery.key == "gate:2026-06-15" and phone.got == [delivery.text]
    lines = delivery.text.split("\n")
    assert lines[:2] == ["🏁 PS5: the 1-week paper test is over (Mon 15 Jun to Sun 21 Jun).", "Go-live gate: NOT YET."]
    assert lines[3].startswith("b) My book's prices beat the close: FAIL. None yet. It needs average above 0")
    assert "What now: Work down the stop-and-rethink list in Part C of docs/master-prompt.md" in delivery.text
    assert "A changed model starts a fresh 1-week paper test." in delivery.text
    assert lines[-1] == "The full report: reports/gate_2026-06-22.md"
    assert (project / "reports/gate_2026-06-22.md").exists()
    again = send_gate(one_week, last + timedelta(days=1), at + timedelta(days=1), phone)
    assert again.already and len(phone.got) == 1  # judged and sent once


def test_a_gate_verdict_telegram_missed_is_sent_by_a_later_run(one_week):
    phone, last = Phone(), DAY + timedelta(days=6)
    phone.down = True
    assert not send_gate(one_week, last, utc("2026-06-22T06:00"), phone).sent
    phone.down = False
    later = send_gate(one_week, last + timedelta(days=1), utc("2026-06-23T06:00"), phone)
    sent = phone.got[0].split("\n")
    assert later.sent and sent[0].startswith("(Sent late") and sent[2] == "Go-live gate: NOT YET."  # as first judged


def test_no_gate_verdict_in_a_replay_or_in_live_mode(one_week, project):
    last = DAY + timedelta(days=6)
    replay = Job(one_week.config, project, one_week.dbs, one_week.registry,
                 FakeSources(list(GAMES), dict(MARKET), replay=True))
    assert send_gate(replay, last, utc("2026-06-22T06:00"), Phone()) is None
    live = load_config(project, environ={"PS5_PAPER_TEST_START_DATE": REPLAY_DAY, "PS5_PAPER_TEST_WEEKS": "1",
                                         "PS5_PROJECT_MODE": "live"})
    job = Job(live, project, one_week.dbs, one_week.registry, FakeSources(list(GAMES), dict(MARKET)))
    assert send_gate(job, last, utc("2026-06-22T06:00"), Phone()) is None
