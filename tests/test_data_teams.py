"""Tests for src/data/teams.py: Retrosheet team codes and MLB team IDs."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.data.teams import TEAMS_FILE, TeamCodes, UnknownTeamError

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def teams() -> TeamCodes:
    return TeamCodes.load(REPO)


def test_every_season_has_30_teams_with_unique_ids(teams: TeamCodes) -> None:
    for season in range(2015, 2027):
        rows = [r for r in teams.rows if r.first_season <= season <= r.last_season]
        assert len({r.team_id for r in rows}) == 30, season
        leagues = {r.team_id: r.league for r in rows}
        assert sorted(leagues.values()).count("AL") == 15, season


def test_codes_turn_into_mlb_team_ids(teams: TeamCodes) -> None:
    assert teams.team_id("NYA", 2024) == 147
    assert teams.team_id(" nya ", 2015) == 147  # spaces and lower case are fine
    assert teams.team_id("CLE", 2021) == teams.team_id("CLE", 2022) == 114
    assert teams.describe("CLE", 2021).name == "Cleveland Indians"
    assert teams.describe("CLE", 2022).name == "Cleveland Guardians"


def test_the_athletics_keep_one_id_whatever_code_retrosheet_uses(teams: TeamCodes) -> None:
    assert teams.team_id("OAK", 2024) == 133
    for code in ("OAK", "ATH", "SAC"):
        assert teams.team_id(code, 2025) == 133
    assert not teams.knows("ATH", 2024)


def test_an_unknown_code_says_which_row_to_add(teams: TeamCodes) -> None:
    with pytest.raises(UnknownTeamError, match=r"'XYZ' in 2021.*teams\.csv"):
        teams.team_id("XYZ", 2021)
    with pytest.raises(UnknownTeamError):
        teams.describe("ALS", 2021)  # the All-Star teams aren't real teams


def test_code_for_prefers_the_code_retrosheet_really_used(teams: TeamCodes) -> None:
    assert teams.code_for(147, 2024) == "NYA"
    assert teams.code_for(133, 2024) == "OAK"
    assert teams.code_for(133, 2025) == "OAK"  # the first listed code, until the data says otherwise
    assert teams.code_for(133, 2025, seen={133: "ATH"}) == "ATH"
    assert teams.code_for(147, 2031) == "NYA"  # a season newer than the file: the latest code we know
    with pytest.raises(UnknownTeamError, match="999"):
        teams.code_for(999, 2024)


def test_a_missing_file_explains_how_to_get_it_back(tmp_path: Path) -> None:
    with pytest.raises(UnknownTeamError, match=f"git checkout {TEAMS_FILE}"):
        TeamCodes.load(tmp_path)


@pytest.mark.parametrize("name, team_id", [
    ("St.Louis Cardinals", 138),  # the free 2025 odds set's spelling
    ("St. Louis Cardinals", 138),
    ("Athletics", 133),
    ("Oakland Athletics", 133),
    ("Cleveland Indians", 114),  # an old name still works
    ("Cleveland Guardians", 114),
    ("LA Angels", 108),  # an ending only one team has
    ("Boston Red Sox", 111),
    ("chicago white sox", 145),
    ("Toronto Blue Jays", 141),
])
def test_odds_sources_team_names_turn_into_mlb_team_ids(teams: TeamCodes, name: str, team_id: int) -> None:
    from src.data.teams import TeamNames

    assert TeamNames(teams).team_id(name) == team_id


def test_a_name_that_fits_no_team_or_two_teams_gives_none(teams: TeamCodes) -> None:
    from src.data.teams import TeamNames

    names = TeamNames(teams)
    assert names.team_id("Sox") is None  # Red Sox or White Sox?
    assert names.team_id("Springfield Isotopes") is None
    assert names.team_id("") is None


def test_short_names_for_the_messages(teams: TeamCodes) -> None:
    assert teams.short_name(111, 2026) == "Red Sox" and teams.short_name(141, 2026) == "Blue Jays"
    assert teams.short_name(114, 2021) == "Indians" and teams.short_name(114, 2022) == "Guardians"
    assert teams.short_name(133, 2024) == teams.short_name(133, 2025) == "Athletics"
    assert teams.short_name(147, 2030) == "Yankees"  # a season the file doesn't list yet: the latest name
    assert teams.short_name(999, 2026) == "team 999"
    names = {teams.short_name(r.team_id, 2026) for r in teams.rows if r.first_season <= 2026 <= r.last_season}
    assert len(names) == 30  # no two teams share a short name
