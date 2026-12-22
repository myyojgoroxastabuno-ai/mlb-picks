"""Tests for src/pipeline/closing.py: closing odds in up to 4 waves, each 5 minutes before its first game."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import manage
from src.data.starters_live import save_slate
from src.db import ShadowLean, open_databases
from src.model.registry import Registry
from src.pipeline.closing import (
    Closing,
    WaveGame,
    closing_window,
    first_pitches,
    outside_window,
    plan_waves,
    render_closing,
    run_closing,
)
from src.pipeline.sources import Job
from src.pipeline.tables import ClosingWave, OddsCall, OddsQuote
from tests.pipeline_helpers import REPLAY_DAY, FakeSources, replay_world, slate_game, us_day, utc

DAY = us_day(REPLAY_DAY)


def wave_game(game_id: str, when: str, essential: bool = False) -> WaveGame:
    return WaveGame(slate_game(game_id, when), utc(when), essential)


def ids(waves) -> list[list[str]]:
    return [w.game_ids() for w in waves]


def test_games_are_grouped_into_at_most_four_waves_by_start_time():
    games = [wave_game("A", "2026-06-15T17:05"), wave_game("B", "2026-06-15T17:10"),
             wave_game("C", "2026-06-15T20:05"), wave_game("D", "2026-06-15T23:05"), wave_game("E", "2026-06-15T23:05"),
             wave_game("F", "2026-06-15T23:40"), wave_game("G", "2026-06-16T02:10"), wave_game("H", "2026-06-16T02:40")]
    assert ids(plan_waves(games, 4)) == [["A", "B"], ["C"], ["D", "E", "F"], ["G", "H"]]
    assert ids(plan_waves(games, 8)) == [["A"], ["B"], ["C"], ["D", "E"], ["F"], ["G"], ["H"]]  # same start, one wave
    assert ids(plan_waves(games, 1)) == [["A", "B", "C", "D", "E", "F", "G", "H"]]
    assert plan_waves(games, 0) == [] and plan_waves([], 4) == []
    wave = plan_waves(games, 4)[0]
    assert wave.due_at(timedelta(minutes=5)) == utc("2026-06-15T17:00") and wave.last_pitch == utc("2026-06-15T17:10")


def test_a_doubleheaders_game_two_without_a_time_starts_after_game_one():
    one = slate_game("NYA202606151", "2026-06-15T17:05", game_number=1)
    two = slate_game("NYA202606152", "2026-06-15T07:33", game_number=2, time_tbd=True)  # MLB's placeholder time
    odd = slate_game("BOS202606150", "2026-06-15T07:33", time_tbd=True, away=147, home=111)
    starts = first_pitches([one, two, odd], timedelta(minutes=210))
    assert starts == {"NYA202606151": utc("2026-06-15T17:05"), "NYA202606152": utc("2026-06-15T20:35")}


def test_the_closing_window_and_games_outside_it(config):
    opens, closes = closing_window(DAY, config.settings)
    assert opens == utc("2026-06-15T14:30") and closes == utc("2026-06-16T02:30")  # 10:30 PM to 10:30 AM Manila
    tokyo = slate_game("CHN202606150", "2026-06-15T10:10")  # 6:10 PM in Manila
    normal = slate_game("NYA202606150", "2026-06-15T23:05")
    notes = outside_window([tokyo, normal], DAY, config.settings)
    assert len(notes) == 1 and notes[0].startswith("CHN202606150 starts 6:10 PM Mon 15 Jun (Manila)")


# ---------------------------------------------------------------- the job, with fake sources

GAMES = [slate_game("SLN202606150", "2026-06-15T17:05"), slate_game("CHN202606150", "2026-06-15T17:10"),
         slate_game("NYA202606150", "2026-06-15T23:05"), slate_game("ATL202606150", "2026-06-15T23:20"),
         slate_game("LAN202606160", "2026-06-16T02:10")]
MARKET = {g.game_id: 0.5 for g in GAMES}


@pytest.fixture
def job(project, config):
    dbs = open_databases(config)
    made = []

    def make(sources, games=GAMES, leans=()):
        with Session(dbs.live) as session, session.begin():
            save_slate(session, games, utc("2026-06-15T07:00"))
            for game_id in leans:
                session.add(ShadowLean(game_id=game_id, us_date=DAY, market="moneyline", side="home",
                                       model_version="v", model_chance=0.6, market_3pm=0.5,
                                       made_at=utc("2026-06-15T07:00")))
        made.append(Job(config, project, dbs, Registry.load(project), sources))
        return made[-1]

    yield make
    dbs.dispose()


class Clock:
    """A fake clock: wait() moves it on instead of sleeping."""

    def __init__(self, start: str) -> None:
        self.now = utc(start)
        self.waited: list[float] = []

    def wait(self, seconds: float) -> None:
        self.waited.append(seconds)
        self.now += timedelta(seconds=seconds)

    def __call__(self):
        return self.now


def run(job, at: str) -> tuple[Closing, Clock]:
    clock = Clock(at)
    return run_closing(job, DAY, clock(), wait=clock.wait, clock=clock), clock


def waves(job) -> list[ClosingWave]:
    with Session(job.dbs.live) as session:
        return list(session.scalars(select(ClosingWave).order_by(ClosingWave.number)))


def test_a_run_far_from_any_wave_plans_and_calls_nothing(job):
    sources = FakeSources(GAMES, MARKET)
    the_job = job(sources)
    result, clock = run(the_job, "2026-06-15T14:30")  # 10:30 PM Manila
    assert sources.odds_calls == [] and clock.waited == [] and result.taken == []
    assert [(w.number, w.status, json.loads(w.games)) for w in waves(the_job)] == [
        (1, "planned", ["SLN202606150", "CHN202606150"]), (2, "planned", ["NYA202606150"]),
        (3, "planned", ["ATL202606150"]), (4, "planned", ["LAN202606160"])]
    assert result.planned == 4


def test_a_wave_due_before_the_next_run_is_waited_for(job):
    sources = FakeSources(GAMES, MARKET)
    the_job = job(sources, leans=["CHN202606150"])
    result, clock = run(the_job, "2026-06-15T16:50")
    assert clock.waited == [600.0]  # 10 minutes, to 5 minutes before the 17:05 game
    assert sources.odds_args == [{"kind": "closing", "now": utc("2026-06-15T17:00"),
                                  "games": ["SLN202606150", "CHN202606150"], "start": utc("2026-06-15T17:00"),
                                  "end": utc("2026-06-15T18:10"), "essential": True, "later_today": 3, "wave": 1}]
    assert [w.status for w in waves(the_job)] == ["taken", "planned", "planned", "planned"]
    assert result.taken == ["wave 1 taken at 1:00 AM Tue 16 Jun for 2 games"]
    assert "Wave 2: planned for 7:00 AM Tue 16 Jun (Manila), 1 game" in render_closing(the_job, DAY, result)
    with Session(the_job.dbs.live) as session:
        call = session.scalars(select(OddsCall)).one()
        assert (call.kind, call.wave) == ("closing", 1)
        assert sorted(session.scalars(select(OddsQuote.game_id))) == ["CHN202606150", "SLN202606150"]


def test_a_wave_due_in_the_last_minute_before_the_next_run_is_left_to_it(job):
    sources = FakeSources(GAMES, MARKET)
    _, clock = run(job(sources), "2026-06-15T16:45:30")  # due 17:00, the next run is 17:00:30
    assert clock.waited == [] and sources.odds_calls == []


def test_waves_slept_through_are_taken_together_and_started_games_are_missed(job):
    sources = FakeSources(GAMES, MARKET)
    the_job = job(sources)
    result, _ = run(the_job, "2026-06-15T23:16")  # the laptop slept from before the first game
    assert sources.odds_args[0]["games"] == ["ATL202606150"] and len(sources.odds_calls) == 1
    assert result.missed == ["SLN202606150", "CHN202606150", "NYA202606150"]  # in start order
    assert [w.status for w in waves(the_job)] == ["taken", "planned"]
    assert "Missed so far: SLN202606150, CHN202606150, NYA202606150" in render_closing(the_job, DAY, result)


def test_a_game_the_odds_left_out_is_tried_once_more_at_its_own_time(job):
    sources = FakeSources(GAMES, MARKET)
    the_job = job(sources)
    sources.market = {k: v for k, v in MARKET.items() if k != "ATL202606150"}
    with Session(the_job.dbs.live) as session, session.begin():  # pretend waves 1 and 2 were taken
        for number in (1, 2):
            session.add(ClosingWave(us_date=DAY, number=number, due_at=utc("2026-06-15T17:00"),
                                    first_pitch_utc=utc("2026-06-15T17:05"), last_pitch_utc=utc("2026-06-15T17:10"),
                                    games="[]", status="taken", done_at=utc("2026-06-15T17:00")))
    # A wave of NYA and ATL due 23:00 (two slots left: NYA+ATL, LAN)
    run(the_job, "2026-06-15T22:50")
    assert sources.odds_args[-1]["games"] == ["NYA202606150", "ATL202606150"]
    assert waves(the_job)[-2].note == "No odds for ATL202606150"
    # Waves are used up, so ATL (no pick, no lean) isn't tried again; LAN keeps its wave
    result, clock = run(the_job, "2026-06-15T23:10")
    assert sources.odds_calls == ["closing"] and result.planned == 1 and clock.waited == []
    assert "so ATL202606150 (no pick or lean) get no closing price" in " ".join(result.notes)
    assert [(w.status, json.loads(w.games)) for w in waves(the_job)][-1] == ("planned", ["LAN202606160"])


def test_with_waves_to_spare_a_left_out_game_is_tried_again_on_its_own(job):
    sources = FakeSources(GAMES, {k: v for k, v in MARKET.items() if k != "ATL202606150"})
    the_job = job(sources)
    with Session(the_job.dbs.live) as session, session.begin():  # ATL was in a wave taken early, with no odds
        session.add(ClosingWave(us_date=DAY, number=1, due_at=utc("2026-06-15T22:00"),
                                first_pitch_utc=utc("2026-06-15T22:05"), last_pitch_utc=utc("2026-06-15T23:20"),
                                games=json.dumps(["ATL202606150"]), status="taken", done_at=utc("2026-06-15T22:00")))
    run(the_job, "2026-06-15T23:06")
    assert sources.odds_args == [{"kind": "closing", "now": utc("2026-06-15T23:15"), "games": ["ATL202606150"],
                                  "start": utc("2026-06-15T23:15"), "end": utc("2026-06-16T00:20"),
                                  "essential": False, "later_today": 1, "wave": 2}]
    result, _ = run(the_job, "2026-06-15T23:16")  # still nothing for ATL, and no more tries
    assert len(sources.odds_calls) == 1 and "even 5 minutes before first pitch" in " ".join(result.notes)
    assert [(w.status, json.loads(w.games)) for w in waves(the_job)][-1] == ("planned", ["LAN202606160"])
    result, _ = run(the_job, "2026-06-15T23:30")
    assert "ATL202606150" in result.missed and len(sources.odds_calls) == 1


def test_a_lean_gets_one_more_wave_even_when_the_four_are_used(job):
    sources = FakeSources(GAMES, {k: v for k, v in MARKET.items() if k != "ATL202606150"})
    the_job = job(sources, leans=["ATL202606150"])
    with Session(the_job.dbs.live) as session, session.begin():
        for number in (1, 2, 3):
            session.add(ClosingWave(us_date=DAY, number=number, due_at=utc("2026-06-15T17:00"),
                                    first_pitch_utc=utc("2026-06-15T17:05"), last_pitch_utc=utc("2026-06-15T17:10"),
                                    games="[]", status="taken", done_at=utc("2026-06-15T17:00")))
    run(the_job, "2026-06-15T22:50")  # wave 4: NYA, ATL and LAN together (one slot left)
    assert sources.odds_args[-1]["games"] == ["NYA202606150", "ATL202606150", "LAN202606160"]
    sources.market = MARKET
    run(the_job, "2026-06-15T23:06")  # ATL again at 23:15, as a fifth wave, because it has a lean
    assert sources.odds_args[-1]["games"] == ["ATL202606150"] and sources.odds_args[-1]["wave"] == 5
    assert sources.odds_args[-1]["essential"] is True


def test_a_refused_call_is_saved_as_skipped(job):
    sources = FakeSources(GAMES, MARKET, refuse="it would leave too few credits for the rest of the month")
    the_job = job(sources)
    result, _ = run(the_job, "2026-06-15T17:00")
    assert waves(the_job)[0].status == "skipped" and "too few credits" in result.taken[0]


def test_a_postponed_game_drops_out_of_the_plan(job):
    games = [*GAMES[:2], slate_game("NYA202606150", "2026-06-15T23:05", state="postponed"), *GAMES[3:]]
    sources = FakeSources(games, MARKET)
    the_job = job(sources, games=games)
    run(the_job, "2026-06-15T14:30")
    assert [json.loads(w.games) for w in waves(the_job)] == [["SLN202606150"], ["CHN202606150"], ["ATL202606150"],
                                                             ["LAN202606160"]]  # 4 starts left, so 4 waves


# ---------------------------------------------------------------- a whole past day


def test_a_past_days_waves_replay_from_the_stored_closing_odds(project, config, monkeypatch, capsys):
    replay_world(project, config)
    monkeypatch.setattr(manage, "ROOT", project)
    assert manage.main(["daily", "--date", REPLAY_DAY]) == 0
    assert manage.main(["closing", "--date", REPLAY_DAY]) == 0
    out = capsys.readouterr().out
    replay = open_databases(config, replay=True)
    try:
        with Session(replay.live) as session:
            taken = list(session.scalars(select(ClosingWave).order_by(ClosingWave.number)))
            calls = list(session.scalars(select(OddsCall).where(OddsCall.kind == "closing")))
            quotes = {q.game_id: q.home_chance for q in session.scalars(
                select(OddsQuote).join(OddsCall).where(OddsCall.kind == "closing"))}
    finally:
        replay.dispose()
    assert [(w.number, json.loads(w.games), w.status) for w in taken][:3] == [
        (1, ["CHN202606150"], "taken"), (2, ["NYA202606150", "ATL202606150"], "taken"),
        (3, ["HOU202606150"], "taken")]
    assert all(c.source == "stored" and c.cost == 0 for c in calls)
    assert quotes["NYA202606150"] == pytest.approx(0.53, abs=1e-4) and set(quotes) == {
        "CHN202606150", "NYA202606150", "ATL202606150", "LAN202606150"}
    assert "Missed so far: none" in out and "Wave 1: taken at 2:15 AM Tue 16 Jun (Manila), 1 game, stored odds" in out
