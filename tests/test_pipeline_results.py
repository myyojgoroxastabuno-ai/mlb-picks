"""Tests for src/pipeline/results.py: grading, closing prices and CLV, box scores and the stop rules."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import manage
from src.data.odds_live import Quote, record_call
from src.data.starters_live import save_slate
from src.data.tables import Game, Player
from src.db import JobRun, ShadowLean, open_databases
from src.model.registry import Registry
from src.pipeline.results import (
    LOSS,
    PUSH,
    VOID,
    WIN,
    parlay_outcome,
    profit_for,
    results_moment,
    run_results,
    side_outcome,
)
from src.pipeline.sources import Job, open_job
from src.pipeline.tables import CANCELLED, DROPPED, PICK, PRICE_CHECK, Alert, BookPrice, Parlay, Pick
from tests.pipeline_helpers import (
    REPLAY_DAY,
    FakeSources,
    FakeWeb,
    replay_world,
    slate_game,
    us_day,
    utc,
    with_static,
)

DAY = us_day(REPLAY_DAY)
SAMPLES = "tests/samples/mlb"


def final(game_id: str, when: str, away: int, home: int, **more):
    return replace(slate_game(game_id, when), state="final", away_score=away, home_score=home, **more)


# ---------------------------------------------------------------- the rules


def test_a_moneyline_side_wins_loses_or_is_void():
    game = final("G", "2026-06-15T23:05", 3, 5)
    assert side_outcome("moneyline", "home", None, game) == WIN
    assert side_outcome("moneyline", "away", None, game) == LOSS
    assert side_outcome("moneyline", "home", None, final("G", "2026-06-15T23:05", 4, 4)) == VOID
    assert side_outcome("moneyline", "home", None, slate_game("G", "2026-06-15T23:05", state="postponed")) == VOID
    assert side_outcome("moneyline", "home", None, slate_game("G", "2026-06-15T23:05", state="cancelled")) == VOID
    assert side_outcome("moneyline", "home", None, slate_game("G", "2026-06-15T23:05", state="suspended")) is None
    assert side_outcome("moneyline", "home", None, slate_game("G", "2026-06-15T23:05", state="live")) is None
    assert side_outcome("moneyline", "home", None, None) is None


def test_a_total_goes_over_under_pushes_or_is_off_when_shortened():
    game = final("G", "2026-06-15T23:05", 3, 5, innings=9)
    assert side_outcome("total", "over", 7.5, game) == WIN and side_outcome("total", "under", 7.5, game) == LOSS
    assert side_outcome("total", "over", 8.0, game) == PUSH
    assert side_outcome("total", "over", 7.5, final("G", "2026-06-15T23:05", 3, 5, innings=6)) == VOID
    assert side_outcome("total", "over", None, game) is None


def test_profits_and_the_parlay():
    assert profit_for(WIN, 100, 2.155) == 115.5 and profit_for(LOSS, 100, 2.155) == -100 and profit_for(VOID, 100,
                                                                                                         2.0) == 0
    assert parlay_outcome([(LOSS, 2.0), (None, 1.9)], 100) == (LOSS, 3.8, -100)  # a lost leg settles it at once
    assert parlay_outcome([(WIN, 2.0), (None, 1.9)], 100) is None
    assert parlay_outcome([(WIN, 2.0), (VOID, 1.9), (WIN, 1.5)], 100) == (WIN, 3.0, 200.0)
    assert parlay_outcome([(VOID, 2.0), (PUSH, 1.9)], 100) == (VOID, 1.0, 0.0)


def test_the_results_moment_is_2_pm_manila_the_next_day(config):
    assert results_moment(DAY, config.settings) == utc("2026-06-16T06:00")


# ---------------------------------------------------------------- a whole past day


def test_a_replayed_day_is_graded_with_its_clv_and_mlb_db_is_untouched(project, config, monkeypatch, capsys):
    replay_world(project, config)
    monkeypatch.setattr(manage, "ROOT", project)
    dbs = open_databases(config)
    with Session(dbs.history) as session:
        games_before = session.scalar(select(func.count()).select_from(Game))
    dbs.dispose()
    for command in ("daily", "closing", "results"):
        assert manage.main([command, "--date", REPLAY_DAY]) == 0
    out = capsys.readouterr().out
    assert manage.main(["results", "--date", REPLAY_DAY]) == 0  # a second run changes nothing
    again = capsys.readouterr().out
    replay = open_databases(config, replay=True)
    history = open_databases(config)
    try:
        with Session(replay.live) as session:
            picks = {p.game_id: p for p in session.scalars(select(Pick))}
            parlay = session.scalars(select(Parlay)).one()
            leans = {x.game_id: x for x in session.scalars(select(ShadowLean))}
            runs = session.scalars(select(JobRun.message).where(JobRun.job == "results")).all()
        with Session(history.history) as session:
            assert session.scalar(select(func.count()).select_from(Game)) == games_before
    finally:
        replay.dispose()
        history.dispose()
    atl, nya, lan = picks["ATL202606150"], picks["NYA202606150"], picks["LAN202606150"]
    assert (atl.outcome, atl.profit) == (LOSS, -100.0) and (nya.outcome, nya.profit) == (WIN, 94.0)
    assert lan.kind == PRICE_CHECK and lan.outcome is None  # a price check is never graded
    assert atl.close_chance == pytest.approx(0.47, abs=1e-4)
    assert atl.clv == pytest.approx(atl.price * 0.47 - 1, abs=1e-4)
    assert nya.clv == pytest.approx(1.94 * 0.53 - 1, abs=1e-4)
    assert lan.clv == pytest.approx(lan.price * 0.60 - 1, abs=1e-4)
    assert (parlay.outcome, parlay.profit) == (LOSS, -100.0)
    assert {gid: round(x.clv, 3) for gid, x in leans.items()} == {"NYA202606150": 0.03, "ATL202606150": 0.02,
                                                                  "LAN202606150": -0.02}
    assert "Bankroll: 9,894 PHP (start 10,000); losses in a row: 1" in out
    assert "Shadow leans: 3 of 3 have a closing price, average CLV +1.00 points" in out
    assert "Closing prices: 4 of 4 games" in out  # the postponed game doesn't count
    assert again.split("checked")[1] == out.split("checked")[1] and runs[1].startswith("2026-06-15: graded 0 picks")


# ---------------------------------------------------------------- live grading, with fake sources


@pytest.fixture
def live_job(project, config, monkeypatch):
    import src.pipeline.results as results

    # The fake sources have no MLB client: adding box scores has its own test below.
    monkeypatch.setattr(results, "add_box_scores", lambda job, until, now, graded: None)
    dbs = open_databases(config)

    def make(games, closes=None):
        sources = FakeSources(games, {})
        with Session(dbs.live) as session, session.begin():
            save_slate(session, [replace(g, state="scheduled", away_score=None, home_score=None) for g in games],
                       utc("2026-06-15T07:00"))
            for game_id, (chance, taken) in (closes or {}).items():
                record_call(session, us_date=DAY, kind="closing", taken_at=utc(taken), source="odds_api",
                            quotes=[Quote(game_id, "moneyline", None, round(1 / chance, 3),
                                          round(1 / (1 - chance), 3), chance, 3)])
        return Job(config, project, dbs, Registry.load(project), sources)

    yield make
    dbs.dispose()


def add_pick(job, game_id: str, number: int = 1, side: str = "home", kind: str = PICK, state: str = "open",
             price: float = 1.94, day: date = DAY, first_pitch: str = "2026-06-15T23:05") -> int:
    with Session(job.dbs.live) as session, session.begin():
        pick = Pick(us_date=day, number=number, kind=kind, game_id=game_id, market="moneyline", side=side, label="x",
                    model_version="v", model_chance=0.6, market_chance=0.5, chance=0.55, reference_price=2.0,
                    worse_by=0.03, price=price, edge=0.067, min_odds=1.88, stake=100 if kind == PICK else 0,
                    first_pitch_utc=utc(first_pitch), state=state, made_at=utc("2026-06-15T07:00"))
        session.add(pick)
        session.flush()
        return pick.id


def test_live_picks_are_graded_once_their_games_end(live_job):
    games = [final("NYA202606150", "2026-06-15T23:05", 3, 5), slate_game("ATL202606150", "2026-06-15T23:20",
                                                                         state="live")]
    job = live_job(games, {"NYA202606150": (0.55, "2026-06-15T23:00")})
    first = add_pick(job, "NYA202606150")
    second = add_pick(job, "ATL202606150", number=2)
    result = run_results(job, DAY, utc("2026-06-16T00:00"))
    with Session(job.dbs.live) as session:
        nya, atl = session.get(Pick, first), session.get(Pick, second)
        assert (nya.outcome, nya.profit, nya.close_chance) == (WIN, 94.0, pytest.approx(0.55))
        assert atl.outcome is None and atl.close_chance is None  # still going, and no closing price for it
    assert result.ledger.bankroll == 10_094 and "waiting for its game" in result.text


def test_a_cancelled_pick_is_void_and_a_dropped_one_is_never_graded(live_job):
    job = live_job([final("NYA202606150", "2026-06-15T23:05", 3, 5), final("ATL202606150", "2026-06-15T23:20", 1, 0)])
    cancelled = add_pick(job, "NYA202606150", state=CANCELLED)
    dropped = add_pick(job, "ATL202606150", number=2, state=DROPPED)
    run_results(job, DAY, utc("2026-06-16T06:00"))
    with Session(job.dbs.live) as session:
        assert (session.get(Pick, cancelled).outcome, session.get(Pick, cancelled).profit) == (VOID, 0.0)
        assert session.get(Pick, dropped).outcome is None


def test_a_parlay_with_a_dropped_leg_stands_on_the_other(live_job):
    job = live_job([final("NYA202606150", "2026-06-15T23:05", 3, 5), final("ATL202606150", "2026-06-15T23:20", 1, 0)])
    one = add_pick(job, "NYA202606150", price=1.9)
    two = add_pick(job, "ATL202606150", number=2, state=DROPPED)
    with Session(job.dbs.live) as session, session.begin():
        session.add(Parlay(us_date=DAY, legs=json.dumps([one, two]), price=3.8, chance=0.3, edge=0.1, stake=100,
                           made_at=utc("2026-06-15T07:00")))
    run_results(job, DAY, utc("2026-06-16T06:00"))
    with Session(job.dbs.live) as session:
        parlay = session.scalars(select(Parlay)).one()
    assert (parlay.outcome, parlay.profit) == (WIN, 90.0)


def test_my_book_prices_get_their_clv_and_a_late_closing_quote_is_ignored(live_job):
    job = live_job([final("NYA202606150", "2026-06-15T23:05", 3, 5), final("ATL202606150", "2026-06-15T23:20", 1, 0)],
                   {"NYA202606150": (0.55, "2026-06-15T23:00"), "ATL202606150": (0.40, "2026-06-15T23:30")})
    pick_id = add_pick(job, "NYA202606150", price=2.05)
    late = add_pick(job, "ATL202606150", number=2)
    with Session(job.dbs.live) as session, session.begin():
        session.add(BookPrice(pick_id=pick_id, us_date=DAY, game_id="NYA202606150", market="moneyline", side="home",
                              price=2.05, logged_at=utc("2026-06-15T08:00"), edge=0.12))
    run_results(job, DAY, utc("2026-06-16T06:00"))
    with Session(job.dbs.live) as session:
        price = session.scalars(select(BookPrice)).one()
        assert price.close_chance == pytest.approx(0.55) and price.clv == pytest.approx(2.05 * 0.55 - 1)
        assert session.get(Pick, late).close_chance is None  # the quote came after first pitch


def test_five_losses_in_a_row_pause_picks_and_say_so_once(live_job):
    games = [final(f"NYA20260615{n}", "2026-06-15T23:05", 5, 3) for n in range(5)]
    job = live_job(games)
    for n in range(5):
        add_pick(job, f"NYA20260615{n}", number=n + 1)
    result = run_results(job, DAY, utc("2026-06-16T06:00"))
    run_results(job, DAY, utc("2026-06-16T07:00"))
    assert "5 losses in a row" in result.ledger.paused and "Picks are paused" in result.text
    with Session(job.dbs.live) as session:
        assert session.scalar(select(func.count()).select_from(Alert)) == 1


# ---------------------------------------------------------------- box scores into data/mlb.db


def test_finished_games_go_into_mlb_db_once(project, config):
    import src.pipeline.results as results
    from tests.helpers import REPO

    with_static(project)
    replies = {name: json.loads((REPO / SAMPLES / f"{name}.json").read_text(encoding="utf-8"))
               for name in ("schedule_2021", "boxscore_634001", "linescore_634001", "people")}
    web = FakeWeb({"/game/634001/boxscore": replies["boxscore_634001"],
                   "/game/634001/linescore": replies["linescore_634001"], "/people": replies["people"],
                   "/schedule": replies["schedule_2021"]})
    job = open_job(config, project, replay=False, transport=web)
    try:
        graded = results.Graded()
        results.add_box_scores(job, date(2021, 4, 1), utc("2021-04-02T06:00"), graded)
        assert graded.added == ["NYA202104010"] and graded.notes == []
        with Session(job.dbs.history) as session:
            game = session.get(Game, "NYA202104010")
            assert (game.source, game.away_runs, game.home_runs, game.neutral_site) == ("mlb", 3, 5, False)
            assert session.scalar(select(func.count()).select_from(Player)) > 0
        again = results.Graded()
        results.add_box_scores(job, date(2021, 4, 1), utc("2021-04-02T07:00"), again)
        assert again.added == []
    finally:
        job.dbs.dispose()
