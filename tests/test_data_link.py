"""Tests for src/data/link.py: matching Retrosheet's games to MLB's game IDs."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from sqlalchemy.orm import Session

from src.config import Config
from src.data import link
from src.data.link import apply_links, link_games, save_links, stored_games
from src.data.mlb_api import ScheduledGame, parse_schedule, played_games
from src.data.retrosheet import read_season
from src.data.tables import Game, GameRows, replace_season
from src.data.teams import TeamCodes
from src.db import open_databases
from src.timeutil import UTC
from tests.helpers import REPO, SAMPLES, make_retrosheet_zip, sample_player_ids

D = date(2021, 6, 1)


def ours(gid: str, us_date: date, home: int, away: int, number: int = 0, score: tuple[int, int] = (2, 3),
         game_type: str = "R", venue: int | None = None, park: str = "XXX01") -> dict[str, Any]:
    return {"game_id": gid, "season": us_date.year, "us_date": us_date, "home_team_id": home, "away_team_id": away,
            "game_number": number, "away_runs": score[0], "home_runs": score[1], "game_type": game_type,
            "game_pk": None, "venue_id": venue, "first_pitch_utc": None, "completed_us_date": None,
            "neutral_site": None, "retro_park_id": park}


def theirs(pk: int, us_date: date, home: int, away: int, number: int = 0, score: tuple[int, int] = (2, 3),
           game_type: str = "R", venue: int = 3313, completed: date | None = None) -> ScheduledGame:
    return ScheduledGame(
        game_pk=pk, game_type=game_type, season=us_date.year, us_date=us_date,
        first_pitch_utc=datetime(us_date.year, us_date.month, us_date.day, 23, number, tzinfo=UTC),
        state="final", status="Final", away_team_id=away, home_team_id=home, away_score=score[0],
        home_score=score[1], venue_id=venue, venue_name="A park", game_number=number,
        double_header="N" if number == 0 else "Y", day_night="night", scheduled_innings=9, completed_us_date=completed,
    )


def test_the_made_up_season_links_to_the_made_up_schedule(tmp_path: Any) -> None:
    season: GameRows = read_season(make_retrosheet_zip(tmp_path), 2021, TeamCodes.load(REPO), sample_player_ids())
    schedule = played_games(parse_schedule(json.loads((SAMPLES / "mlb" / "schedule_2021.json").read_text())))
    result = link_games(season.games, schedule)
    assert {gid: g.game_pk for gid, g in result.links.items()} == {
        "NYA202104010": 634001, "SLN202105051": 634002, "SLN202105052": 634003, "ANA202106010": 634004,
        "HOU202110260": 634006,
    }
    assert result.notes == [] and result.retro_only == [] and result.mlb_only == []
    assert result.summary() == "5 linked, 0 only in Retrosheet, 0 only in MLB's schedule, 0 notes"


def test_doubleheader_numbers_that_differ_are_paired_in_order() -> None:
    games = [ours("NYA202106011", D, 147, 111, 1), ours("NYA202106012", D, 147, 111, 2, score=(5, 1))]
    schedule = [theirs(2, D, 147, 111, 0, score=(5, 1)), theirs(1, D, 147, 111, 0)]
    schedule = [ScheduledGame(**{**g.__dict__, "first_pitch_utc": datetime(2021, 6, 1, 17 + 4 * (g.game_pk - 1),
                                                                            tzinfo=UTC)}) for g in schedule]
    result = link_games(games, schedule)
    assert {gid: g.game_pk for gid, g in result.links.items()} == {"NYA202106011": 1, "NYA202106012": 2}
    assert len(result.notes) == 2 and "by date and home team" in result.notes[0]


def test_a_game_dated_differently_matches_on_teams_and_score() -> None:
    result = link_games([ours("ANA202106010", D, 108, 136, score=(2, 6))],
                        [theirs(9, date(2021, 6, 2), 108, 136, score=(2, 6))])
    assert result.links["ANA202106010"].game_pk == 9
    assert "by teams and score, dated 2021-06-02 at MLB" in result.notes[0]


def test_a_game_with_home_and_away_swapped_still_links() -> None:
    result = link_games([ours("SEA202009250", D, 136, 137, score=(4, 7))],
                        [theirs(5, D, 137, 136, score=(7, 4), venue=2395)])
    assert result.links["SEA202009250"].game_pk == 5
    assert result.notes == ["SEA202009250: matched to MLB game 5 with home and away swapped"]


def test_games_left_over_are_listed_and_a_different_score_is_noted() -> None:
    games = [ours("NYA202106010", D, 147, 111, score=(2, 3)), ours("BOS202106010", D, 111, 147)]
    schedule = [theirs(1, D, 147, 111, score=(2, 4)), theirs(2, date(2021, 6, 20), 138, 112)]
    result = link_games(games, schedule)
    assert list(result.links) == ["NYA202106010"]
    assert result.notes == ["NYA202106010: Retrosheet's score (2, 3) differs from MLB's (2, 4)"]
    assert result.retro_only == ["BOS202106010"]
    assert [g.game_pk for g in result.mlb_only] == [2]


def test_linking_copies_mlbs_facts_and_marks_neutral_sites() -> None:
    games = [ours(f"NYA2021060{d}0", date(2021, 6, d), 147, 111) for d in range(1, 4)]
    games.append(ours("NYA202106040", date(2021, 6, 4), 147, 111, game_type="P"))
    games.append(ours("NYA202106050", date(2021, 6, 5), 147, 111, game_type="R"))
    schedule = [theirs(d, date(2021, 6, d), 147, 111) for d in range(1, 4)]
    schedule.append(theirs(4, date(2021, 6, 4), 147, 111, game_type="W", venue=5000, completed=date(2021, 6, 6)))
    schedule.append(theirs(5, date(2021, 6, 5), 147, 111, game_type="F"))
    result = link_games(games, schedule)
    apply_links(games, result, 10)
    assert games[0]["game_pk"] == 1 and games[0]["venue_id"] == 3313
    assert games[0]["first_pitch_utc"] == datetime(2021, 6, 1, 23, 0, tzinfo=UTC)
    assert games[3]["game_type"] == "W" and games[3]["completed_us_date"] == date(2021, 6, 6)
    assert games[4]["game_type"] == "F"
    assert result.notes == ["NYA202106050: game type R here, F at MLB; MLB's is kept"]
    assert [g["neutral_site"] for g in games] == [False, False, False, True, False]


def test_sources_that_disagree_on_who_batted_first_get_a_note() -> None:
    games = [{**ours(f"TBA2015050{d}0", date(2015, 5, d), 139, 110), "home_bats_first": True} for d in (1, 2)]
    flagged = ScheduledGame(**{**theirs(1, date(2015, 5, 1), 139, 110).__dict__, "home_bats_first": True})
    result = link_games(games, [flagged, theirs(2, date(2015, 5, 2), 139, 110)])
    assert len(result.links) == 2  # MLB's flagged game was already swapped back by parse_schedule()
    apply_links(games, result, 10)
    assert result.notes == ["TBA201505020: Retrosheet says the home team batted first, MLB says last; "
                            "Retrosheet's is kept"]


def test_links_are_saved_and_can_be_redone(config: Config) -> None:
    rows = GameRows(2021)
    for d in (1, 2):
        rows.games.append({**ours(f"NYA2021060{d}0", date(2021, 6, d), 147, 111), "game_pk": None,
                           "scheduled_innings": 9, "innings_played": 9, "uses_dh": True, "extra_runner_rule": True,
                           "home_bats_first": False, "away_starter_id": None, "home_starter_id": None,
                           "day_night": "night", "source": "retrosheet"})
    dbs = open_databases(config)
    try:
        with Session(dbs.history) as session, session.begin():
            replace_season(session, rows)
        for first, second in ((1, 2), (2, 1)):  # the second time the two game IDs trade places
            with Session(dbs.history) as session, session.begin():
                games = stored_games(session, 2021)
                schedule = [theirs(first, date(2021, 6, 1), 147, 111), theirs(second, date(2021, 6, 2), 147, 111)]
                apply_links(games, link_games(games, schedule), 10)
                assert save_links(session, games) == 2
            with Session(dbs.history) as session:
                saved = {g["game_id"]: g["game_pk"] for g in stored_games(session, 2021)}
                assert saved == {"NYA202106010": first, "NYA202106020": second}
                assert stored_games(session, 2021)[0]["first_pitch_utc"].tzinfo is not None
    finally:
        dbs.dispose()


def test_the_link_columns_exist_in_the_games_table() -> None:
    assert set(link.LINK_COLUMNS) <= set(Game.__table__.columns.keys())
