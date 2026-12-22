"""Tests for src/data/mlb_api.py, on made-up replies in the MLB Stats API's layout.

tests/samples/mlb/ mirrors two games of the made-up Retrosheet season (see its README.md),
so these tests also check that both sources give the same rows for the same game, a small
version of Phase 6's parity test.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest

from src.config import Config
from src.data import mlb_api, retrosheet
from src.data.fetch import Fetcher, Reply
from src.data.mlb_api import MlbApi, MlbDataError, ScheduledGame, convert_game, parse_schedule, played_games
from src.data.retrosheet import read_season
from src.data.tables import GameRows
from src.data.teams import TeamCodes
from src.timeutil import UTC
from tests.helpers import REPO, SAMPLES, make_retrosheet_zip, sample_player_ids

MLB = SAMPLES / "mlb"


def load(name: str) -> dict[str, Any]:
    return json.loads((MLB / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def schedule() -> list[ScheduledGame]:
    return parse_schedule(load("schedule_2021.json"))


@pytest.fixture(scope="module")
def played(schedule: list[ScheduledGame]) -> dict[int, ScheduledGame]:
    return {game.game_pk: game for game in played_games(schedule)}


@pytest.fixture(scope="module")
def retro(tmp_path_factory: pytest.TempPathFactory) -> GameRows:
    """The same made-up games, read from Retrosheet's layout."""
    path = make_retrosheet_zip(tmp_path_factory.mktemp("zip"))
    return read_season(path, 2021, TeamCodes.load(REPO), sample_player_ids())


def mlb_rows(played: dict[int, ScheduledGame], pk: int, code: str) -> GameRows:
    return convert_game(played[pk], load(f"boxscore_{pk}.json"), load(f"linescore_{pk}.json"), code)


def only(rows: list[dict[str, Any]], game_id: str, leave_out: set[str]) -> list[dict[str, Any]]:
    """A game's rows without the columns one source can't fill, sorted so two sources compare."""
    kept = [{k: v for k, v in row.items() if k not in leave_out} for row in rows if row["game_id"] == game_id]
    return sorted(kept, key=lambda r: sorted((k, str(v)) for k, v in r.items()))


def test_the_schedule_keeps_regular_season_and_postseason_listings(schedule: list[ScheduledGame]) -> None:
    assert {g.game_type for g in schedule} == {"R", "W"}  # no spring training, no All-Star game
    states = {(g.game_pk, (g.listed_on or g.us_date).isoformat()): g.state for g in schedule}
    assert states[(634002, "2021-05-04")] == "postponed"
    assert states[(634004, "2021-06-01")] == "suspended"
    assert states[(634007, "2021-09-30")] == "cancelled"
    assert states[(634008, "2021-10-03")] == "scheduled"
    first = next(g for g in schedule if g.game_pk == 634001)
    assert first.first_pitch_utc == datetime(2021, 4, 1, 23, 5, tzinfo=UTC)
    assert (first.game_number, first.double_header, first.venue_id, first.season) == (0, "N", 3313, 2021)
    assert (first.away_score, first.home_score) == (3, 5)


def test_played_games_are_listed_once_on_the_day_they_began(played: dict[int, ScheduledGame]) -> None:
    assert list(played) == [634001, 634002, 634003, 634004, 634006]
    makeup = played[634002]  # postponed on May 4, made up as game 1 of a doubleheader on May 5
    assert (makeup.us_date, makeup.game_number, makeup.scheduled_innings) == (date(2021, 5, 5), 1, 7)
    assert makeup.rescheduled_from == date(2021, 5, 4) and makeup.completed_us_date is None
    assert played[634003].game_number == 2
    suspended = played[634004]
    assert (suspended.us_date, suspended.completed_us_date) == (date(2021, 6, 1), date(2021, 6, 2))
    assert (suspended.away_score, suspended.home_score) == (2, 6)
    assert suspended.first_pitch_utc == datetime(2021, 6, 2, 2, 7, tzinfo=UTC)  # when it began, not when it resumed


def test_a_suspended_game_seen_after_it_ended_keeps_its_first_days_facts() -> None:
    """Afterwards MLB marks both listings Final, and both keep the first day as officialDate.
    This one was also finished in another park, as DET201905190 was (begun in Detroit, ended in Oakland)."""
    data = load("schedule_2021.json")
    for day in data["dates"]:
        for game in day["games"]:
            if game["gamePk"] == 634004:
                game["status"] = {"abstractGameState": "Final", "codedGameState": "F", "detailedState": "Final"}
                if day["date"] == "2021-06-02":
                    game["venue"] = {"id": 10, "name": "Oakland Coliseum"}
                    game["doubleHeader"], game["gameNumber"] = "Y", 1
    (game,) = [g for g in played_games(parse_schedule(data)) if g.game_pk == 634004]
    assert (game.us_date, game.completed_us_date, game.state) == (date(2021, 6, 1), date(2021, 6, 2), "final")
    assert (game.first_pitch_utc, game.day_night) == (datetime(2021, 6, 2, 2, 7, tzinfo=UTC), "night")
    assert (game.venue_id, game.game_number, game.away_score, game.home_score) == (1, 0, 2, 6)


