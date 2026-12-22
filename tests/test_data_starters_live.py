"""Tests for src/data/starters_live.py: today's games and probable starters from MLB's schedule."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.orm import Session

from src.data.mlb_api import parse_schedule
from src.data.starters_live import (
    SeasonTeams,
    save_slate,
    schedule_homes,
    season_teams,
    slate_from_schedule,
    stored_slate,
    uses_dh,
)
from src.data.tables import Team
from src.data.teams import TeamCodes
from src.db import open_databases
from tests.helpers import REPO
from tests.pipeline_helpers import mlb_game, schedule_reply, utc

DAY = date(2026, 6, 15)
NO_TEAMS = SeasonTeams({}, {}, {})


def slate(games, homes=None, teams=NO_TEAMS, day=DAY):
    entries = parse_schedule(schedule_reply(day.isoformat(), games))
    return slate_from_schedule(entries, day, TeamCodes.load(REPO), teams, homes or {})


def test_probable_starters_are_read_and_follow_a_home_away_swap():
    games, _ = slate([
        mlb_game(1, 111, 147, "2026-06-15T23:05", away_sp=(501, "Al Away"), home_sp=(502, "Hal Home")),
        # MLB calls 121 the home team, but the game is in the other team's park: our home team is 144
        mlb_game(2, 144, 121, "2026-06-15T23:20", away_sp=(601, "Ann Park"), home_sp=(602, "Moe Moved"),
                 reverse=True),
    ])
    yankees, braves = games
    assert yankees.game_id == "NYA202606150"
    assert (yankees.away_probable_id, yankees.home_probable_id) == (501, 502)
    assert yankees.starter_name("home") == "Hal Home" and yankees.starters_known
    assert braves.game_id == "ATL202606150" and (braves.away_team_id, braves.home_team_id) == (121, 144)
    assert (braves.away_probable_id, braves.home_probable_id) == (602, 601)


def test_a_starter_still_to_be_decided_leaves_the_game_without_known_starters():
    (game,), _ = slate([mlb_game(1, 111, 147, "2026-06-15T23:05", away_sp=(501, "Al Away"))])
    assert game.home_probable_id is None and not game.starters_known
    assert game.info().home_starter_id is None


def test_doubleheaders_get_game_numbers_and_a_resumed_game_gets_no_pick():
    games, notes = slate([
        mlb_game(1, 111, 147, "2026-06-15T17:05", double_header="S", game_number=1),
        mlb_game(2, 111, 147, "2026-06-15T23:05", double_header="S", game_number=2, tbd=True),
        mlb_game(3, 119, 137, "2026-06-15T20:05", official_date="2026-06-14", resumed_from="2026-06-14"),
    ])
    assert [g.game_id for g in games] == ["NYA202606151", "NYA202606152"]
    assert games[1].time_tbd and not games[0].time_tbd
    assert any("suspended" in n for n in notes)


def test_a_postponed_game_moved_to_a_later_day_keeps_its_listed_day():
    # MLB's own listing (rained out on 1 July 2025): the original day's entry gets the make-up day as its
    # official date. It's still that day's game, now postponed, not the end of a suspended game.
    games, notes = slate([
        mlb_game(1, 111, 147, "2026-06-15T23:05", state="Postponed", rescheduled_to="2026-06-16"),
        mlb_game(2, 121, 144, "2026-06-15T23:20"),
    ])
    assert [(g.game_id, g.us_date, g.state) for g in games] == [
        ("NYA202606150", DAY, "postponed"), ("ATL202606150", DAY, "scheduled")]
    assert notes == []


def test_neutral_sites_come_from_the_seasons_schedule():
    season = parse_schedule(schedule_reply("2026-06-01", [
        *[mlb_game(10 + n, 111, 147, f"2026-06-{n + 1:02d}T23:05", venue=3313) for n in range(12)],
        *[mlb_game(30 + n, 144, 121, f"2026-06-{n + 1:02d}T23:10", venue=3289) for n in range(12)]]))
    homes = schedule_homes(season, min_games=10)
    games, _ = slate([mlb_game(1, 111, 147, "2026-06-15T23:05", venue=3313),
                      mlb_game(2, 112, 121, "2026-06-15T18:05", venue=9999)], homes=homes)
    by_venue = {g.venue_id: g for g in games}
    assert not by_venue[3313].neutral_site
    assert by_venue[9999].neutral_site


def test_game_info_has_the_rules_of_the_season():
    (game,), _ = slate([mlb_game(1, 111, 147, "2026-06-15T23:05", away_sp=(501, "A"), home_sp=(502, "B"))])
    info = game.info()
    assert info.uses_dh and info.extra_runner_rule and info.away_starter_id == 501
    assert uses_dh(2019, "AL") and not uses_dh(2019, "NL") and uses_dh(2020, "NL") and uses_dh(2027, None)
    (playoff,), _ = slate([mlb_game(1, 111, 147, "2026-10-15T23:05", game_type="D")], day=date(2026, 10, 15))
    assert not playoff.info().extra_runner_rule


def test_codes_come_from_the_teams_table_and_a_new_season_uses_the_latest(config):
    dbs = open_databases(config)
    try:
        with Session(dbs.history) as session, session.begin():
            session.add_all([Team(season=2026, team_id=133, retro_code="ATH", name="Athletics", league="AL"),
                             Team(season=2026, team_id=147, retro_code="NYA", name="New York Yankees",
                                  league="AL")])
        with Session(dbs.history) as session:
            teams = season_teams(session, 2027)
    finally:
        dbs.dispose()
    assert teams.codes[133] == "ATH" and teams.leagues[147] == "AL"
    (game,), _ = slate([mlb_game(1, 147, 133, "2027-04-01T23:05")], teams=teams, day=date(2027, 4, 1))
    assert game.game_id == "ATH202704010"


@pytest.fixture
def live(config):
    dbs = open_databases(config)
    yield dbs.live
    dbs.dispose()


def test_saving_twice_changes_nothing_and_later_changes_are_found(live):
    first, _ = slate([
        mlb_game(1, 111, 147, "2026-06-15T23:05", away_sp=(501, "Al Away"), home_sp=(502, "Hal Home")),
        mlb_game(2, 121, 144, "2026-06-15T23:20", away_sp=(601, "Ann"), home_sp=(602, "Bea")),
        mlb_game(3, 119, 137, "2026-06-16T02:10", away_sp=(701, "Cy"), home_sp=(702, "Di")),
    ])
    with Session(live) as session, session.begin():
        assert save_slate(session, first, utc("2026-06-15T07:00")) == []
    with Session(live) as session, session.begin():
        assert save_slate(session, first, utc("2026-06-15T08:00")) == []
    later, _ = slate([
        mlb_game(1, 111, 147, "2026-06-15T23:05", away_sp=(509, "New Guy"), home_sp=(502, "Hal Home")),
        mlb_game(2, 121, 144, "2026-06-15T23:20", "Postponed", away_sp=(601, "Ann"), home_sp=(602, "Bea")),
        mlb_game(3, 119, 137, "2026-06-16T03:10", away_sp=(701, "Cy"), home_sp=(702, "Di")),
    ])
    with Session(live) as session, session.begin():
        changes = save_slate(session, later, utc("2026-06-15T14:00"))
    found = {(c.game_id, c.kind): c for c in changes}
    assert found[("NYA202606150", "starter")].side == "away"
    assert found[("NYA202606150", "starter")].before == "Al Away"
    assert found[("NYA202606150", "starter")].after == "New Guy"
    assert ("ATL202606150", "postponed") in found
    assert found[("SFN202606150", "time")].after == utc("2026-06-16T03:10")
    with Session(live) as session:
        stored = {g.game_id: g for g in stored_slate(session, DAY)}
    assert stored["NYA202606150"].away_probable_id == 509 and stored["ATL202606150"].state == "postponed"
