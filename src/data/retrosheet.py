"""Retrosheet's game history: download each season's CSV files and turn them into our tables.

Each season is one zip file from Retrosheet with plain CSV files inside. We read five:

- gameinfo:   one row per game (date, teams, ballpark, game type, doubleheader number)
- teamstats:  one row per team per game (runs by inning, starting lineup, team totals)
- batting:    one row per batter per game
- pitching:   one row per pitcher per game
- allplayers: one row per player per team-season (names, bats, throws)

The zip is saved in data/raw/retrosheet/, so it downloads only once. Some numbers come
in two versions (a "stattype" column): Retrosheet's own count ("value") and, where the
two differ, the official one ("official"). We keep the official one, because MLB's box
scores, which we use for the live season, show official numbers, and history and live
data must match. If a season's file has no postseason games, they come from Retrosheet's
postseason file instead.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
import zlib
from collections.abc import Mapping
from datetime import date, datetime
from pathlib import Path
from typing import Any

from src.config import Config
from src.data.errors import DataError
from src.data.fetch import Fetcher
from src.data.tables import BATTING_STATS, PITCHING_STATS, GameRows
from src.data.teams import TeamCodes, UnknownTeamError

SEASON_FILES = ("gameinfo", "teamstats", "batting", "pitching", "allplayers")
GAME_ID = re.compile(r"^[A-Z]{3}\d{9}$")  # home team code + yyyymmdd + game number, like NYA202404010
STATTYPE_ORDER = {"official": 0, "value": 1}  # which version of a number we keep; lower and upper bounds never
POSTSEASON_TYPES = frozenset("FDLWP")

# Retrosheet's column -> our column, for player lines and team totals
BATTING_COLUMNS = {
    "b_pa": "pa", "b_ab": "ab", "b_r": "r", "b_h": "h", "b_d": "doubles", "b_t": "triples", "b_hr": "hr",
    "b_rbi": "rbi", "b_sh": "sh", "b_sf": "sf", "b_hbp": "hbp", "b_w": "bb", "b_iw": "ibb", "b_k": "k",
    "b_sb": "sb", "b_cs": "cs", "b_gdp": "gdp", "b_xi": "xi",
}
PITCHING_COLUMNS = {
    "p_ipouts": "outs", "p_bfp": "bf", "p_h": "h", "p_d": "doubles", "p_t": "triples", "p_hr": "hr",
    "p_r": "r", "p_er": "er", "p_w": "bb", "p_iw": "ibb", "p_k": "k", "p_hbp": "hbp", "p_wp": "wp",
    "p_bk": "bk", "p_sh": "sh", "p_sf": "sf",
}
TEAM_TOTALS = {
    "b_pa": "b_pa", "b_ab": "b_ab", "b_h": "b_h", "b_d": "b_doubles", "b_t": "b_triples", "b_hr": "b_hr",
    "b_w": "b_bb", "b_iw": "b_ibb", "b_hbp": "b_hbp", "b_k": "b_k", "b_sb": "b_sb", "b_cs": "b_cs",
    "b_sh": "b_sh", "b_sf": "b_sf", "b_gdp": "b_gdp", "p_ipouts": "p_outs", "p_bfp": "p_bf", "p_h": "p_h",
    "p_hr": "p_hr", "p_r": "p_r", "p_er": "p_er", "p_w": "p_bb", "p_k": "p_k", "p_hbp": "p_hbp",
    "d_e": "errors", "d_dp": "double_plays", "lob": "lob",
}
if set(BATTING_COLUMNS.values()) != set(BATTING_STATS) or set(PITCHING_COLUMNS.values()) != set(PITCHING_STATS):
    raise RuntimeError("BATTING_COLUMNS and PITCHING_COLUMNS must cover the stats in src/data/tables.py")

NEEDED_COLUMNS = {
    "gameinfo": {"gid", "visteam", "hometeam", "site", "date", "number", "daynight", "innings", "usedh", "htbf",
                 "forfeit", "suspend", "gametype", "vruns", "hruns"},
    "teamstats": {"gid", "team", "vishome", "inn1", "start_l1", "start_f1", *TEAM_TOTALS},
    "batting": {"gid", "id", "team", "b_lp", "b_seq", "dh", "ph", "pr", *BATTING_COLUMNS},
    "pitching": {"gid", "id", "team", "p_seq", "wp", "lp", "save", *PITCHING_COLUMNS},
    "allplayers": {"id", "last", "first", "bat", "throw"},
}
CSV_HELP = "https://www.retrosheet.org/downloads/csvcontents.html"


class RetrosheetFormatError(DataError):
    """Retrosheet's files aren't shaped the way this code expects. The message says what changed."""


# ---------------------------------------------------------------- downloading


def season_url(config: Config, season: int) -> str:
    return config.settings.sources.retrosheet_season_url.format(season=season)


def download_season(fetcher: Fetcher, config: Config, season: int, fresh: bool = False) -> Path:
    """The season's zip file, downloaded once and then read from data/raw/retrosheet/.

    fresh=True downloads it again, for a corrected Retrosheet release.
    """
    name = f"retrosheet/{season}csvs.zip"
    if fresh or not fetcher.is_cached(name):
        fetcher.get(season_url(config, season), name, max_age_hours=0)
    return fetcher.cached_path(name)


def download_postseason(fetcher: Fetcher, config: Config, fresh: bool = False) -> Path:
    """Retrosheet's file of every postseason game, downloaded once (or again with fresh=True)."""
    name = "retrosheet/postseason.zip"
    if fresh or not fetcher.is_cached(name):
        fetcher.get(config.settings.sources.retrosheet_postseason_url, name, max_age_hours=0)
    return fetcher.cached_path(name)