def test_both_sources_give_the_same_rows_for_the_same_game(played: dict[int, ScheduledGame], retro: GameRows) -> None:
    mlb = mlb_rows(played, 634001, "NYA")
    gid = "NYA202104010"
    assert mlb.game_ids() == {gid}
    only_one_source = {"game_pk", "venue_id", "retro_park_id", "first_pitch_utc", "source", "retro_id", "day_night"}
    assert only(mlb.games, gid, only_one_source) == only(retro.games, gid, only_one_source)
    assert only(mlb.linescores, gid, set()) == only(retro.linescores, gid, set())
    assert only(mlb.lineups, gid, set()) == only(retro.lineups, gid, set())
    assert only(mlb.batting_lines, gid, {"retro_id"}) == only(retro.batting_lines, gid, {"retro_id"})
    assert only(mlb.pitching_lines, gid, {"retro_id"}) == only(retro.pitching_lines, gid, {"retro_id"})
    assert only(mlb.team_games, gid, {"double_plays"}) == only(retro.team_games, gid, {"double_plays"})
    game = mlb.games[0]
    assert (game["game_pk"], game["venue_id"], game["source"]) == (634001, 3313, "mlb")
    assert game["first_pitch_utc"] == datetime(2021, 4, 1, 23, 5, tzinfo=UTC)


def test_a_two_way_player_and_a_suspended_game(played: dict[int, ScheduledGame], retro: GameRows) -> None:
    mlb = mlb_rows(played, 634004, "ANA")
    game = mlb.games[0]
    assert game["game_id"] == "ANA202106010"  # dated the day it began, like Retrosheet
    assert game["completed_us_date"] == date(2021, 6, 2)
    angels = [s for s in mlb.lineups if s["team_id"] == 108]
    assert angels[2]["position"] == 10 and game["home_starter_id"] == angels[2]["player_id"]
    assert game["uses_dh"]
    twice = [p for p in mlb.pitching_lines if p["player_id"] == sample_player_ids()["seakt001"]]
    assert len(twice) == 1 and (twice[0]["seq"], twice[0]["outs"]) == (2, 3)
    assert 990000 not in mlb.players and 990001 not in mlb.players  # the bench players never played
    retro_angels = [s for s in retro.lineups if s["game_id"] == "ANA202106010" and s["team_id"] == 108]
    assert angels == retro_angels


def moved_game(reverse: bool) -> dict[str, Any]:
    """Baltimore's home game of May 1, 2015, moved to Tampa Bay's park: Baltimore still batted last."""
    game = {"gamePk": 9, "gameType": "R", "season": "2015", "officialDate": "2015-05-01",
            "gameDate": "2015-05-01T23:10:00Z", "doubleHeader": "N", "gameNumber": 1, "scheduledInnings": 9,
            "status": {"abstractGameState": "Final", "codedGameState": "F", "detailedState": "Final"},
            "teams": {"away": {"team": {"id": 139}, "score": 2}, "home": {"team": {"id": 110}, "score": 0}},
            "venue": {"id": 12, "name": "Tropicana Field"}, "reverseHomeAwayStatus": reverse}
    return {"dates": [{"date": "2015-05-01", "games": [game]}]}


def test_a_game_moved_to_the_other_teams_park_keeps_the_parks_team_as_home() -> None:
    (moved,) = parse_schedule(moved_game(reverse=True))
    assert (moved.away_team_id, moved.home_team_id, moved.away_score, moved.home_score) == (110, 139, 0, 2)
    assert moved.home_bats_first
    (usual,) = parse_schedule(moved_game(reverse=False))
    assert (usual.away_team_id, usual.home_team_id, usual.home_bats_first) == (139, 110, False)


def without(rows: list[dict[str, Any]], *columns: str) -> list[dict[str, Any]]:
    kept = [{k: v for k, v in row.items() if k not in columns} for row in rows]
    return sorted(kept, key=lambda r: sorted((k, str(v)) for k, v in r.items()))


