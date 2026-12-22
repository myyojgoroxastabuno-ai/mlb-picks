"""Tests for src/pipeline/daily.py: the 3 PM job, end to end from saved replies and with fakes."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import manage
from src.data.health import FAIL
from src.data.odds_live import Quote, Reading, Taken, record_call
from src.data.starters_live import SlateGame
from src.db import Incident, JobRun, ModelPrediction, ShadowLean, open_databases
from src.model.explain import GameNames
from src.model.predict import GamePrediction, LivePredictions
from src.model.registry import Registry
from src.pipeline.daily import consider, deadline, pick_reasons, run_daily
from src.pipeline.ledger import add_event
from src.pipeline.sources import Job, resolve_day
from src.pipeline.tables import PICK, PRICE_CHECK, DayRun, LiveGame, OddsCall, Parlay, Pick, Snapshot
from tests.pipeline_helpers import REPLAY_DAY, replay_world, us_day, utc, write_constant_model

DAY = us_day(REPLAY_DAY)


def count(engine, table) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(table))


@pytest.fixture
def world(project, config, monkeypatch):
    replay_world(project, config)
    monkeypatch.setattr(manage, "ROOT", project)
    return project


def test_a_past_day_replays_end_to_end_from_saved_replies(world, config, capsys):
    assert manage.main(["daily", "--date", REPLAY_DAY]) == 0
    out = capsys.readouterr().out
    replay = open_databases(config, replay=True)
    live = open_databases(config)
    try:
        with Session(replay.live) as session:
            run = session.get(DayRun, DAY)
            picks = list(session.scalars(select(Pick).order_by(Pick.number)))
            parlay = session.scalars(select(Parlay)).one()
            leans = list(session.scalars(select(ShadowLean).order_by(ShadowLean.game_id)))
            snapshots = {s.game_id: s for s in session.scalars(select(Snapshot))}
            call = session.scalars(select(OddsCall)).one()
            predictions = session.scalars(select(ModelPrediction)).all()
            games = session.scalars(select(LiveGame)).all()
        assert run.status == "picks" and run.on_time and run.games == 5 and run.predicted == 4
        assert [(p.number, p.kind, p.game_id, p.side) for p in picks] == [
            (1, PICK, "ATL202606150", "home"), (2, PICK, "NYA202606150", "home"),
            (3, PRICE_CHECK, "LAN202606150", "home")]
        assert picks[0].stake == 100 and picks[2].stake == 0
        assert picks[0].edge == pytest.approx(picks[0].chance * picks[0].price - 1)
        assert picks[0].price == pytest.approx(round(1 / 0.45, 4) * 0.97, abs=1e-4)
        assert picks[0].away_starter_id == 601 and picks[0].home_starter_id == 602
        reasons = json.loads(picks[0].reasons)
        assert reasons == ["The model gives Atlanta Braves 65%, the market 45%.",
                           "At 2.16 the bet pays more than its 51.9% chance needs (1.93)."]
        assert all(2 <= len(json.loads(p.reasons)) <= 3 for p in picks)
        assert json.loads(parlay.legs) == [picks[0].id, picks[1].id] and parlay.stake == 100
        assert [x.game_id for x in leans] == ["ATL202606150", "LAN202606150", "NYA202606150"]
        assert set(snapshots) == {"ATL202606150", "LAN202606150", "NYA202606150"}
        features = json.loads(snapshots["NYA202606150"].features)
        assert "elo_home_win_prob" in features and snapshots["NYA202606150"].model_version == "ml-20261221-1"
        assert json.loads(snapshots["NYA202606150"].odds)["quotes"][0]["home_chance"] == pytest.approx(0.5)
        assert json.loads(snapshots["NYA202606150"].detail)["starters"]["home"]["id"] == 502
        assert call.source == "stored" and call.cost == 0
        assert {p.kind for p in predictions} == {"replay"} and len(predictions) == 4
        assert len(games) == 5
        assert "the home starter isn't announced yet" in run.note
        assert "it has seen this day's games" not in run.note  # trained through 2025: 2026 is unseen
        assert count(live.live, DayRun) == 0  # the paper test's database is untouched
    finally:
        replay.dispose()
        live.dispose()
    assert "first pitch 7:20 AM Tue 16 Jun (Manila)" in out  # a night game in Atlanta
    assert "first pitch 10:10 AM Tue 16 Jun (Manila)" in out  # a West Coast game, after midnight in Manila
    assert "Strong picks (2):" in out and "Price checks (1)" in out and "replay.db" in out


def test_running_daily_twice_makes_no_duplicates(world, config, capsys):
    assert manage.main(["daily", "--date", REPLAY_DAY]) == 0
    first = capsys.readouterr().out
    assert manage.main(["daily", "--date", REPLAY_DAY]) == 0
    second = capsys.readouterr().out
    replay = open_databases(config, replay=True)
    try:
        for table, n in ((Pick, 3), (Parlay, 1), (ShadowLean, 3), (Snapshot, 3), (DayRun, 1), (OddsCall, 1),
                         (ModelPrediction, 4), (LiveGame, 5)):
            assert count(replay.live, table) == n, table.__tablename__
        with Session(replay.live) as session:
            runs = session.scalars(select(JobRun).where(JobRun.job == "daily")).all()
        assert [r.status for r in runs] == ["ok", "ok"] and "already made earlier" in runs[1].message
    finally:
        replay.dispose()
    assert first.split("(A replay")[0] == second.split("(A replay")[0]


def test_a_day_that_hasnt_come_is_refused(world, capsys):
    assert manage.main(["daily", "--date", "2099-04-01"]) == 1
    assert "hasn't come yet" in capsys.readouterr().err


def test_the_slate_date_allows_a_slightly_early_start(config):
    assert resolve_day(None, utc("2026-06-15T06:50"), config.settings) == (DAY, False)  # 2:50 PM Manila
    assert resolve_day(None, utc("2026-06-15T06:40"), config.settings) == (date(2026, 6, 14), False)
    assert resolve_day(None, utc("2026-06-16T02:00"), config.settings) == (DAY, False)  # 10 AM the next day
    assert resolve_day(date(2026, 6, 1), utc("2026-06-15T08:00"), config.settings) == (date(2026, 6, 1), True)
    assert deadline(DAY, config.settings) == utc("2026-06-15T07:30")


# ---------------------------------------------------------------- the rules, with fake sources


def slate_game(game_id: str, when: str, state: str = "scheduled", away_sp: int | None = 501,
               home_sp: int | None = 502, away: int = 111, home: int = 147) -> SlateGame:
    return SlateGame(game_id, 1, 2026, DAY, 0, "R", away, home, 1, False, utc(when), False, "night", 9, state,
                     state.title(), away_sp, home_sp)


def test_only_games_not_started_with_both_starters_are_considered():
    now = utc("2026-06-15T07:00")
    found = consider([slate_game("A", "2026-06-15T23:05"), slate_game("B", "2026-06-15T23:05", home_sp=None),
                      slate_game("C", "2026-06-15T06:00"), slate_game("D", "2026-06-15T23:05", state="postponed"),
                      slate_game("E", "2026-06-15T23:05", away_sp=None, home_sp=None)], now)
    assert [g.game_id for g in found.eligible] == ["A"]
    reasons = {g.game_id: why for g, why in found.left_out}
    assert reasons["B"] == "the home starter isn't announced yet" and "already started" in reasons["C"]
    assert "postponed" in reasons["D"] and reasons["E"] == "neither starter is announced yet"


@dataclass
class FakeSources:
    """Live-mode sources that answer from memory."""

    games: list[SlateGame]
    market: dict[str, float]  # game ID -> the market's home chance
    fail: str | None = None  # a source the health check finds broken
    replay: bool = False
    odds_calls: list[str] = field(default_factory=list)

    def slate(self, day, now):
        return list(self.games), []

    def weather(self, live, day, games, now):
        return {}, []

    def health(self, live_engine, live_path, day):
        if self.fail:
            with Session(live_engine) as session, session.begin():
                session.add(Incident(source=self.fail, severity=FAIL, blocks="moneyline,total", opened_at=utc(
                    "2026-06-15T07:00"), detail="it didn't answer"))

    def odds(self, session, *, kind, day, now, games, **_):
        self.odds_calls.append(kind)
        quotes = [Quote(g.game_id, "moneyline", None, round(1 / self.market[g.game_id], 4),
                        round(1 / (1 - self.market[g.game_id]), 4), self.market[g.game_id], 3)
                  for g in games if g.game_id in self.market]
        call = record_call(session, us_date=day, kind=kind, taken_at=now, source="odds_api", quotes=quotes)
        return Taken(call, Reading(quotes=quotes))


def constant(home: float):
    def predict(job, entry, games, weather):
        found = {g.game_id: GamePrediction(g.game_id, g.us_date, g.away_team_id, g.home_team_id, home, entry.version,
                                           GameNames({"away": "Away team", "home": "Home team"},
                                                     {"away": "A", "home": "B"}),
                                           {"home": ["Home reason."], "away": ["Away reason."]}) for g in games}
        return LivePredictions(entry, "fv", found, {g.game_id: {"elo_home_win_prob": 0.5} for g in games})
    return predict


@pytest.fixture
def job(project, config):
    write_constant_model(project, config.settings)
    dbs = open_databases(config)
    yield lambda sources: Job(config, project, dbs, Registry.load(project), sources)
    dbs.dispose()


GAMES = [slate_game("NYA202606150", "2026-06-15T23:05"), slate_game("ATL202606150", "2026-06-15T23:20", away=121,
                                                                        home=144)]
NOW = utc("2026-06-15T07:00")


def test_live_picks_are_made_once_with_their_snapshots(job):
    sources = FakeSources(GAMES, {"NYA202606150": 0.50, "ATL202606150": 0.62})
    the_job = job(sources)
    result = run_daily(the_job, DAY, NOW, predict=constant(0.65))
    assert result.status == "picks" and result.picks == 1 and result.price_checks == 1 and result.leans == 2
    again = run_daily(the_job, DAY, utc("2026-06-15T07:10"), predict=constant(0.65))
    assert again.already and sources.odds_calls == ["3pm"]  # the second run asks for nothing
    with Session(the_job.dbs.live) as session:
        kinds = {p.kind for p in session.scalars(select(ModelPrediction))}
    assert kinds == {"3pm"}


def test_paused_picks_still_log_the_leans(job):
    the_job = job(FakeSources(GAMES, {"NYA202606150": 0.50, "ATL202606150": 0.62}))
    with Session(the_job.dbs.live) as session, session.begin():
        add_event(session, "pause", utc("2026-06-15T05:00"), "a week off")
    result = run_daily(the_job, DAY, NOW, predict=constant(0.65))
    assert result.status == "paused" and result.picks == 0 and result.price_checks == 0 and result.leans == 2
    assert "you paused picks (a week off)" in result.text


def test_a_broken_source_turns_picks_and_leans_off_and_the_day_can_be_tried_again(job):
    sources = FakeSources(GAMES, {"NYA202606150": 0.50, "ATL202606150": 0.62}, fail="odds")
    the_job = job(sources)
    result = run_daily(the_job, DAY, NOW, predict=constant(0.65))
    assert result.status == "blocked" and result.picks == 0 and result.leans == 0
    assert "moneyline picks are off: odds: it didn't answer" in result.text
    with Session(the_job.dbs.live) as session, session.begin():
        for incident in session.scalars(select(Incident)):
            incident.closed_at = utc("2026-06-15T07:20")
    sources.fail = None
    retry = run_daily(the_job, DAY, utc("2026-06-15T07:25"), predict=constant(0.65))
    assert not retry.already and retry.status == "picks"
    with Session(the_job.dbs.live) as session:
        assert session.scalar(select(func.count()).select_from(DayRun)) == 1


def test_no_odds_means_no_picks_and_says_why(job):
    the_job = job(FakeSources(GAMES, {}))
    result = run_daily(the_job, DAY, NOW, predict=constant(0.65))
    assert result.status == "blocked" and "no 3 PM odds" in result.text


def test_a_late_run_is_saved_as_late(job):
    the_job = job(FakeSources(GAMES, {"NYA202606150": 0.50}))
    result = run_daily(the_job, DAY, utc("2026-06-15T09:00"), predict=constant(0.65))
    with Session(the_job.dbs.live) as session:
        assert not session.get(DayRun, DAY).on_time
    assert "after the 3:30 PM deadline" in result.text


def test_no_games_is_a_result_too(job):
    the_job = job(FakeSources([], {}))
    result = run_daily(the_job, DAY, NOW, predict=constant(0.65))
    assert result.status == "no_games" and "No games today." in result.text


def test_the_final_exam_season_stays_locked_until_the_exam(project, config, monkeypatch, capsys):
    replay_world(project, config)
    write_constant_model(project, config.settings, exam_done=False)
    monkeypatch.setattr(manage, "ROOT", project)
    assert manage.main(["daily", "--date", REPLAY_DAY]) == 1
    assert "final exam" in capsys.readouterr().err


def test_a_stop_rule_from_settled_picks_pauses_the_next_day(job):
    the_job = job(FakeSources(GAMES, {"NYA202606150": 0.50, "ATL202606150": 0.62}))
    with Session(the_job.dbs.live) as session, session.begin():
        for n in range(5):
            session.add(Pick(us_date=date(2026, 6, 10 + n), number=1, kind=PICK, game_id=f"X{n}", market="moneyline",
                             side="home", label="x", model_version="v", model_chance=0.6, market_chance=0.5,
                             chance=0.55, reference_price=2.0, worse_by=0.03, price=1.94, edge=0.07, min_odds=1.9,
                             stake=100, made_at=datetime(2026, 6, 10 + n, 7, tzinfo=utc("2026-01-01T00:00").tzinfo),
                             outcome="loss", profit=-100.0, first_pitch_utc=utc(f"2026-06-{10 + n}T23:05")))
    result = run_daily(the_job, DAY, NOW, predict=constant(0.65))
    assert result.status == "paused" and "5 losses in a row" in result.text


def test_the_models_reasons_come_first_and_the_numbers_fill_in():
    from src.betting.edge import Offer

    offer = Offer("G", DAY, "moneyline", "away", chance=0.55, model_chance=0.6, market_chance=0.5,
                  reference_price=2.0, worse_by=0.03)
    assert pick_reasons(["A.", "B.", "C.", "D."], offer, "the Mets") == ["A.", "B.", "C."]
    assert pick_reasons(["A."], offer, "the Mets") == ["A.", "The model gives the Mets 60%, the market 50%."]
    assert pick_reasons([], offer, "the Mets")[1] == "At 1.94 the bet pays more than its 55.0% chance needs (1.82)."