def has_postseason(rows: GameRows) -> bool:
    return any(game["game_type"] in POSTSEASON_TYPES for game in rows.games)


# ---------------------------------------------------------------- small readers


def _int(value: str | None) -> int | None:
    """A whole number from a CSV cell; empty means unknown."""
    text = (value or "").strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        try:
            return int(float(text))  # some files write 3 as 3.0
        except ValueError:
            raise RetrosheetFormatError(f"Retrosheet wrote {value!r} where a number should be.") from None


def _flag(value: str | None) -> bool:
    """Retrosheet's yes/no columns: empty means no."""
    return (value or "").strip().lower() not in {"", "0", "n", "no", "f", "false"}


def _date(value: str) -> date:
    """Retrosheet writes dates as yyyymmdd."""
    text = value.strip()
    for pattern in ("%Y%m%d", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    raise RetrosheetFormatError(f"Retrosheet wrote a date as {value!r}, which this code can't read.")


def classify_game_type(raw: str) -> str | None:
    """MLB's code for Retrosheet's game type: R, F, D, L or W, P for a postseason round not
    named yet (linking to MLB's schedule fills it in), or None for games we leave out.

    Retrosheet's "playoff" type means a tiebreaker game, which MLB counts as regular season.
    A type this code has never seen raises an error, so nothing is guessed.
    """
    word = re.sub(r"[^a-z]", "", raw.lower())
    if word in {"regular", "regularseason", "playoff", "tiebreaker", "tiebreak"}:
        return "R"
    if "allstar" in word or word in {"exhibition", "spring", "springtraining"}:
        return None
    if "world" in word or word == "ws":
        return "W"
    if "champ" in word or word in {"lcs", "alcs", "nlcs"}:
        return "L"
    if "division" in word or word in {"ds", "alds", "nlds"}:
        return "D"
    if "wild" in word or word in {"wc", "alwc", "nlwc"}:
        return "F"
    if "post" in word:
        return "P"
    raise RetrosheetFormatError(
        f"Retrosheet game type {raw!r} is new to this code. Add it to classify_game_type() in src/data/retrosheet.py."
    )


def _day_night(value: str | None) -> str | None:
    text = (value or "").strip().lower()
    return "day" if text.startswith("d") else "night" if text.startswith("n") else None


def _hand(value: str | None) -> str | None:
    """L, R or B (both), or None when Retrosheet doesn't know."""
    text = (value or "").strip().upper()[:1]
    return text if text in {"L", "R", "B"} else None


def provisional_id(retro_id: str) -> int:
    """A temporary negative player ID for someone the Chadwick register doesn't link yet."""
    return -((zlib.crc32(retro_id.encode()) & 0x7FFFFFFF) or 1)


def read_member(archive: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    """Read one CSV file from a Retrosheet zip, like 'gameinfo', with lowercase column names."""
    members = [m for m in archive.namelist() if Path(m).name.lower().endswith(f"{name}.csv")]
    if not members:
        raise RetrosheetFormatError(
            f"The Retrosheet zip has no {name}.csv (it holds: {', '.join(archive.namelist()) or 'nothing'})."
        )
    members.sort(key=lambda m: len(Path(m).name))  # 'gameinfo.csv' before 'xgameinfo.csv'
    raw = archive.read(members[0])
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")  # older files with accented names
    reader = csv.DictReader(io.StringIO(text))
    reader.fieldnames = [(f or "").strip().lower() for f in (reader.fieldnames or [])]
    missing = NEEDED_COLUMNS[name] - set(reader.fieldnames)
    if missing:
        raise RetrosheetFormatError(
            f"Retrosheet's {name}.csv has no column {', '.join(sorted(missing))}. "
            f"Retrosheet may have changed its files; check their column list at {CSV_HELP}"
        )
    return [{k: (v or "") for k, v in row.items() if k} for row in reader]


def _stattype_rank(row: Mapping[str, str]) -> int:
    return STATTYPE_ORDER.get(row.get("stattype", "").strip().lower() or "value", 9)


def _pick_versions(rows: list[dict[str, str]], key_columns: tuple[str, ...]) -> list[dict[str, str]]:
    """Keep one row per key: the official numbers if Retrosheet lists them, else its own count."""
    best: dict[tuple[str, ...], dict[str, str]] = {}
    for row in rows:
        key = tuple(row.get(c, "").strip().upper() for c in key_columns)
        if key not in best or _stattype_rank(row) < _stattype_rank(best[key]):
            best[key] = row
    return list(best.values())


def _season_of(info: Mapping[str, str], us_date: date) -> int:
    """The season a gameinfo row belongs to: its season column, or the year of its date."""
    return _int(info.get("season")) or us_date.year


# ---------------------------------------------------------------- the season


class _Players:
    """Turns Retrosheet player IDs into our (MLB) player IDs, noting anyone not linked yet."""

    def __init__(self, ids: Mapping[str, int], rows: GameRows) -> None:
        self._ids = ids
        self._rows = rows
        self.seen: set[str] = set()  # everyone who played in the games we keep

    def __call__(self, retro_id: str) -> int | None:
        retro_id = retro_id.strip()
        if not retro_id:
            return None
        self.seen.add(retro_id)
        found = self._ids.get(retro_id)
        if found is not None:
            return found
        temporary = provisional_id(retro_id)
        self._rows.unmapped_players[retro_id] = temporary
        return temporary


def read_season(
    path: Path,
    season: int,
    teams: TeamCodes,
    player_ids: Mapping[str, int],
    many_seasons: bool = False,
) -> GameRows:
    """Read one season from a Retrosheet zip into rows for our tables. Nothing is saved here.

    player_ids maps Retrosheet player IDs to MLB IDs (from the Chadwick register). Use
    many_seasons=True for a file that covers many seasons, like postseason.zip: games
    from other seasons are then left out quietly.
    """
    rows = GameRows(season)
    player = _Players(player_ids, rows)
    with zipfile.ZipFile(path) as archive:
        files = {name: read_member(archive, name) for name in SEASON_FILES}

    bad_codes: set[str] = set()

    def team(code: str) -> int:
        try:
            team_id = teams.team_id(code, season)
        except UnknownTeamError:
            bad_codes.add(code.strip().upper())
            return 0
        rows.team_codes.setdefault(team_id, code.strip().upper())
        return team_id

    games = _read_games(files["gameinfo"], season, many_seasons, rows, team)
    if bad_codes:
        raise UnknownTeamError(
            f"Retrosheet uses team codes {', '.join(sorted(bad_codes))} in {season}, which data/static/teams.csv "
            "doesn't list. Add a row for each with MLB's team ID, then run the backfill again."
        )
    _read_team_stats(files["teamstats"], games, rows, team, player)
    _read_batting(files["batting"], games, rows, team, player)
    _read_pitching(files["pitching"], games, rows, team, player)

    for person in files["allplayers"]:
        retro_id = person["id"].strip()
        if retro_id not in player.seen:
            continue  # only players in the games we keep
        player_id = player(retro_id)
        assert player_id is not None
        rows.players[player_id] = {
            "player_id": player_id, "retro_id": retro_id,
            "name_first": person["first"].strip() or None, "name_last": person["last"].strip() or None,
            "bats": _hand(person["bat"]), "throws": _hand(person["throw"]),
        }
    missing = sorted(player.seen - {p["retro_id"] for p in rows.players.values()})
    for retro_id in missing:
        rows.problems.append(f"player {retro_id} isn't in allplayers.csv, so his name and hand are unknown")
        player_id = player(retro_id)
        assert player_id is not None
        rows.players[player_id] = {"player_id": player_id, "retro_id": retro_id, "name_first": None,
                                   "name_last": None, "bats": None, "throws": None}

    rows.games = sorted(games.values(), key=lambda g: (g["us_date"], g["game_id"]))
    return rows


def _read_games(
    infos: list[dict[str, str]], season: int, many_seasons: bool, rows: GameRows, team: Any
) -> dict[str, dict[str, Any]]:
    games: dict[str, dict[str, Any]] = {}
    for info in infos:
        gid = info["gid"].strip().upper()
        us_date = _date(info["date"])
        if many_seasons and _season_of(info, us_date) != season:
            continue
        game_type = classify_game_type(info["gametype"])
        if game_type is None:
            rows.skipped[info["gametype"].strip() or "?"] += 1
            continue
        if not GAME_ID.match(gid):
            rows.problems.append(f"{gid}: a game ID in an unexpected form")
        if us_date.year != season:
            rows.problems.append(f"{gid}: dated {us_date}, outside the {season} season")
        if gid in games:
            rows.problems.append(f"{gid}: listed twice in gameinfo.csv; the second one is left out")
            continue
        completed = None
        if info["suspend"].strip():
            try:
                completed = _date(info["suspend"])
            except RetrosheetFormatError:
                rows.problems.append(f"{gid}: suspended, finishing date {info['suspend']!r} not readable")
        if info["forfeit"].strip():
            rows.problems.append(f"{gid}: forfeited ({info['forfeit'].strip()}); the score is kept as listed")
        games[gid] = {
            "game_id": gid,
            "game_pk": None,  # MLB's game ID, filled in when the game is linked to MLB's schedule
            "season": season,
            "us_date": us_date,
            "completed_us_date": completed if completed != us_date else None,
            "game_number": _int(info["number"]) or 0,
            "game_type": game_type,
            "away_team_id": team(info["visteam"]),
            "home_team_id": team(info["hometeam"]),
            "venue_id": None,  # filled in by the link too
            "retro_park_id": info["site"].strip().upper() or None,
            "neutral_site": None,  # known once every game of the season has its ballpark
            "first_pitch_utc": None,  # MLB's schedule has the exact time
            "day_night": _day_night(info["daynight"]),
            "scheduled_innings": _int(info["innings"]) or 9,
            "innings_played": None,
            "uses_dh": _flag(info["usedh"]),
            "extra_runner_rule": season >= 2020 and game_type == "R",
            "home_bats_first": _flag(info["htbf"]),
            "away_runs": _int(info["vruns"]) or 0,
            "home_runs": _int(info["hruns"]) or 0,
            "away_starter_id": None,
            "home_starter_id": None,
            "source": "retrosheet",
        }
    return games


def _read_team_stats(
    stats: list[dict[str, str]], games: dict[str, dict[str, Any]], rows: GameRows, team: Any, player: _Players
) -> None:
    """Team totals, runs by inning, starting lineups and starting pitchers."""
    for stat in _pick_versions(stats, ("gid", "team")):
        game = games.get(stat["gid"].strip().upper())
        if game is None:
            continue
        side = "home" if stat["vishome"].strip().lower().startswith("h") else "away"
        team_id = game[f"{side}_team_id"]
        if team(stat["team"]) != team_id:
            rows.problems.append(f"{game['game_id']}: teamstats lists {stat['team']} as the {side} team")
            continue
        other_side = "away" if side == "home" else "home"
        runs, other = game[f"{side}_runs"], game[f"{other_side}_runs"]
        rows.team_games.append({
            "game_id": game["game_id"], "team_id": team_id, "side": side,
            "opponent_id": game[f"{other_side}_team_id"], "runs": runs,
            "won": None if runs == other else runs > other,
            **{ours: _int(stat.get(theirs)) for theirs, ours in TEAM_TOTALS.items()},
        })
        last_inning = 0
        for inning in range(1, 100):
            if f"inn{inning}" not in stat:
                break
            value = stat[f"inn{inning}"].strip()
            if value.isdigit():  # an inning the team didn't bat in has no number
                rows.linescores.append({"game_id": game["game_id"], "team_id": team_id, "inning": inning,
                                        "runs": int(value)})
                last_inning = inning
        game["innings_played"] = max(game["innings_played"] or 0, last_inning) or None
        fielders = {spot: stat.get(f"start_f{spot}", "").strip() for spot in range(1, 11)}
        if fielders[1]:
            game[f"{side}_starter_id"] = player(fielders[1])
        for order in range(1, 10):
            batter = stat.get(f"start_l{order}", "").strip()
            if not batter:
                continue
            spots = [spot for spot, who in fielders.items() if who == batter]
            position = 10 if 10 in spots else (spots[0] if spots else None)  # a pitcher who is also the DH is DH
            rows.lineups.append({"game_id": game["game_id"], "team_id": team_id, "batting_order": order,
                                 "player_id": player(batter), "position": position})


def _read_batting(
    lines: list[dict[str, str]], games: dict[str, dict[str, Any]], rows: GameRows, team: Any, player: _Players
) -> None:
    seen: set[tuple[str, int]] = set()
    for line in _pick_versions(lines, ("gid", "id", "b_lp", "b_seq")):
        game = games.get(line["gid"].strip().upper())
        if game is None:
            continue
        if not _int(line["b_lp"]):
            continue  # a pitcher who never came to bat: Retrosheet lists him with no lineup spot and no stats
        player_id = player(line["id"])
        if player_id is None:
            rows.problems.append(f"{game['game_id']}: a batter without an ID")
            continue
        if (game["game_id"], player_id) in seen:  # like Danny Jansen, who batted for both teams in BOS202406260
            rows.problems.append(f"{game['game_id']}: batter {line['id'].strip()} has two batting lines (for both "
                                 "teams, in a game finished after a trade?); only the first is kept")
            continue
        seen.add((game["game_id"], player_id))
        rows.batting_lines.append({
            "game_id": game["game_id"], "player_id": player_id, "team_id": team(line["team"]),
            "retro_id": line["id"].strip(), "lineup_pos": _int(line["b_lp"]), "seq": _int(line["b_seq"]),
            "is_dh": _flag(line["dh"]), "is_ph": _flag(line["ph"]), "is_pr": _flag(line["pr"]),
            **{ours: _int(line.get(theirs)) for theirs, ours in BATTING_COLUMNS.items()},
        })


def _read_pitching(
    lines: list[dict[str, str]], games: dict[str, dict[str, Any]], rows: GameRows, team: Any, player: _Players
) -> None:
    """Pitchers' lines. A pitcher who left the mound and came back later has his two lines added up."""
    kept: dict[tuple[str, int], dict[str, Any]] = {}
    for line in sorted(_pick_versions(lines, ("gid", "id", "p_seq")), key=lambda r: _int(r["p_seq"]) or 0):
        game = games.get(line["gid"].strip().upper())
        if game is None:
            continue
        player_id = player(line["id"])
        if player_id is None:
            rows.problems.append(f"{game['game_id']}: a pitcher without an ID")
            continue
        team_id = team(line["team"])
        row = {
            "game_id": game["game_id"], "player_id": player_id, "team_id": team_id,
            "retro_id": line["id"].strip(), "seq": _int(line["p_seq"]) or 0,
            "win": _flag(line["wp"]), "loss": _flag(line["lp"]), "save": _flag(line["save"]),
            **{ours: _int(line.get(theirs)) for theirs, ours in PITCHING_COLUMNS.items()},
        }
        earlier = kept.get((game["game_id"], player_id))
        if earlier is not None:
            rows.problems.append(f"{game['game_id']}: pitcher {line['id'].strip()} pitched twice; lines added up")
            for stat in PITCHING_STATS:
                if row[stat] is not None:
                    earlier[stat] = (earlier[stat] or 0) + row[stat]
            for flag in ("win", "loss", "save"):
                earlier[flag] = earlier[flag] or row[flag]
            continue
        kept[(game["game_id"], player_id)] = row
        rows.pitching_lines.append(row)
        side = "home" if team_id == game["home_team_id"] else "away"
        if row["seq"] == 1 and game[f"{side}_starter_id"] is None:  # no starting fielders listed: the first pitcher
            game[f"{side}_starter_id"] = player_id
