"""Tests for src/pipeline/ledger.py: the bankroll and stop rules, worked out again from the settled bets."""

from __future__ import annotations

import json
from datetime import date

import pytest
from sqlalchemy.orm import Session

from src.db import open_databases
from src.pipeline.ledger import add_event, ledger_now, settled_bets
from src.pipeline.tables import PICK, PRICE_CHECK, Parlay, Pick
from tests.pipeline_helpers import utc


@pytest.fixture
def live(config):
    dbs = open_databases(config)
    yield dbs.live
    dbs.dispose()


def pick(day: int, outcome: str | None, profit: float | None, kind: str = PICK, hour: int = 23) -> Pick:
    return Pick(us_date=date(2027, 4, day), number=1, kind=kind, game_id=f"NYA202704{day:02d}{hour % 10}",
                market="moneyline", side="home", label="x", model_version="v", model_chance=0.6, market_chance=0.5,
                chance=0.55, reference_price=2.0, worse_by=0.03, price=1.94, edge=0.07, min_odds=1.9, stake=100,
                made_at=utc(f"2027-04-{day:02d}T07:00"), first_pitch_utc=utc(f"2027-04-{day:02d}T{hour:02d}:05"),
                outcome=outcome, profit=profit)


def test_only_graded_strong_picks_and_parlays_count(live):
    with Session(live) as session, session.begin():
        session.add_all([pick(1, "win", 94.0), pick(2, None, None), pick(3, "loss", -100.0, kind=PRICE_CHECK)])
        session.add(Parlay(us_date=date(2027, 4, 1), legs=json.dumps([1]), price=3.5, chance=0.3, edge=0.05,
                           stake=100, made_at=utc("2027-04-01T07:00"), outcome="loss", profit=-100.0))
    with Session(live) as session:
        bets = settled_bets(session)
        ledger = ledger_now(session, _settings())
    assert sorted(b.kind for b in bets) == ["parlay", "single"]
    assert ledger.bankroll == pytest.approx(10_000 + 94 - 100)
    assert ledger.paused is None


def _settings():
    from src.config import load_config
    from tests.conftest import REPO

    return load_config(REPO, environ={}).settings


def test_five_losses_pause_until_the_review_and_the_review_starts_the_streak_again(live):
    with Session(live) as session, session.begin():
        session.add_all([pick(day, "loss", -100.0) for day in range(1, 6)])
    with Session(live) as session:
        assert "5 losses in a row" in ledger_now(session, _settings()).paused
    with Session(live) as session, session.begin():
        add_event(session, "review_done", utc("2027-04-06T03:00"), "looked at all five")
    with Session(live) as session:
        ledger = ledger_now(session, _settings())
        before = ledger_now(session, _settings(), until=utc("2027-04-06T02:00"))
    assert ledger.paused is None and ledger.risk.streak == 0
    assert before.paused is not None  # the review didn't exist yet at that moment


def test_stop_one_holds_until_a_restart(live):
    with Session(live) as session, session.begin():
        session.add(pick(1, "loss", -2_500.0))
    with Session(live) as session:
        assert "25% below its start" in ledger_now(session, _settings()).paused
    with Session(live) as session, session.begin():
        add_event(session, "restart", utc("2027-04-02T03:00"))
    with Session(live) as session:
        assert ledger_now(session, _settings()).paused is None


def test_a_pause_lasts_until_resume(live):
    with Session(live) as session, session.begin():
        add_event(session, "pause", utc("2027-04-02T03:00"), "exams")
    with Session(live) as session:
        state = ledger_now(session, _settings()).state({"total": "weather"})
    assert state.paused == "you paused picks (exams)" and state.blocked == {"total": "weather"}
    with Session(live) as session, session.begin():
        add_event(session, "resume", utc("2027-04-03T03:00"))
    with Session(live) as session:
        assert ledger_now(session, _settings()).paused is None
    with Session(live) as session, pytest.raises(ValueError, match="one of"):
        add_event(session, "nap", utc("2027-04-03T03:00"))