def test_a_moved_games_box_score_is_read_from_the_other_half(played: dict[int, ScheduledGame]) -> None:
    game = played[634001]
    usual = mlb_rows(played, 634001, "NYA")
    moved = ScheduledGame(**{**game.__dict__, "away_team_id": game.home_team_id, "home_team_id": game.away_team_id,
                             "away_score": game.home_score, "home_score": game.away_score, "home_bats_first": True})
    rows = convert_game(moved, load("boxscore_634001.json"), load("linescore_634001.json"), "BOS")
    assert rows.game_ids() == {"BOS202104010"}
    for name in ("linescores", "batting_lines", "pitching_lines", "lineups"):  # each team keeps its own rows
        assert without(getattr(rows, name), "game_id") == without(getattr(usual, name), "game_id"), name
    assert without(rows.team_games, "game_id", "side") == without(usual.team_games, "game_id", "side")
    assert {r["team_id"]: r["side"] for r in rows.team_games} == {game.away_team_id: "home", game.home_team_id: "away"}
    (before,), (after,) = usual.games, rows.games
    assert (after["home_team_id"], after["home_runs"], after["home_starter_id"]) == (
        before["away_team_id"], before["away_runs"], before["away_starter_id"])
    assert after["home_bats_first"] and not before["home_bats_first"]


def test_names_come_from_the_box_score_or_from_people(played: dict[int, ScheduledGame]) -> None:
    ids = sample_player_ids()
    plain = mlb_rows(played, 634001, "NYA")
    assert plain.players[ids["nyaat001"]] == {"player_id": ids["nyaat001"], "retro_id": None, "name_first": "Test",
                                              "name_last": "Nya-A", "bats": None, "throws": None}
    people = mlb_api.parse_people(load("people.json"))
    rich = convert_game(played[634001], load("boxscore_634001.json"), load("linescore_634001.json"), "NYA", people)
    assert rich.players[ids["nyaat001"]]["bats"] == "L"
    assert rich.players[ids["nyact001"]]["bats"] == "B"  # MLB writes a switch hitter as S


def test_people_replies_turn_into_names_and_hands() -> None:
    people = mlb_api.parse_people(load("people.json"))
    ids = sample_player_ids()
    assert people[ids["nyaat001"]]["name_first"] == "Test"  # the name he goes by, not his full first name
    assert people[999_001]["bats"] is None and people[999_001]["throws"] == "R"


def test_an_unfinished_or_broken_game_is_refused(played: dict[int, ScheduledGame],
                                                 schedule: list[ScheduledGame]) -> None:
    upcoming = next(g for g in schedule if g.state == "scheduled")
    with pytest.raises(MlbDataError, match="isn't final"):
        convert_game(upcoming, {}, {}, "TEX")
    with pytest.raises(MlbDataError, match="no teams"):
        convert_game(played[634001], {"teams": {}}, load("linescore_634001.json"), "NYA")


def test_game_states() -> None:
    state = mlb_api.game_state
    assert state({"abstractGameState": "Final", "codedGameState": "F", "detailedState": "Final"}) == "final"
    assert state({"abstractGameState": "Final", "codedGameState": "O", "detailedState": "Game Over"}) == "final"
    assert state({"abstractGameState": "Final", "codedGameState": "D", "detailedState": "Postponed"}) == "postponed"
    assert state({"abstractGameState": "Final", "codedGameState": "C", "detailedState": "Cancelled"}) == "cancelled"
    assert state({"abstractGameState": "Live", "codedGameState": "I", "detailedState": "In Progress"}) == "live"
    assert state({"abstractGameState": "Preview", "codedGameState": "S", "detailedState": "Scheduled"}) == "scheduled"


def test_both_sources_fill_the_same_team_totals() -> None:
    mlb_columns = set(mlb_api.TEAM_BATTING_KEYS.values()) | set(mlb_api.TEAM_PITCHING_KEYS.values())
    assert mlb_columns | {"errors", "double_plays", "lob"} == set(retrosheet.TEAM_TOTALS.values())


