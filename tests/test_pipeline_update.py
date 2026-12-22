"""Tests for src/pipeline/update.py: starter changes and postponements after the 3 PM picks."""

from __future__ import annotations

from dataclasses import replace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import manage
from src.db import open_databases
from src.model.registry import Registry
from src.pipeline.daily import run_daily
from src.pipeline.results import run_results
from src.pipeline.sources import Job
from src.pipeline.tables import CANCELLED, CHANGED, PICK, STILL_GOOD, OddsCall, Pick, PickUpdate
from src.pipeline.update import render_update, run_update, update_moment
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
GAMES = [slate_game("NYA202606150", "2026-06-15T23:05"),
         slate_game("ATL202606150", "2026-06-15T23:20", away=121, home=144)]
MARKET = {"NYA202606150": 0.50, "ATL202606150": 0.62}


@pytest.fixture
def made(project, config):
    """A live day after the 3 PM job: NYA is a strong pick (edge 7.5%) and ATL a price check."""
    write_constant_model(project, config.settings)
    dbs = open_databases(config)
    sources = FakeSources(list(GAMES), dict(MARKET))
    job = Job(config, project, dbs, Registry.load(project), sources)
    run_daily(job, DAY, utc("2026-06-15T07:00"), predict=constant(0.65))
    yield job, sources
    dbs.dispose()


def picks(job) -> dict[str, Pick]:
    with Session(job.dbs.live) as session:
        return {p.game_id: p for p in session.scalars(select(Pick))}


def test_nothing_changed_means_no_update(made):
    job, _ = made
    result = run_update(job, DAY, utc("2026-06-15T13:00"))
    assert result.updates == [] and result.changes == 0
    assert "No change to any pick." in render_update(result, utc("2026-06-15T13:00"), replay=False)


def test_a_postponed_game_cancels_its_pick_and_the_pick_is_void(made, monkeypatch):
    import src.pipeline.results as results

    job, sources = made
    sources.games[0] = replace(GAMES[0], state="postponed", status="Postponed")
    result = run_update(job, DAY, utc("2026-06-15T13:00"))
    assert [(u.number, u.state) for u in result.updates] == [(1, CANCELLED)]
    assert "postponed" in result.updates[0].detail
    assert run_update(job, DAY, utc("2026-06-15T14:00")).updates == []  # told once
    monkeypatch.setattr(results, "add_box_scores", lambda job, until, now, graded: None)
    run_results(job, DAY, utc("2026-06-16T06:00"))
    nya = picks(job)["NYA202606150"]
    assert (nya.state, nya.outcome, nya.profit) == (CANCELLED, "void", 0.0)
    with Session(job.dbs.live) as session:
        assert session.scalars(select(PickUpdate.reason)).all() == ["postponed"]


def test_a_new_starter_re_runs_the_game_with_fresh_odds(made):
    job, sources = made
    sources.games[0] = replace(GAMES[0], home_probable_id=503, home_probable_name="New Guy")
    result = run_update(job, DAY, utc("2026-06-15T13:00"), predict=constant(0.70))
    assert [(u.number, u.state) for u in result.updates] == [(1, STILL_GOOD)]
    assert result.updates[0].detail.startswith("home starter: 502 → New Guy. Model 65% → 70%")
    assert "Model 65% → 70%" in result.updates[0].detail and "fresh odds" in result.updates[0].detail
    assert sources.odds_calls[-1] == "recheck" and sources.odds_args[-1]["essential"] is False
    assert sources.odds_args[-1]["games"] == ["NYA202606150"]
    with Session(job.dbs.live) as session:
        update = session.scalars(select(PickUpdate)).one()
        assert update.state == STILL_GOOD and update.edge > 0.03


def test_a_new_starter_can_end_a_picks_edge(made):
    job, sources = made
    sources.games[0] = replace(GAMES[0], away_probable_id=599)
    result = run_update(job, DAY, utc("2026-06-15T13:00"), predict=constant(0.50))
    assert [(u.number, u.state) for u in result.updates] == [(1, CHANGED)]
    assert "no longer strong" in result.updates[0].detail
    nya = picks(job)["NYA202606150"]
    assert nya.state == CHANGED and nya.kind == PICK  # still graded as a bet: it was made at 3 PM


