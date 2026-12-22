"""Make the parity test's samples: 20 real 2026 games, from Retrosheet and from the MLB Stats API.

Run once, by hand, from the repo folder, on a copy of the project that already has 2026 in data/mlb.db
(python manage.py backfill) and Retrosheet's 2026 zip in data/raw/retrosheet/:

    python tests/samples/parity/make_samples.py --data-root C:/path/to/project

It reads the 20 games' rows out of Retrosheet's 2026csvs.zip, asks MLB (politely, through the
project's own cached client) for their box scores, line scores and players, keeps only the parts
our readers use, and writes everything into tests/samples/parity/. The tests never go online.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sqlite3
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from src.config import load_config  # noqa: E402
from src.data import players  # noqa: E402
from src.data.fetch import Fetcher  # noqa: E402
from src.data.mlb_api import MlbApi, parse_schedule  # noqa: E402
from src.data.retrosheet import SEASON_FILES  # noqa: E402

# Every game the Yankees and Red Sox played from May 1 to May 11, 2026: two extra-inning games,
# a National League park and a series in Baltimore.
GAME_IDS = [
    "BOS202605010", "NYA202605010", "BOS202605020", "NYA202605020", "BOS202605030", "NYA202605030",
    "DET202605040", "NYA202605040", "DET202605050", "NYA202605050", "DET202605060", "NYA202605060",
    "BOS202605070", "NYA202605070", "BOS202605080", "MIL202605080", "MIL202605090", "BOS202605100",
    "MIL202605100", "BAL202605110",
]
OUT = Path(__file__).resolve().parent

BATTING = ("plateAppearances", "atBats", "runs", "hits", "doubles", "triples", "homeRuns", "rbi", "sacBunts",
           "sacFlies", "hitByPitch", "baseOnBalls", "intentionalWalks", "strikeOuts", "stolenBases",
           "caughtStealing", "groundIntoDoublePlay", "catchersInterference", "leftOnBase")
PITCHING = ("outs", "battersFaced", "hits", "doubles", "triples", "homeRuns", "runs", "earnedRuns", "baseOnBalls",
            "intentionalWalks", "strikeOuts", "hitBatsmen", "wildPitches", "balks", "sacBunts", "sacFlies", "wins",
            "losses", "saves")


def keep(source: dict, keys) -> dict:
    return {k: source[k] for k in keys if k in source}


def trim_box(box: dict) -> dict:
    """Only what src/data/mlb_api.py's convert_game reads."""
    teams = {}
    for side, team in box["teams"].items():
        players = {}
        for key, player in team.get("players", {}).items():
            stats = player.get("stats", {})
            players[key] = {
                "person": keep(player["person"], ("id", "fullName")),
                **keep(player, ("battingOrder",)),
                "position": keep(player.get("position", {}), ("abbreviation",)),
                "allPositions": [keep(p, ("abbreviation",)) for p in player.get("allPositions") or []],
                "stats": {"batting": keep(stats.get("batting", {}), BATTING),
                          "pitching": keep(stats.get("pitching", {}), PITCHING)},
            }
        stats = team.get("teamStats", {})
        teams[side] = {"team": keep(team.get("team", {}), ("id", "name")), "players": players,
                       "pitchers": team.get("pitchers", []), "batters": team.get("batters", []),
                       "teamStats": {"batting": keep(stats.get("batting", {}), BATTING),
                                     "pitching": keep(stats.get("pitching", {}), PITCHING),
                                     "fielding": keep(stats.get("fielding", {}), ("errors",))}}
    return {"teams": teams}


