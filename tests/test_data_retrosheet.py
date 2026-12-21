"""Tests for src/data/retrosheet.py, on a small made-up season in Retrosheet's CSV layout.

tests/samples/retrosheet_2021/ holds six games (see its README.md): a single game, a
7-inning doubleheader whose second game went to extra innings, a suspended game with a
two-way player, an All-Star game (left out) and a World Series game.
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest

from src.config import Config
from src.data import retrosheet
from src.data.fetch import Fetcher, Reply
from src.data.retrosheet import RetrosheetFormatError, classify_game_type, provisional_id, read_season
from src.data.tables import GameRows
from src.data.teams import TeamCodes, UnknownTeamError

REPO = Path(__file__).resolve().parent.parent
SAMPLE = REPO / "tests" / "samples" / "retrosheet_2021"
UNLINKED = "seaht001"  # a Seattle batter the ID map doesn't know yet

Rows = list[dict[str, str]]


def read_csv(name: str) -> tuple[list[str], Rows]:
    with (SAMPLE / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def make_zip(
    folder: Path,
    edit: dict[str, Callable[[list[str], Rows], tuple[list[str], Rows]]] | None = None,
    prefix: str = "",
    leave_out: tuple[str, ...] = (),
    encoding: str = "utf-8",
) -> Path:
    """Zip the sample CSV files, after any edits, like Retrosheet's season download."""
    path = folder / "2021csvs.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for name in retrosheet.SEASON_FILES:
            if name in leave_out:
                continue
            columns, rows = read_csv(name)
            if edit and name in edit:
                columns, rows = edit[name](columns, rows)
            text = io.StringIO()
            writer = csv.DictWriter(text, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
            archive.writestr(f"{prefix}{name}.csv", text.getvalue().encode(encoding))
    return path


def player_ids() -> dict[str, int]:
    """MLB IDs for every sample player but one."""
    _, people = read_csv("allplayers")
    ids = sorted({p["id"] for p in people} - {UNLINKED})
    return {retro_id: 900_001 + n for n, retro_id in enumerate(ids)}


@pytest.fixture(scope="module")
def teams() -> TeamCodes:
    return TeamCodes.load(REPO)


@pytest.fixture(scope="module")
def season(tmp_path_factory: pytest.TempPathFactory, teams: TeamCodes) -> GameRows:
    return read_season(make_zip(tmp_path_factory.mktemp("zip")), 2021, teams, player_ids())


def by_game(season: GameRows) -> dict[str, dict]:
    return {game["game_id"]: game for game in season.games}


def test_reads_each_game_with_its_type_number_and_innings(season: GameRows) -> None:
    games = by_game(season)
    assert list(games) == ["NYA202104010", "SLN202105051", "SLN202105052", "ANA202106010", "HOU202110260"]
    assert season.skipped == {"allstar": 1}

    single = games["NYA202104010"]
    assert single["us_date"] == date(2021, 4, 1)
    assert (single["game_number"], single["game_type"], single["scheduled_innings"]) == (0, "R", 9)
    assert (single["away_team_id"], single["home_team_id"]) == (111, 147)  # BOS at NYA
    assert (single["away_runs"], single["home_runs"]) == (3, 5)
    assert single["innings_played"] == 9  # the Yankees, ahead, didn't bat in the 9th
    assert single["uses_dh"] and single["extra_runner_rule"] and single["day_night"] == "night"
    assert single["retro_park_id"] == "NYC21" and single["completed_us_date"] is None
    assert single["source"] == "retrosheet" and single["game_pk"] is None


def test_a_7_inning_doubleheader_with_extra_innings(season: GameRows) -> None:
    games = by_game(season)
    first, second = games["SLN202105051"], games["SLN202105052"]
    assert (first["game_number"], second["game_number"]) == (1, 2)
    assert first["us_date"] == second["us_date"] == date(2021, 5, 5)
    assert first["scheduled_innings"] == second["scheduled_innings"] == 7
    assert first["innings_played"] == 7
    assert second["innings_played"] == 9  # two extra innings
    assert (second["away_runs"], second["home_runs"]) == (4, 5)
    assert not first["uses_dh"] and first["day_night"] == "day"


def test_postseason_and_suspended_games(season: GameRows) -> None:
    games = by_game(season)
    world_series = games["HOU202110260"]
    assert world_series["game_type"] == "W"
    assert not world_series["extra_runner_rule"]  # no runner on second in postseason extra innings
    assert retrosheet.has_postseason(season)
    suspended = games["ANA202106010"]
    assert suspended["us_date"] == date(2021, 6, 1)
    assert suspended["completed_us_date"] == date(2021, 6, 2)  # its result is known only after this day


def test_runs_by_inning_add_up_to_the_final_score(season: GameRows) -> None:
    for game in season.games:
        for side in ("away", "home"):
            team_id = game[f"{side}_team_id"]
            innings = [r for r in season.linescores if r["game_id"] == game["game_id"] and r["team_id"] == team_id]
            assert sum(r["runs"] for r in innings) == game[f"{side}_runs"], (game["game_id"], side)
    yankees = [r for r in season.linescores if r["game_id"] == "NYA202104010" and r["team_id"] == 147]
    assert [r["inning"] for r in yankees] == list(range(1, 9))  # no row for the 9th they didn't bat in


def test_team_totals_and_results(season: GameRows) -> None:
    totals = {(t["game_id"], t["side"]): t for t in season.team_games}
    assert len(totals) == 10
    home = totals[("NYA202104010", "home")]
    assert (home["team_id"], home["opponent_id"], home["runs"], home["won"]) == (147, 111, 5, True)
    assert totals[("NYA202104010", "away")]["won"] is False
    assert home["p_outs"] == 27 and home["errors"] == 0 and home["lob"] == 6
    assert totals[("SLN202105052", "away")]["p_outs"] == 26  # the walk-off came with one out


def test_two_starting_pitchers_and_two_lineups_per_game(season: GameRows) -> None:
    ids = player_ids()
    for game in season.games:
        assert game["away_starter_id"] and game["home_starter_id"], game["game_id"]
        slots = [s for s in season.lineups if s["game_id"] == game["game_id"]]
        assert len(slots) == 18
        assert {s["batting_order"] for s in slots} == set(range(1, 10))
    no_dh = [s for s in season.lineups if s["game_id"] == "SLN202105051" and s["team_id"] == 138]
    assert no_dh[-1]["position"] == 1  # without a DH the pitcher bats ninth
    assert by_game(season)["SLN202105051"]["home_starter_id"] == no_dh[-1]["player_id"]
    assert by_game(season)["NYA202104010"]["home_starter_id"] == ids["nyajt001"]  # pitched, didn't bat


def test_a_two_way_player_is_the_starting_pitcher_and_the_dh(season: GameRows) -> None:
    angels = [s for s in season.lineups if s["game_id"] == "ANA202106010" and s["team_id"] == 108]
    third = angels[2]
    assert third["position"] == 10  # listed as the DH, though he also pitched
    assert by_game(season)["ANA202106010"]["home_starter_id"] == third["player_id"]


def test_official_numbers_are_kept_when_retrosheet_lists_two(season: GameRows) -> None:
    _, lines = read_csv("batting")
    versions = [r for r in lines if r["gid"] == "NYA202104010" and r["id"] == "nyaet001"]
    assert {r["stattype"] for r in versions} == {"value", "official"}
    official = next(r for r in versions if r["stattype"] == "official")
    kept = [b for b in season.batting_lines if b["game_id"] == "NYA202104010" and b["retro_id"] == "nyaet001"]
    assert len(kept) == 1 and kept[0]["h"] == int(official["b_h"])


def test_batting_and_pitching_lines(season: GameRows) -> None:
    batting = [b for b in season.batting_lines if b["game_id"] == "NYA202104010"]
    assert len(batting) == 18
    leadoff = next(b for b in batting if b["retro_id"] == "nyaat001")
    assert (leadoff["lineup_pos"], leadoff["seq"], leadoff["pa"], leadoff["sb"]) == (1, 1, 4, 1)
    assert next(b for b in batting if b["retro_id"] == "nyact001")["is_dh"]
    pitching = sorted((p for p in season.pitching_lines if p["game_id"] == "NYA202104010" and p["team_id"] == 147),
                      key=lambda p: p["seq"])
    assert [p["seq"] for p in pitching] == [1, 2, 3]
    assert sum(p["outs"] for p in pitching) == 27
    assert pitching[0]["win"] and pitching[-1]["save"] and not pitching[0]["loss"]


def test_a_pitcher_who_came_back_gets_one_line_with_both_parts(season: GameRows) -> None:
    lines = [p for p in season.pitching_lines if p["game_id"] == "ANA202106010" and p["retro_id"] == "seakt001"]
    assert len(lines) == 1
    assert (lines[0]["seq"], lines[0]["outs"], lines[0]["bf"]) == (2, 3, 3)
    assert any("seakt001 pitched twice" in p for p in season.problems)


def test_a_player_missing_from_the_id_map_gets_a_temporary_id(season: GameRows) -> None:
    temporary = season.unmapped_players[UNLINKED]
    assert temporary < 0 and temporary == provisional_id(UNLINKED)
    assert season.players[temporary]["name_last"] == "Sea-H"
    assert any(b["player_id"] == temporary for b in season.batting_lines)
    assert list(season.unmapped_players) == [UNLINKED]


def test_players_come_with_names_and_hands_only_from_kept_games(season: GameRows) -> None:
    ids = player_ids()
    leadoff = season.players[ids["nyaat001"]]
    assert leadoff == {"player_id": ids["nyaat001"], "retro_id": "nyaat001", "name_first": "Test",
                       "name_last": "Nya-A", "bats": "L", "throws": "L"}
    assert season.players[ids["nyact001"]]["bats"] == "B"
    assert not any(p["retro_id"].startswith(("als", "nls")) for p in season.players.values())  # All-Star only
    playing = {b["player_id"] for b in season.batting_lines} | {p["player_id"] for p in season.pitching_lines}
    assert set(season.players) == playing


def test_counts_and_team_codes(season: GameRows) -> None:
    assert season.counts()["games"] == 5
    assert season.counts()["lineups"] == 90
    assert season.team_codes[147] == "NYA" and len(season.team_codes) == 8


def test_member_files_can_sit_in_a_folder_inside_the_zip(tmp_path: Path, teams: TeamCodes) -> None:
    path = make_zip(tmp_path, prefix="2021csvs/2021")
    assert len(read_season(path, 2021, teams, player_ids()).games) == 5


def test_older_files_with_accented_names_are_read(tmp_path: Path, teams: TeamCodes) -> None:
    def accent(columns: list[str], rows: Rows) -> tuple[list[str], Rows]:
        for row in rows:
            if row["id"] == "nyaat001":
                row["last"] = "Peña"
        return columns, rows

    path = make_zip(tmp_path, edit={"allplayers": accent}, encoding="latin-1")
    rows = read_season(path, 2021, teams, player_ids())
    assert rows.players[player_ids()["nyaat001"]]["name_last"] == "Peña"


def test_a_file_covering_many_seasons_keeps_only_the_one_asked_for(tmp_path: Path, teams: TeamCodes) -> None:
    def add_2020_game(columns: list[str], rows: Rows) -> tuple[list[str], Rows]:
        old = dict(rows[0], gid="NYA202008010", date="20200801", season="2020")
        return columns, [old, *rows]

    path = make_zip(tmp_path, edit={"gameinfo": add_2020_game})
    rows = read_season(path, 2021, teams, player_ids(), many_seasons=True)
    assert "NYA202008010" not in rows.game_ids() and len(rows.games) == 5
    assert not rows.problems or all("2020" not in p for p in rows.problems)
    kept_anyway = read_season(path, 2021, teams, player_ids())  # a season file: noted as odd, not dropped
    assert "NYA202008010" in kept_anyway.game_ids()
    assert any("outside the 2021 season" in p for p in kept_anyway.problems)


def test_an_unknown_team_code_stops_and_says_what_to_add(tmp_path: Path, teams: TeamCodes) -> None:
    def rename(columns: list[str], rows: Rows) -> tuple[list[str], Rows]:
        rows[0]["visteam"] = "XYZ"
        return columns, rows

    with pytest.raises(UnknownTeamError, match=r"XYZ in 2021.*teams\.csv"):
        read_season(make_zip(tmp_path, edit={"gameinfo": rename}), 2021, teams, player_ids())


def test_a_new_game_type_stops_instead_of_guessing(tmp_path: Path, teams: TeamCodes) -> None:
    def retype(columns: list[str], rows: Rows) -> tuple[list[str], Rows]:
        rows[0]["gametype"] = "mystery"
        return columns, rows

    with pytest.raises(RetrosheetFormatError, match="'mystery' is new"):
        read_season(make_zip(tmp_path, edit={"gameinfo": retype}), 2021, teams, player_ids())


def test_a_missing_column_points_to_retrosheets_column_list(tmp_path: Path, teams: TeamCodes) -> None:
    def drop(columns: list[str], rows: Rows) -> tuple[list[str], Rows]:
        return [c for c in columns if c != "gametype"], rows

    with pytest.raises(RetrosheetFormatError, match=r"no column gametype.*csvcontents"):
        read_season(make_zip(tmp_path, edit={"gameinfo": drop}), 2021, teams, player_ids())


def test_a_missing_file_lists_what_the_zip_holds(tmp_path: Path, teams: TeamCodes) -> None:
    with pytest.raises(RetrosheetFormatError, match=r"no pitching\.csv.*gameinfo\.csv"):
        read_season(make_zip(tmp_path, leave_out=("pitching",)), 2021, teams, player_ids())


def test_odd_numbers_and_dates_are_explained() -> None:
    assert retrosheet._int("3.0") == 3 and retrosheet._int(" ") is None
    with pytest.raises(RetrosheetFormatError, match="'abc' where a number"):
        retrosheet._int("abc")
    assert retrosheet._date("20210401") == date(2021, 4, 1)
    with pytest.raises(RetrosheetFormatError, match="can't read"):
        retrosheet._date("April 1")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("regular", "R"), ("playoff", "R"), ("Tiebreaker", "R"), ("allstar", None), ("All-Star", None),
        ("exhibition", None), ("worldseries", "W"), ("lcs", "L"), ("League Championship", "L"),
        ("divisionseries", "D"), ("wildcard", "F"), ("postseason", "P"),
    ],
)
def test_game_types(raw: str, expected: str | None) -> None:
    assert classify_game_type(raw) == expected


def test_temporary_ids_are_negative_and_stable() -> None:
    assert provisional_id("abcde001") == provisional_id("abcde001") < 0
    assert provisional_id("abcde001") != provisional_id("abcde002")


def test_a_season_downloads_once_then_comes_from_the_cache(tmp_path: Path, config: Config) -> None:
    body = make_zip(tmp_path).read_bytes()
    asked: list[str] = []

    def transport(url: str, params: object, timeout: float) -> Reply:
        asked.append(url)
        return Reply(200, body)

    fetcher = Fetcher(tmp_path / "raw", pause_seconds=0, transport=transport, sleep=lambda s: None)
    first = retrosheet.download_season(fetcher, config, 2021)
    second = retrosheet.download_season(fetcher, config, 2021)
    assert first == second == tmp_path / "raw" / "retrosheet" / "2021csvs.zip"
    assert asked == ["https://www.retrosheet.org/downloads/2021/2021csvs.zip"]
    retrosheet.download_postseason(fetcher, config)
    retrosheet.download_postseason(fetcher, config)
    assert asked[1:] == ["https://www.retrosheet.org/downloads/postseason.zip"]
