"""The parity test: 20 real 2026 games, read from Retrosheet and from the MLB Stats API, give identical features.

History comes from Retrosheet; this season's games come from MLB's box scores (the results job).
Both go through one internal format (src/data/tables.py), so a feature must come out the same
whichever source a game came from. tests/samples/parity/ holds the 20 games from both sources
(README.md there says which games and how they were saved). Each game's features are built from
the games before it in the set, so every box-score number the features read is compared.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from src.data.link import apply_links, link_games, save_links, stored_games
from src.data.mlb_api import convert_game, parse_people, parse_schedule, played_games
from src.data.retrosheet import read_season
from src.data.starters_live import schedule_homes
from src.data.tables import GameRows, replace_season, save_players
from src.data.teams import TeamCodes
from src.db import open_databases
from src.features.build import make_groups
from src.features.timeline import load_history, walk
from tests.helpers import REPO

SAMPLES = REPO / "tests" / "samples" / "parity"
SEASON = 2026
GAME_COLUMNS = ("game_pk", "us_date", "game_number", "game_type", "away_team_id", "home_team_id", "venue_id",
                "neutral_site", "first_pitch_utc", "scheduled_innings", "innings_played", "uses_dh",
                "extra_runner_rule", "away_runs", "home_runs", "away_starter_id", "home_starter_id")


def schedule() -> list[Any]:
    return played_games(parse_schedule(json.loads((SAMPLES / "schedule_2026.json").read_text(encoding="utf-8"))))


def retrosheet_rows(teams: TeamCodes) -> GameRows:
    with (SAMPLES / "player_ids.csv").open(encoding="utf-8", newline="") as handle:
        ids = {row["retro_id"]: int(row["mlbam_id"]) for row in csv.DictReader(handle)}
    return read_season(SAMPLES / "2026csvs.zip", SEASON, teams, ids)


def mlb_rows(teams: TeamCodes, codes: dict[int, str]) -> GameRows:
    people = parse_people(json.loads((SAMPLES / "mlb" / "people.json").read_text(encoding="utf-8")))
    rows = GameRows(SEASON)
    games = schedule()
    homes = schedule_homes(games, 3)
    for game in games:
        box = json.loads((SAMPLES / "mlb" / f"boxscore_{game.game_pk}.json").read_text(encoding="utf-8"))
        line = json.loads((SAMPLES / "mlb" / f"linescore_{game.game_pk}.json").read_text(encoding="utf-8"))
        one = convert_game(game, box, line, teams.code_for(game.home_team_id, SEASON, codes), people)
        parks = homes.get((SEASON, game.home_team_id))
        for row in one.games:  # as the results job does: a neutral site from the season's schedule
            row["neutral_site"] = bool(parks) and game.venue_id is not None and game.venue_id not in parks
        rows.merge(one)
        rows.players.update(one.players)
    return rows


def save(engine: Any, rows: GameRows, link: bool) -> None:
    with Session(engine) as session, session.begin():
        replace_season(session, rows)
        save_players(session, rows.players.values())
        if link:  # what the backfill does for Retrosheet's games: MLB's game ID, park and first pitch
            games = stored_games(session, SEASON)
            result = link_games(games, schedule())
            apply_links(games, result, 3)
            save_links(session, games)


def features(engine: Any, settings: Any) -> dict[str, dict[str, Any]]:
    results, lookups = load_history(engine)
    return {game.game_id: values for game, values in walk(results, [r.info for r in results],
                                                          make_groups(settings, lookups))}


@pytest.fixture(scope="module")
def both(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    from src.config import load_config
    from tests.conftest import FAKE_SECRETS

    root = tmp_path_factory.mktemp("parity")
    (root / "config").mkdir()
    for name in ("settings.toml", "secrets.example.toml"):
        (root / "config" / name).write_text((REPO / "config" / name).read_text(encoding="utf-8"), encoding="utf-8")
    (root / "config" / "secrets.toml").write_text(FAKE_SECRETS, encoding="utf-8")
    teams = TeamCodes.load(REPO)
    retro = retrosheet_rows(teams)
    mlb = mlb_rows(teams, dict(retro.team_codes))
    out: dict[str, Any] = {"retro": retro, "mlb": mlb}
    for name, rows, link in (("retro", retro, True), ("mlb", mlb, False)):
        folder = root / name
        (folder / "config").mkdir(parents=True)
        for item in (root / "config").iterdir():
            (folder / "config" / item.name).write_text(item.read_text(encoding="utf-8"), encoding="utf-8")
        config = load_config(folder, environ={})
        dbs = open_databases(config)
        try:
            save(dbs.history, rows, link)
            out[f"{name}_features"] = features(dbs.history, config.settings)
            with Session(dbs.history) as session:
                out[f"{name}_games"] = {g["game_id"]: g for g in stored_games(session, SEASON)}
        finally:
            dbs.dispose()
    return out


def test_the_samples_hold_20_games_from_both_sources(both: dict[str, Any]) -> None:
    assert len(both["retro"].games) == len(both["mlb"].games) == 20
    assert both["retro"].game_ids() == both["mlb"].game_ids()
    assert both["retro"].unmapped_players == {}  # every Retrosheet player has his MLB ID


def test_each_game_has_the_same_facts_from_both_sources(both: dict[str, Any]) -> None:
    for game_id, retro in sorted(both["retro_games"].items()):
        mlb = both["mlb_games"][game_id]
        different = {c: (retro[c], mlb[c]) for c in GAME_COLUMNS if retro[c] != mlb[c]}
        assert not different, f"{game_id}: {different}"


def same(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, float) and math.isnan(a):
        return isinstance(b, float) and math.isnan(b)
    return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-12)


def test_every_feature_is_identical_whichever_source_the_games_came_from(both: dict[str, Any]) -> None:
    retro, mlb = both["retro_features"], both["mlb_features"]
    assert set(retro) == set(mlb) and len(retro) == 20
    differences = []
    for game_id in sorted(retro):
        assert set(retro[game_id]) == set(mlb[game_id])
        differences += [f"{game_id} {name}: Retrosheet {value!r}, MLB {mlb[game_id][name]!r}"
                        for name, value in sorted(retro[game_id].items()) if not same(value, mlb[game_id][name])]
    assert not differences, "\n".join(differences[:40])
    filled = sum(1 for values in retro.values() for v in values.values() if v is not None)
    assert filled > 20 * 30  # the later games really have numbers to compare, not just blanks


def test_the_comparison_would_see_one_changed_strikeout(both: dict[str, Any], tmp_path: Path) -> None:
    """A check on the check: one strikeout more for one pitcher in game 1 must show up in later features."""
    from src.config import load_config
    from tests.conftest import FAKE_SECRETS

    rows = mlb_rows(TeamCodes.load(REPO), dict(both["retro"].team_codes))
    first = min(rows.games, key=lambda g: (g["us_date"], g["game_id"]))["game_id"]
    line = next(p for p in rows.pitching_lines if p["game_id"] == first and p["seq"] == 1)
    line["k"] += 1
    (tmp_path / "config").mkdir()
    for name in ("settings.toml", "secrets.example.toml"):
        (tmp_path / "config" / name).write_text((REPO / "config" / name).read_text(encoding="utf-8"),
                                                encoding="utf-8")
    (tmp_path / "config" / "secrets.toml").write_text(FAKE_SECRETS, encoding="utf-8")
    config = load_config(tmp_path, environ={})
    dbs = open_databases(config)
    try:
        save(dbs.history, rows, link=False)
        changed = features(dbs.history, config.settings)
    finally:
        dbs.dispose()
    retro = both["retro_features"]
    moved = [(g, n) for g in retro for n, v in retro[g].items() if not same(v, changed[g][n])]
    assert moved and all("k_rate" in name or "game_score" in name or "fip" in name for _, name in moved)


def test_the_samples_are_small() -> None:
    assert sum(p.stat().st_size for p in Path(SAMPLES).rglob("*") if p.is_file()) < 2_000_000