def trim_line(line: dict) -> dict:
    return {"scheduledInnings": line.get("scheduledInnings"),
            "innings": [{"num": i["num"], **{s: keep(i.get(s, {}), ("runs",)) for s in ("away", "home")}}
                        for i in line.get("innings", [])],
            "teams": {s: keep(line.get("teams", {}).get(s, {}), ("runs", "hits", "errors", "leftOnBase"))
                      for s in ("away", "home")}}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, required=True, help="a project folder with data/mlb.db for 2026")
    root = parser.parse_args().data_root
    config = load_config(root, environ={})
    db = sqlite3.connect(root / "data" / "mlb.db")
    pks = {gid: pk for gid, pk in db.execute(
        f"select game_id, game_pk from games where game_id in ({','.join('?' * len(GAME_IDS))})", GAME_IDS)}
    assert len(pks) == 20, pks

    # MLB's schedule listings for these games (every listing of each, as the season file has them)
    season = json.loads((root / "data" / "raw" / "mlb" / "schedule" / "2026.json").read_text(encoding="utf-8"))
    dates = []
    for day in season["dates"]:
        games = [g for g in day["games"] if g["gamePk"] in set(pks.values())]
        if games:
            dates.append({"date": day["date"], "games": games})
    (OUT / "schedule_2026.json").write_text(json.dumps({"dates": dates}, indent=1), encoding="utf-8")
    listed = {g.game_pk: g for g in parse_schedule({"dates": dates}) if g.state == "final"}

    api = MlbApi.from_config(config)
    (OUT / "mlb").mkdir(exist_ok=True)
    player_ids = set()
    for pk in sorted(pks.values()):
        game = listed[pk]
        box, line = api.boxscore(game), api.linescore(game)
        (OUT / "mlb" / f"boxscore_{pk}.json").write_text(json.dumps(trim_box(box), indent=1), encoding="utf-8")
        (OUT / "mlb" / f"linescore_{pk}.json").write_text(json.dumps(trim_line(line), indent=1), encoding="utf-8")
        player_ids |= {int(p["person"]["id"]) for t in box["teams"].values() for p in t.get("players", {}).values()}
    people = api.people(player_ids)
    raw = [{"id": pid, "useName": p["name_first"], "lastName": p["name_last"],
            "batSide": {"code": "S" if p["bats"] == "B" else p["bats"]},
            "pitchHand": {"code": "S" if p["throws"] == "B" else p["throws"]}} for pid, p in sorted(people.items())]
    (OUT / "mlb" / "people.json").write_text(json.dumps({"people": raw}, indent=1), encoding="utf-8")

    # Retrosheet's rows for the same games, in a small zip shaped like 2026csvs.zip
    source = zipfile.ZipFile(root / "data" / "raw" / "retrosheet" / "2026csvs.zip")
    wanted = set(GAME_IDS)
    seen_players: set[str] = set()
    members = {}
    for name in SEASON_FILES:
        member = next(m for m in source.namelist() if Path(m).name.lower() == f"2026{name}.csv")
        reader = csv.DictReader(io.StringIO(source.read(member).decode("utf-8-sig")))
        if name == "allplayers":
            rows = [r for r in reader if r["id"] in seen_players]
        else:
            rows = [r for r in reader if r["gid"] in wanted]
            seen_players |= {r["id"] for r in rows if r.get("id")}
        text = io.StringIO()
        writer = csv.DictWriter(text, fieldnames=reader.fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        members[member] = text.getvalue()
    with zipfile.ZipFile(OUT / "2026csvs.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for member, text in members.items():
            archive.writestr(Path(member).name, text)

    # The Chadwick register's Retrosheet -> MLB IDs for those players (from data/mlb.db, or the register itself)
    rows = db.execute(f"select retro_id, mlbam_id from id_map where retro_id in ({','.join('?' * len(seen_players))})",
                      sorted(seen_players)).fetchall()
    if not rows:
        register = players.read_register(players.download_register(Fetcher.from_config(config), config)).retro_to_mlb()
        rows = [(retro_id, register[retro_id]) for retro_id in sorted(seen_players) if retro_id in register]
    with (OUT / "player_ids.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["retro_id", "mlbam_id"])
        writer.writerows(sorted(rows))
    print(f"wrote {len(pks)} games, {len(raw)} MLB players, {len(rows)} ID links into {OUT}")


if __name__ == "__main__":
    main()
