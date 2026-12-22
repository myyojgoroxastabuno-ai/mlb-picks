"""Tests for src/pipeline/sources.py: live services for today, stored history for a replay."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.data.fetch import Fetcher
from src.pipeline.sources import LiveSources, ReplaySources, as_known_at, open_job, resolve_day
from src.pipeline.tables import Forecast, OddsCall
from tests.pipeline_helpers import (
    REPLAY_DAY,
    FakeWeb,
    mlb_game,
    odds_event,
    replay_schedule,
    replay_world,
    schedule_reply,
    us_day,
    utc,
    with_static,
)

DAY = us_day(REPLAY_DAY)


@pytest.fixture
def replay(project, config):
    replay_world(project, config)
    job = open_job(config, project, replay=True)
    yield job
    job.dbs.dispose()


def test_a_replay_sees_each_game_as_it_was_at_the_moment_asked(replay):
    assert isinstance(replay.sources, ReplaySources) and replay.replay
    at_3pm, _ = replay.sources.slate(DAY, utc("2026-06-15T07:00"))
    assert {g.state for g in at_3pm} == {"scheduled"} and all(g.home_score is None for g in at_3pm)
    later, _ = replay.sources.slate(DAY, utc("2026-06-16T08:00"))
    states = {g.game_id: g.state for g in later}
    assert states["NYA202606150"] == "final" and states["HOU202606150"] == "postponed"


def test_a_replay_reads_the_stored_odds_and_costs_nothing(replay):
    games, _ = replay.sources.slate(DAY, utc("2026-06-15T07:00"))
    with Session(replay.dbs.live) as session, session.begin():
        three = replay.sources.odds(session, kind="3pm", day=DAY, now=utc("2026-06-15T07:00"), games=games)
        close = replay.sources.odds(session, kind="closing", day=DAY, now=utc("2026-06-15T23:00"), games=games,
                                    wave=1)
    by_game = {q.game_id: q for q in three.reading.quotes}
    assert by_game["NYA202606150"].home_chance == pytest.approx(0.50)
    assert by_game["ATL202606150"].home_price == pytest.approx(round(1 / 0.45, 4))
    assert "HOU202606150" not in by_game  # a game postponed later in the day has no stored odds
    assert {q.game_id: q.home_chance for q in close.reading.quotes}["NYA202606150"] == pytest.approx(0.53, abs=1e-4)
    with Session(replay.dbs.live) as session:
        calls = session.scalars(select(OddsCall).order_by(OddsCall.id)).all()
    assert [(c.kind, c.source, c.cost) for c in calls] == [("3pm", "stored", 0), ("closing", "stored", 0)]


def test_a_replay_takes_the_weather_already_stored(replay):
    games, _ = replay.sources.slate(DAY, utc("2026-06-15T07:00"))
    with Session(replay.dbs.live) as session, session.begin():
        infos, notes = replay.sources.weather(session, DAY, games, utc("2026-06-15T07:00"))
    assert infos == {} and "no stored weather for 5 games" in notes[0]
    assert replay.sources.health(replay.dbs.live, replay.dbs.live_path, DAY) is None


def test_live_sources_ask_mlb_and_the_odds_api_fresh(project, config):
    replay_world(project, config)  # for the teams, the parks and the season's schedule on disk
    today = schedule_reply("2026-06-15", [mlb_game(9001, 111, 147, "2026-06-15T23:05", away_sp=(501, "Al"),
                                                   home_sp=(502, "Hal"), venue=3313)])
    event = odds_event("e1", "Boston Red Sox", "New York Yankees", "2026-06-15T23:05:00Z",
                       {"pinnacle": {"h2h": (2.10, 1.80)}})
    web = FakeWeb({"/schedule": today, "/sports/baseball_mlb/odds": [event], "/sports": []},
                  {"/sports/baseball_mlb/odds": {"x-requests-last": "2", "x-requests-remaining": "498"}})
    job = open_job(config, project, replay=False, transport=web)
    try:
        assert isinstance(job.sources, LiveSources)
        games, _ = job.sources.slate(DAY, utc("2026-06-15T07:00"))
        assert [g.game_id for g in games] == ["NYA202606150"] and games[0].starters_known
        assert web.asked("/schedule")[0]["hydrate"] == "probablePitcher"
        with Session(job.dbs.live) as session, session.begin():
            taken = job.sources.odds(session, kind="3pm", day=DAY, now=utc("2026-06-15T07:00"), games=games,
                                     start=utc("2026-06-15T07:00"), end=utc("2026-06-16T07:00"))
            assert taken.call.cost == 2 and taken.call.remaining == 498
        assert taken.reading.quotes[0].home_price == 1.80
    finally:
        job.dbs.dispose()


def test_a_game_before_its_first_pitch_has_no_result_yet():
    from src.data.mlb_api import parse_schedule
    from src.data.starters_live import SeasonTeams, slate_from_schedule
    from src.data.teams import TeamCodes
    from tests.helpers import REPO

    (game, *_), _ = slate_from_schedule(parse_schedule(replay_schedule()), DAY, TeamCodes.load(REPO),
                                         SeasonTeams({}, {}, {}), {})
    before = as_known_at(game, utc("2026-06-15T07:00"))
    assert game.state == "final" and before.state == "scheduled" and before.away_score is None
    assert as_known_at(game, utc("2026-06-16T07:00")) is game


def test_resolve_day_and_the_forecast_table(config, project):
    assert resolve_day(None, utc("2026-06-15T07:00"), config.settings) == (DAY, False)
    with pytest.raises(Exception, match="hasn't come yet"):
        resolve_day(date(2026, 6, 16), utc("2026-06-15T07:00"), config.settings)
    with_static(project)
    job = open_job(config, project, replay=False, transport=FakeWeb({}))
    try:
        with Session(job.dbs.live) as session:
            assert session.scalars(select(Forecast)).all() == []
    finally:
        job.dbs.dispose()


def test_a_fetcher_is_shared_by_the_sources(project, config):
    with_static(project)
    job = open_job(config, project, replay=True)
    try:
        assert isinstance(job.sources.fetcher, Fetcher)
    finally:
        job.dbs.dispose()
