"""Tests for src/data/odds_live.py: live odds and the monthly credit budget, with The Odds API faked."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.data.fetch import Fetcher
from src.data.odds_live import (
    Budget,
    OddsLive,
    Quote,
    call_cost,
    latest_remaining,
    load_budget,
    match_events,
    month_spent,
    read_events,
    record_call,
    stored_quotes,
    take_snapshot,
)
from src.data.starters_live import SlateGame
from src.data.teams import TeamNames
from src.db import open_databases
from src.pipeline.tables import OddsCall
from tests.helpers import REPO
from tests.pipeline_helpers import FakeWeb, odds_event, utc

DAY = date(2026, 6, 15)
NAMES = TeamNames.load(REPO)
KEY = "fake-odds-api-key-for-tests"


def game(game_id: str, away: int, home: int, when: str, number: int = 0) -> SlateGame:
    return SlateGame(game_id, 1, 2026, DAY, number, "R", away, home, 1, False, utc(when), False, "night", 9,
                     "scheduled", "Scheduled", 501, 502)


YANKEES = game("NYA202606150", 111, 147, "2026-06-15T23:05")
BRAVES = game("ATL202606150", 121, 144, "2026-06-15T23:20")


def test_the_moneyline_quote_is_the_median_book_with_its_margin_taken_out():
    event = odds_event("e1", "Boston Red Sox", "New York Yankees", "2026-06-15T23:05:00Z", {
        "pinnacle": {"h2h": (2.10, 1.80)}, "draftkings": {"h2h": (2.05, 1.77)}, "fanduel": {"h2h": (2.15, 1.74)},
        "bovada": {"h2h": (99.0, 1.70)},  # a price no bookmaker could offer: that book is left out
    })
    reading = read_events([event], [YANKEES], NAMES)
    (ml,) = [q for q in reading.quotes if q.market == "moneyline"]
    assert ml.books == 3 and ml.home_price == 1.77 and ml.away_price == 2.10
    assert (ml.pinnacle_home, ml.pinnacle_away) == (1.80, 2.10)
    chances = sorted([(1 / h) / (1 / h + 1 / a) for h, a in ((1.80, 2.10), (1.77, 2.05), (1.74, 2.15))])
    assert ml.home_chance == pytest.approx(chances[1])
    assert ml.chance("away") == pytest.approx(1 - chances[1]) and ml.price("home") == 1.77
    assert reading.events == {"NYA202606150": "e1"}


def test_a_game_the_odds_api_lists_the_other_way_round_reads_in_our_terms():
    event = odds_event("e2", "New York Yankees", "Boston Red Sox", "2026-06-15T23:05:00Z",
                       {"pinnacle": {"h2h": (1.80, 2.10)}})  # The Odds API calls Boston home
    (ml,) = read_events([event], [YANKEES], NAMES).quotes
    assert (ml.home_price, ml.away_price) == (1.80, 2.10)  # still the Yankees' price as our home team


def test_the_total_uses_the_line_most_books_offer():
    event = odds_event("e3", "Boston Red Sox", "New York Yankees", "2026-06-15T23:05:00Z", {
        "pinnacle": {"totals": (8.5, 1.95, 1.90)}, "draftkings": {"totals": (8.5, 1.91, 1.91)},
        "fanduel": {"totals": (9.0, 1.80, 2.02)},
    })
    (total,) = read_events([event], [YANKEES], NAMES).quotes
    assert total.market == "total" and total.line == 8.5 and total.books == 2
    assert total.pinnacle_home == 1.95 and total.home_price == pytest.approx((1.95 + 1.91) / 2)


def test_doubleheaders_pair_in_start_order_and_strangers_are_noted():
    first = game("NYA202606151", 111, 147, "2026-06-15T17:05", number=1)
    second = game("NYA202606152", 111, 147, "2026-06-15T21:05", number=2)
    events = [odds_event("late", "Boston Red Sox", "New York Yankees", "2026-06-15T21:10:00Z", {}),
              odds_event("early", "Boston Red Sox", "New York Yankees", "2026-06-15T17:05:00Z", {}),
              odds_event("x", "Nowhere Nine", "New York Yankees", "2026-06-15T17:05:00Z", {}),
              odds_event("far", "New York Mets", "Atlanta Braves", "2026-06-16T17:20:00Z", {})]
    pairs, notes = match_events(events, [first, second, BRAVES], NAMES)
    assert {e["id"]: g.game_id for e, g in pairs} == {"early": "NYA202606151", "late": "NYA202606152"}
    assert any("unknown team" in n for n in notes) and any("similar time" in n for n in notes)


def test_games_already_under_way_are_left_out():
    event = odds_event("e1", "Boston Red Sox", "New York Yankees", "2026-06-15T23:05:00Z",
                       {"pinnacle": {"h2h": (2.10, 1.80)}})
    reading = read_events([event], [YANKEES], NAMES, not_started_by=utc("2026-06-15T23:06"))
    assert reading.quotes == [] and "under way" in reading.notes[0]


def test_a_call_costs_markets_times_regions():
    assert call_cost(2, 10) == 2 and call_cost(1, 10) == 1 and call_cost(2, 11) == 4


def budget(spent: int, remaining: int | None = None) -> Budget:
    return Budget(monthly=400, spent=spent, plan_remaining=remaining, daily_need=10)


def test_the_counter_refuses_a_call_that_would_pass_the_budget_or_the_plan():
    assert budget(398).refuse(2, DAY, essential=True) is None
    assert "budget of 400" in budget(399).refuse(2, DAY, essential=True)
    assert "only 1 credits left" in budget(10, remaining=1).refuse(2, DAY, essential=True)


def test_calls_that_arent_essential_leave_credits_for_the_rest_of_the_month():
    june_15 = date(2026, 6, 15)  # 15 days left after today: 150 credits kept for them
    assert budget(240).refuse(2, june_15, essential=False) is None
    assert "kept for the closing prices" in budget(249).refuse(2, june_15, essential=False)
    assert budget(249).refuse(2, june_15, essential=True) is None
    assert "kept" in budget(240).refuse(2, june_15, essential=False, later_today=10)


def test_a_fake_31_day_month_stays_under_400_credits_and_never_loses_an_essential_call():
    spent, refused_essential, rechecks = 0, 0, 0
    for n in range(31):
        today = date(2027, 7, 1) + timedelta(days=n)
        calls = [("3pm", True), ("wave", True), ("wave", False), ("wave", True), ("wave", False)]
        calls += [("recheck", False)] * 3  # a busy day: three picks whose starters changed
        for i, (kind, essential) in enumerate(calls):
            later = 2 * sum(1 for k, e in calls[i + 1:] if e)
            why = Budget(400, spent, 500 - spent, 10).refuse(2, today, essential, later)
            if why is None:
                spent += 2
                rechecks += kind == "recheck"
            elif essential:
                refused_essential += 1
    assert spent <= 400 and refused_essential == 0
    assert rechecks > 0  # spare credits still go to re-checks


@pytest.fixture
def dbs(config):
    databases = open_databases(config)
    yield databases
    databases.dispose()


def client(config, web: FakeWeb) -> OddsLive:
    return OddsLive.from_config(config, Fetcher(config.path("data/raw"), transport=web, sleep=lambda _: None))


def headers(cost: int, used: int, left: int) -> dict[str, str]:
    return {"x-requests-last": str(cost), "x-requests-used": str(used), "x-requests-remaining": str(left)}


def test_a_slate_snapshot_is_asked_for_politely_and_stored_with_its_cost(config, dbs):
    event = odds_event("e1", "Boston Red Sox", "New York Yankees", "2026-06-15T23:05:00Z",
                       {"pinnacle": {"h2h": (2.10, 1.80), "totals": (8.5, 1.95, 1.90)}})
    web = FakeWeb({"/sports/baseball_mlb/odds": [event], "/sports": []},
                  {"/sports/baseball_mlb/odds": headers(2, 102, 398), "/sports": headers(0, 100, 400)})
    api = client(config, web)
    with Session(dbs.live) as session, session.begin():
        taken = take_snapshot(session, api, config.settings, NAMES, kind="3pm", us_date=DAY,
                              now=utc("2026-06-15T07:00"), games=[YANKEES, BRAVES], start=utc("2026-06-15T07:00"),
                              end=utc("2026-06-16T07:00"))
    assert taken.refused is None and taken.reading.games == 1
    (params,) = web.asked("/sports/baseball_mlb/odds")
    assert params["markets"] == "h2h,totals" and params["bookmakers"].startswith("pinnacle,")
    assert len(params["bookmakers"].split(",")) == 10 and params["oddsFormat"] == "decimal"
    assert params["commenceTimeFrom"] == "2026-06-15T07:00:00Z" and params["commenceTimeTo"] == "2026-06-16T07:00:00Z"
    assert [u for u, _ in web.calls if u.endswith("/sports")] != []  # the free counter call came first
    with Session(dbs.live) as session:
        call = session.scalars(select(OddsCall)).one()
        assert (call.cost, call.used, call.remaining, call.games) == (2, 102, 398, 1)
        assert {q.market for q in stored_quotes(session, call.id)} == {"moneyline", "total"}
        assert month_spent(session, DAY) == 2 and latest_remaining(session) == 398
    saved = config.path("data/raw") / call.file
    assert saved.exists() and KEY not in saved.read_text(encoding="utf-8") and KEY not in call.file


def test_the_counter_stops_a_call_before_it_is_sent(config, dbs):
    web = FakeWeb({"/odds": []}, {"/odds": headers(2, 400, 100)})
    with Session(dbs.live) as session, session.begin():
        record_call(session, us_date=DAY, kind="3pm", taken_at=utc("2026-06-14T07:00"), source="odds_api",
                    quotes=[], counters=None, note="earlier calls")
        session.scalars(select(OddsCall)).one().cost = 399
        session.scalars(select(OddsCall)).one().remaining = 101
    with Session(dbs.live) as session, session.begin():
        taken = take_snapshot(session, client(config, web), config.settings, NAMES, kind="closing", us_date=DAY,
                              now=utc("2026-06-15T23:00"), games=[YANKEES], start=utc("2026-06-15T23:00"),
                              end=utc("2026-06-15T23:10"), wave=1)
    assert taken.call is None and "budget of 400" in taken.refused
    assert web.calls == []  # nothing was sent


def test_a_new_month_starts_counting_again(config, dbs):
    with Session(dbs.live) as session, session.begin():
        call = record_call(session, us_date=date(2026, 5, 31), kind="3pm", taken_at=utc("2026-05-31T07:00"),
                           source="odds_api", quotes=[Quote("NYA202605310", "moneyline", None, 1.9, 1.9, 0.5, 1)])
        call.cost = 300
    with Session(dbs.live) as session:
        assert month_spent(session, date(2026, 5, 31)) == 300
        assert month_spent(session, DAY) == 0
        assert load_budget(session, config.settings, DAY).daily_need == 10


def test_a_recheck_asks_for_one_game(config, dbs):
    event = odds_event("e1", "Boston Red Sox", "New York Yankees", "2026-06-15T23:05:00Z",
                       {"pinnacle": {"h2h": (2.20, 1.72)}})
    web = FakeWeb({"/events/e1/odds": event, "/sports": []},
                  {"/events/e1/odds": headers(2, 12, 488), "/sports": headers(0, 10, 490)})
    with Session(dbs.live) as session, session.begin():
        taken = take_snapshot(session, client(config, web), config.settings, NAMES, kind="recheck", us_date=DAY,
                              now=utc("2026-06-15T15:00"), games=[YANKEES], event_id="e1", essential=False)
        assert taken.call.event_id == "e1" and taken.call.cost == 2
    assert taken.reading.quotes[0].home_price == 1.72
    gone = FakeWeb({"/events/e9/odds": {"message": "Event not found"}, "/sports": []})
    with Session(dbs.live) as session, session.begin():
        taken = take_snapshot(session, client(config, gone), config.settings, NAMES, kind="recheck", us_date=DAY,
                              now=utc("2026-06-15T15:05"), games=[YANKEES], event_id="e9", essential=False)
    assert taken.reading.quotes == []