class FakeSite:
    """Answers like the MLB Stats API, from the saved samples, and remembers each question."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, params: Any, timeout: float) -> Reply:
        params = dict(params or {})
        self.asked.append((url, params))
        path = url.split("/api/v1/", 1)[1]
        if path == "schedule":
            body: Any = load("schedule_2021.json")
        elif path.startswith("game/"):
            _, pk, kind = path.split("/")
            body = load(f"{kind}_{pk}.json")
        elif path == "people":
            wanted = [int(i) for i in params["personIds"].split(",")]
            body = {"people": [{"id": i, "lastName": f"P{i}", "firstName": "Test"} for i in wanted]}
        elif path == "teams":
            body = {"teams": [{"id": 147, "name": "New York Yankees", "league": {"id": 103}}]}
        elif path == "venues":
            body = {"venues": [{"id": 3313, "name": "Yankee Stadium"}]}
        elif path.startswith("seasons/"):  # the shape of MLB's reply, trimmed
            season = path.split("/")[1]
            body = {"seasons": [{"seasonId": "2027", "regularSeasonStartDate": "2027-03-24",
                                 "regularSeasonEndDate": "2027-09-26"}] if season == "2027" else []}
        else:
            return Reply(404, b"")
        return Reply(200, json.dumps(body).encode())


@pytest.fixture
def site() -> FakeSite:
    return FakeSite()


@pytest.fixture
def api(tmp_path: Path, site: FakeSite) -> MlbApi:
    fetcher = Fetcher(tmp_path / "raw", pause_seconds=0, transport=site, sleep=lambda s: None)
    return MlbApi(fetcher, "https://statsapi.mlb.com/api/v1/")


def test_a_finished_seasons_schedule_is_asked_for_once(api: MlbApi, site: FakeSite) -> None:
    games = api.season_schedule(2021, today=date(2026, 12, 21))
    again = api.season_schedule(2021, today=date(2026, 12, 21))
    assert games == again and len(site.asked) == 1
    url, params = site.asked[0]
    assert url == "https://statsapi.mlb.com/api/v1/schedule"
    assert params == {"sportId": "1", "startDate": "2021-02-01", "endDate": "2021-11-30", "gameType": "R,F,D,L,W"}
    assert (api.fetcher.cache_dir / "mlb" / "schedule" / "2021.json").exists()


def test_a_season_still_going_is_asked_for_again_later(api: MlbApi, site: FakeSite) -> None:
    api.season_schedule(2021, today=date(2021, 6, 1))
    path = api.fetcher.cache_dir / "mlb" / "schedule" / "2021.json"
    old = path.stat().st_mtime - 7 * 3600  # pretend the saved copy is 7 hours old
    os.utime(path, (old, old))
    api.season_schedule(2021, today=date(2021, 6, 1))
    assert len(site.asked) == 2


def test_game_rows_ask_for_the_box_score_line_score_and_people_once(api: MlbApi, site: FakeSite,
                                                                     played: dict[int, ScheduledGame]) -> None:
    teams = TeamCodes.load(REPO)
    rows = api.game_rows(played[634001], teams)
    api.game_rows(played[634001], teams)
    paths = [url.rsplit("/api/v1/", 1)[1] for url, _ in site.asked]
    assert paths == ["game/634001/boxscore", "game/634001/linescore", "people"]
    assert rows.game_ids() == {"NYA202104010"}
    assert rows.players[sample_player_ids()["nyaat001"]]["name_last"].startswith("P")


def test_the_athletics_code_follows_what_retrosheet_used(api: MlbApi, played: dict[int, ScheduledGame]) -> None:
    game = played[634001]
    oakland_home = ScheduledGame(**{**game.__dict__, "home_team_id": 133, "season": 2025,
                                    "us_date": date(2025, 4, 1)})
    teams = TeamCodes.load(REPO)
    rows = api.game_rows(oakland_home, teams, codes={133: "ATH"}, with_people=False)
    assert rows.game_ids() == {"ATH202504010"}


def test_people_are_asked_for_100_at_a_time(api: MlbApi, site: FakeSite) -> None:
    people = api.people(range(1, 251))
    assert len(people) == 250 and len(site.asked) == 3
    assert [len(params["personIds"].split(",")) for _, params in site.asked] == [100, 100, 50]


def test_teams_and_venues(api: MlbApi, site: FakeSite) -> None:
    assert api.teams(2021)[0]["id"] == 147
    assert api.venues([3313, 3313])[0]["name"] == "Yankee Stadium"
    assert site.asked[1][1] == {"venueIds": "3313", "hydrate": "location,fieldInfo,timezone"}


def test_from_config_uses_the_settings(config: Config) -> None:
    api = MlbApi.from_config(config)
    assert api.base_url == "https://statsapi.mlb.com/api/v1"
    assert api.fetcher.cache_dir == config.path("data/raw")


def test_a_called_off_games_status_keeps_mlbs_reason():
    from src.data.mlb_api import status_words

    assert status_words({"detailedState": "Postponed", "reason": "Rain"}) == "Postponed: Rain"
    assert status_words({"detailedState": "Suspended: Rain", "reason": "Rain"}) == "Suspended: Rain"
    assert status_words({"detailedState": "Final", "reason": "Rain"}) == "Final"
    assert status_words({"detailedState": "Postponed"}) == "Postponed"


def test_the_seasons_first_day_is_asked_fresh_each_time(api: MlbApi, site: FakeSite) -> None:
    assert api.season_start(2027) == date(2027, 3, 24)
    assert api.season_start(2027) == date(2027, 3, 24)
    assert len(site.asked) == 2  # never from a saved copy: a lockout can move the season
    assert site.asked[0] == ("https://statsapi.mlb.com/api/v1/seasons/2027", {"sportId": "1"})


def test_a_season_mlb_doesnt_describe_is_a_clear_error(api: MlbApi) -> None:
    with pytest.raises(MlbDataError, match="didn't say when the 2031 season starts"):
        api.season_start(2031)
