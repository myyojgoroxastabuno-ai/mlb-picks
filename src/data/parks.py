"""Ballparks: one row per park, not per team, because teams move.

MLB's venue list gives each park's location, elevation, roof and the compass direction
from home plate to center field ("azimuthAngle"), which Phase 2 needs to turn a wind
forecast into "blowing out" or "blowing in". data/static/parks.csv fills any gap MLB
leaves, and can mark a park neutral (or not) by hand.

Two kinds of neutral:

- a neutral park (venues.neutral) is a one-off site, like London, Tokyo, Seoul, Mexico
  City or Rickwood Field: no team played as many as data_checks.neutral_site_max_games
  games there in any season;
- a neutral-site game (games.neutral_site) is one played away from its home team's home
  parks that season. That covers the one-off sites and also, for example, the 2020
  postseason, which was played in four parks no matter who was at home. A team can have
  more than one home park in a season: Toronto played 2021 in Dunedin, Buffalo and Toronto.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from sqlalchemy import delete, insert
from sqlalchemy.orm import Session

from src.data.errors import DataError
from src.data.tables import Venue

PARKS_FILE = "data/static/parks.csv"
PARKS_COLUMNS = ("venue_id", "name", "latitude", "longitude", "elevation_ft", "roof", "cf_bearing_deg", "time_zone",
                 "neutral", "note")
ROOFS = {"open": "open", "retractable": "retractable", "dome": "dome", "indoor": "dome", "fixed": "dome"}
FACTS = ("latitude", "longitude", "elevation_ft", "roof", "cf_bearing_deg", "time_zone")


class ParksFileError(DataError):
    """data/static/parks.csv has a value this code can't use. The message gives the line."""


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _roof(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    return ROOFS.get(text) if text else None


def load_overrides(root: Path) -> dict[int, dict[str, Any]]:
    """The hand-written rows in data/static/parks.csv, by MLB venue ID. Empty cells change nothing."""
    path = Path(root) / PARKS_FILE
    if not path.exists():
        raise ParksFileError(f"{PARKS_FILE} is missing. It's part of the repo: run 'git checkout {PARKS_FILE}'.")
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    numbered = [(n, line) for n, line in enumerate(lines, start=1) if line.strip() and not line.startswith("#")]
    if not numbered:
        return {}
    reader = csv.DictReader(io.StringIO("\n".join(line for _, line in numbered)))
    if tuple(reader.fieldnames or ()) != PARKS_COLUMNS:
        raise ParksFileError(f"{PARKS_FILE} should start with the columns {','.join(PARKS_COLUMNS)}")
    out: dict[int, dict[str, Any]] = {}
    for (line_number, _), row in zip(numbered[1:], reader, strict=True):
        def bad(what: str, ln: int = line_number) -> ParksFileError:
            return ParksFileError(f"{PARKS_FILE} line {ln}: {what}")

        text = {k: (v or "").strip() for k, v in row.items()}
        if not text["venue_id"].isdigit():
            raise bad(f"venue_id {text['venue_id']!r} should be MLB's venue number")
        override: dict[str, Any] = {"note": text["note"] or None}
        for name in ("latitude", "longitude", "cf_bearing_deg"):
            if text[name]:
                value = _number(text[name])
                if value is None:
                    raise bad(f"{name} {text[name]!r} should be a number")
                override[name] = value
        if "cf_bearing_deg" in override and not 0 <= override["cf_bearing_deg"] < 360:
            raise bad("cf_bearing_deg should be a compass direction from 0 to 359")
        if text["elevation_ft"]:
            if _number(text["elevation_ft"]) is None:
                raise bad(f"elevation_ft {text['elevation_ft']!r} should be a number of feet")
            override["elevation_ft"] = round(float(text["elevation_ft"]))
        if text["roof"]:
            if _roof(text["roof"]) is None:
                raise bad(f"roof {text['roof']!r} should be open, retractable or dome")
            override["roof"] = _roof(text["roof"])
        if text["neutral"]:
            if text["neutral"].lower() not in {"yes", "no"}:
                raise bad(f"neutral {text['neutral']!r} should be yes, no or empty")
            override["neutral"] = text["neutral"].lower() == "yes"
        for name in ("name", "time_zone"):
            if text[name]:
                override[name] = text[name]
        out[int(text["venue_id"])] = override
    return out


def parse_venues(venues: Iterable[Mapping[str, Any]]) -> dict[int, dict[str, Any]]:
    """MLB's venue list (with location, fieldInfo and timezone) as facts for our venues table."""
    out = {}
    for venue in venues:
        location = venue.get("location") or {}
        coords = location.get("defaultCoordinates") or {}
        elevation = _number(location.get("elevation"))
        out[int(venue["id"])] = {
            "name": venue.get("name"),
            "city": location.get("city"),
            "country": location.get("country"),
            "latitude": _number(coords.get("latitude")),
            "longitude": _number(coords.get("longitude")),
            "elevation_ft": round(elevation) if elevation is not None else None,
            "roof": _roof((venue.get("fieldInfo") or {}).get("roofType")),
            "cf_bearing_deg": _number(location.get("azimuthAngle")),
            "time_zone": (venue.get("timeZone") or {}).get("id"),
        }
    return out


def build_venues(
    mlb: Mapping[int, Mapping[str, Any]],
    overrides: Mapping[int, Mapping[str, Any]],
    games_per_season: Mapping[int, Mapping[int, int]],
    retro_codes: Mapping[int, str],
    neutral_max_games: int,
) -> list[dict[str, Any]]:
    """One row per ballpark: MLB's facts, then parks.csv on top, then the neutral flag.

    games_per_season: venue ID -> {season: games played there}, from the linked games.
    retro_codes: venue ID -> the Retrosheet park code its games carry.
    A parks.csv row for a park that is neither in MLB's list nor in our games is skipped.
    """
    rows = []
    for venue_id in sorted(set(mlb) | set(games_per_season)):
        facts = dict(mlb.get(venue_id) or {})
        mine = overrides.get(venue_id) or {}
        row: dict[str, Any] = {
            "venue_id": venue_id, "retro_park_id": retro_codes.get(venue_id),
            "name": mine.get("name") or facts.get("name") or f"Venue {venue_id}",
            "city": facts.get("city"), "country": facts.get("country"),
        }
        for fact in FACTS:
            row[fact] = mine[fact] if mine.get(fact) is not None else facts.get(fact)
        counts = games_per_season.get(venue_id) or {}
        if "neutral" in mine:
            row["neutral"] = mine["neutral"]
        else:
            row["neutral"] = bool(counts) and max(counts.values()) < neutral_max_games
        used = [name for name, known in (("mlb", venue_id in mlb), ("static", bool(mine))) if known]
        row["source"] = "+".join(used) or "games"
        rows.append(row)
    return rows


def missing_facts(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """One line per park that lacks a fact Phase 2 needs, for the data report.

    A dome needs no direction to center field (no wind inside), and neither does a one-off
    neutral site: its few games treat the wind as unknown, as games before 2024 do.
    """
    lines = []
    for row in rows:
        needs_bearing = row.get("roof") != "dome" and not row.get("neutral")
        gaps = [fact for fact in FACTS if row.get(fact) is None and (fact != "cf_bearing_deg" or needs_bearing)]
        if gaps:
            lines.append(f"{row['name']} (venue {row['venue_id']}): no {', '.join(gaps)}")
    return lines


def home_parks(games: Iterable[Mapping[str, Any]], min_games: int) -> dict[tuple[int, int], set[Any]]:
    """Each team's home parks in each season: where it played the most home games, plus any
    park where it played at least min_games home games (a temporary home, like Buffalo).

    A park is its MLB venue ID, or its Retrosheet code for a game not linked to MLB yet.
    """
    counts: dict[tuple[int, int], Counter[Any]] = {}
    for game in games:
        counts.setdefault((game["season"], game["home_team_id"]), Counter())[park_key(game)] += 1
    return {key: {park for park, n in counter.items() if n >= min_games} | {counter.most_common(1)[0][0]}
            for key, counter in counts.items()}


def park_key(game: Mapping[str, Any]) -> Any:
    return game["venue_id"] if game.get("venue_id") is not None else f"retro:{game.get('retro_park_id')}"


def mark_neutral_sites(games: list[dict[str, Any]], min_games: int) -> int:
    """Set neutral_site on each game: True when it wasn't at one of its home team's home parks
    that season (see home_parks()). Returns how many."""
    homes = home_parks(games, min_games)
    count = 0
    for game in games:
        game["neutral_site"] = park_key(game) not in homes[(game["season"], game["home_team_id"])]
        count += game["neutral_site"]
    return count


def save_venues(session: Session, rows: Iterable[Mapping[str, Any]]) -> int:
    """Replace the venues table with these rows. Run it inside one transaction."""
    items = [dict(row) for row in rows]
    session.execute(delete(Venue))
    if items:
        session.execute(insert(Venue), items)
    return len(items)
