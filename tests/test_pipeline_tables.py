"""Tests for src/pipeline/tables.py: the live tables keep one row per thing, so a repeat run can't duplicate."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.db import open_databases
from src.pipeline.tables import OPEN, PICK, STATES, ClosingWave, DayRun, Pick
from tests.pipeline_helpers import utc

DAY = date(2027, 4, 1)


@pytest.fixture
def live(config):
    dbs = open_databases(config)
    yield dbs.live
    dbs.dispose()


def a_pick(kind: str = PICK) -> Pick:
    return Pick(us_date=DAY, number=1, kind=kind, game_id="NYA202704010", market="moneyline", side="home", label="x",
                model_version="v", model_chance=0.6, market_chance=0.5, chance=0.55, reference_price=2.0,
                worse_by=0.03, price=1.94, edge=0.067, min_odds=1.88, stake=100, made_at=utc("2027-04-01T07:00"))


def test_one_row_per_side_of_a_game_a_day(live):
    with Session(live) as session, session.begin():
        session.add(a_pick())
    with pytest.raises(IntegrityError), Session(live) as session, session.begin():
        session.add(a_pick("price_check"))


def test_one_daily_run_a_date_and_one_wave_per_number(live):
    with Session(live) as session, session.begin():
        session.add(DayRun(us_date=DAY, made_at=utc("2027-04-01T07:00"), status="no_picks", on_time=True))
        session.add(ClosingWave(us_date=DAY, number=1, due_at=utc("2027-04-01T23:00"),
                                first_pitch_utc=utc("2027-04-01T23:05"), last_pitch_utc=utc("2027-04-01T23:10"),
                                games="[]", status="planned"))
    with pytest.raises(IntegrityError), Session(live) as session, session.begin():
        session.add(DayRun(us_date=DAY, made_at=utc("2027-04-01T07:05"), status="no_picks", on_time=True))
    with pytest.raises(IntegrityError), Session(live) as session, session.begin():
        session.add(ClosingWave(us_date=DAY, number=1, due_at=utc("2027-04-01T23:00"),
                                first_pitch_utc=utc("2027-04-01T23:05"), last_pitch_utc=utc("2027-04-01T23:10"),
                                games="[]", status="planned"))


def test_a_new_pick_is_open_until_something_changes(live):
    with Session(live) as session, session.begin():
        session.add(a_pick())
    with Session(live) as session:
        saved = session.scalars(select(Pick)).one()
        assert saved.state == OPEN and saved.state in STATES and saved.outcome is None
