"""Tests for src/pipeline/book_price.py: my book's price judges a pick or price check again."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import manage
from src.db import open_databases
from src.model.registry import Registry
from src.pipeline.book_price import BookPriceError, log_book_price
from src.pipeline.daily import run_daily
from src.pipeline.ledger import add_event, ledger_now
from src.pipeline.sources import Job
from src.pipeline.tables import (
    CANCELLED,
    DROPPED,
    OPEN,
    PICK,
    PRICE_CHECK,
    STILL_GOOD,
    BookPrice,
    Pick,
    PickUpdate,
)
from tests.pipeline_helpers import (
    REPLAY_DAY,
    FakeSources,
    constant,
    replay_world,
    slate_game,
    us_day,
    utc,
    write_constant_model,
)

DAY = us_day(REPLAY_DAY)
AT = utc("2026-06-15T08:00")  # 4 PM Manila, before any first pitch
GAMES = [slate_game("NYA202606150", "2026-06-15T23:05"),
         slate_game("ATL202606150", "2026-06-15T23:20", away=121, home=144)]


@pytest.fixture
def job(project, config):
    """After the 3 PM job: pick 1 is NYA (blended 55.4%, edge 7.5% at 1.94), price check 2 is ATL (63.7%)."""
    write_constant_model(project, config.settings)
    dbs = open_databases(config)
    the_job = Job(config, project, dbs, Registry.load(project),
                  FakeSources(list(GAMES), {"NYA202606150": 0.50, "ATL202606150": 0.62}))
    run_daily(the_job, DAY, utc("2026-06-15T07:00"), predict=constant(0.65))
    yield the_job
    dbs.dispose()


def pick(job, number: int) -> Pick:
    with Session(job.dbs.live) as session:
        return session.scalars(select(Pick).where(Pick.number == number)).one()


def test_a_good_book_price_makes_a_price_check_a_strong_pick(job):
    before = pick(job, 2)
    assert before.kind == PRICE_CHECK and before.stake == 0
    logged = log_book_price(job, DAY, 2, 1.70, AT)
    after = pick(job, 2)
    assert logged.promoted and (after.kind, after.stake, after.state, after.price) == (PICK, 100, OPEN, 1.70)
    assert after.edge == pytest.approx(before.chance * 1.70 - 1) and after.promoted_at == AT
    assert "so it's now a strong pick. Stake 100 PHP" in logged.text
    with Session(job.dbs.live) as session:
        price = session.scalars(select(BookPrice)).one()
        assert (price.pick_id, price.price, price.promoted) == (after.id, 1.70, True)
        assert session.scalars(select(PickUpdate.reason)).all() == ["price"]


def test_a_price_check_below_the_bar_stays_one(job):
    logged = log_book_price(job, DAY, 2, 1.60, AT)
    assert not logged.promoted and pick(job, 2).kind == PRICE_CHECK and "not worth a bet" in logged.text
    assert pick(job, 2).book_price == 1.60  # still logged, for its CLV


def test_a_low_price_drops_a_pick_and_a_better_one_brings_it_back(job):
    logged = log_book_price(job, DAY, 1, 1.80, AT)
    assert logged.state == DROPPED and "don't bet it" in logged.text
    with Session(job.dbs.live) as session:
        assert ledger_now(session, job.settings).bankroll == 10_000
    again = log_book_price(job, DAY, 1, 1.95, utc("2026-06-15T09:00"))
    assert again.state == STILL_GOOD and pick(job, 1).price == 1.95
    with Session(job.dbs.live) as session:
        assert len(session.scalars(select(BookPrice)).all()) == 2


def test_no_promotion_while_paused_or_when_the_day_is_full(job, config):
    with Session(job.dbs.live) as session, session.begin():
        add_event(session, "pause", utc("2026-06-15T07:30"), "exams")
    paused = log_book_price(job, DAY, 2, 1.70, AT)
    assert not paused.promoted and "picks are paused (you paused picks (exams))" in paused.text
    with Session(job.dbs.live) as session, session.begin():
        add_event(session, "resume", utc("2026-06-15T07:40"))
        session.get(Pick, pick(job, 1).id).stake = 550  # with 100 more, 650 PHP would pass the 600 PHP cap
    full = log_book_price(job, DAY, 2, 1.70, utc("2026-06-15T07:50"))
    assert not full.promoted and "would pass 6% of the bankroll" in full.text


def test_the_latest_chance_after_a_starter_change_is_used(job):
    with Session(job.dbs.live) as session, session.begin():  # what the update job does after a new starter
        session.add(PickUpdate(pick_id=pick(job, 1).id, at=utc("2026-06-15T07:30"), reason="starter",
                               state="changed", detail="x", chance=0.50, edge=-0.03))
        session.get(Pick, pick(job, 1).id).state = "changed"
    logged = log_book_price(job, DAY, 1, 2.10, AT)
    assert logged.edge == pytest.approx(0.50 * 2.10 - 1) and logged.min_odds == 2.06
    assert logged.state == STILL_GOOD  # 5% at 2.10: strong again


def test_prices_that_cant_count_are_refused(job):
    with pytest.raises(BookPriceError, match=r"Odds must be decimal, from 1\.01 to 50"):
        log_book_price(job, DAY, 1, 0.9, AT)
    with pytest.raises(BookPriceError, match=r"\+150 looks like American odds: that's 2\.50 in decimal"):
        log_book_price(job, DAY, 1, 150, AT)
    with pytest.raises(BookPriceError, match=r"There's no number 7 for Mon 15 Jun: the numbers are 1 to "):
        log_book_price(job, DAY, 7, 1.9, AT)
    with pytest.raises(BookPriceError, match="has started"):
        log_book_price(job, DAY, 1, 1.9, utc("2026-06-15T23:06"))
    with Session(job.dbs.live) as session, session.begin():
        session.get(Pick, pick(job, 1).id).state = CANCELLED
    with pytest.raises(BookPriceError, match="was cancelled"):
        log_book_price(job, DAY, 1, 1.9, AT)


def test_the_odds_command_on_a_replayed_day(project, config, monkeypatch, capsys):
    replay_world(project, config)
    monkeypatch.setattr(manage, "ROOT", project)
    assert manage.main(["daily", "--date", REPLAY_DAY]) == 0
    capsys.readouterr()
    assert manage.main(["odds", "3", "1.70", "--date", REPLAY_DAY]) == 0
    assert "Pick 3 (Los Angeles Dodgers to win vs San Francisco Giants): at your book's 1.70" in capsys.readouterr().out
    assert manage.main(["odds", "9", "1.70", "--date", REPLAY_DAY]) == 1
    assert "There's no number 9 for " in capsys.readouterr().err