def test_with_no_fresh_odds_the_3_pm_market_judges_it(made):
    job, sources = made
    sources.refuse = "the budget says no"
    sources.games[1] = replace(GAMES[1], home_probable_id=603)
    result = run_update(job, DAY, utc("2026-06-15T13:00"), predict=constant(0.65))
    assert [(u.number, u.state) for u in result.updates] == [(2, CHANGED)]  # the price check still isn't worth it
    assert "the 3 PM market (the budget says no)" in result.updates[0].detail
    with Session(job.dbs.live) as session:
        assert [c.kind for c in session.scalars(select(OddsCall))] == ["3pm"]


def test_a_starter_now_tbd_marks_the_pick_changed(made):
    job, sources = made
    sources.games[0] = replace(GAMES[0], home_probable_id=None, home_probable_name=None)
    result = run_update(job, DAY, utc("2026-06-15T13:00"), predict=constant(0.70))
    assert [(u.number, u.state) for u in result.updates] == [(1, CHANGED)]
    assert "TBD" in result.updates[0].detail


def test_a_change_after_first_pitch_or_a_new_time(made):
    job, sources = made
    sources.games[0] = replace(GAMES[0], home_probable_id=503)
    late = run_update(job, DAY, utc("2026-06-15T23:30"), predict=constant(0.70))
    assert late.updates == [] and "after first pitch" in late.notes[0]
    sources.games[1] = replace(GAMES[1], first_pitch_utc=utc("2026-06-16T00:20"))
    moved = run_update(job, DAY, utc("2026-06-15T23:31"))
    assert [(u.number, u.detail) for u in moved.updates] == [(2, "first pitch moved to 8:20 AM Tue 16 Jun (Manila)")]


def test_each_update_carries_what_its_message_needs(made):
    job, sources = made
    sources.games[0] = replace(GAMES[0], home_probable_id=503, home_probable_name="New Guy")
    [update] = run_update(job, DAY, utc("2026-06-15T13:00"), predict=constant(0.70)).updates
    assert (update.kind, update.game_id, update.starters) == ("starter", "NYA202606150", [("home", 502, "New Guy")])
    assert update.model_chance == pytest.approx(0.70) and update.edge > 0.03 and update.min_odds < update.price
    with Session(job.dbs.live) as session:
        assert update.update_id == session.scalars(select(PickUpdate.id)).one()
        assert update.pick_id == session.scalars(select(Pick.id).where(Pick.number == 1)).one()


def test_a_suspended_game_is_told_once_and_keeps_its_pick(made):
    job, sources = made
    sources.games[0] = replace(GAMES[0], state="suspended", status="Suspended: Rain")
    result = run_update(job, DAY, utc("2026-06-15T13:00"))
    assert [(u.number, u.kind, u.state) for u in result.updates] == [(1, "suspended", "open")]
    assert run_update(job, DAY, utc("2026-06-15T14:00")).updates == []
    assert picks(job)["NYA202606150"].state == "open"
    with Session(job.dbs.live) as session:
        assert session.scalars(select(PickUpdate.reason)).all() == ["suspended"]


def test_a_replayed_update_shows_the_days_postponements(project, config, monkeypatch, capsys):
    replay_world(project, config)
    monkeypatch.setattr(manage, "ROOT", project)
    assert manage.main(["daily", "--date", REPLAY_DAY]) == 0
    assert manage.main(["update", "--date", REPLAY_DAY]) == 0
    out = capsys.readouterr().out
    assert "Replay update for US date Mon 15 Jun 2026, checked 10:00 AM Tue 16 Jun Manila" in out
    assert "MLB's listing changed 1 time, but no pick is affected." in out  # Texas at Houston, postponed
    assert update_moment(DAY, config.settings) == utc("2026-06-16T02:00")
