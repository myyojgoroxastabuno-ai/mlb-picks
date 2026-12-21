"""Link each Retrosheet game to MLB's game ID (gamePk), and list the games that don't match.

The link brings in what only MLB's schedule knows: the game's gamePk, its ballpark (MLB
venue ID), the exact first-pitch time, and the postseason round when Retrosheet didn't
name it. It matches on date, home team and doubleheader number first. Then, for games
still unmatched, it tries in turn:

1. the same date and home team, pairing the games in order (doubleheader numbers that
   differ between the two sources);
2. the same teams and final score within 3 days (a date that differs, as can happen with
   a suspended game);
3. the same date and teams with home and away swapped (a game moved to the other park
   that MLB didn't flag; flagged ones are already swapped back by parse_schedule()).

Every match made by steps 1 to 3 gets a note, and the games left over on either side are
listed in the data report.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from src.data.mlb_api import ScheduledGame
from src.data.parks import mark_neutral_sites
from src.data.tables import Game

NEARBY_DAYS = 3  # a game can be matched to an MLB game up to this many days away, with the same score
LINK_COLUMNS = ("game_pk", "venue_id", "first_pitch_utc", "game_type", "completed_us_date", "neutral_site")


@dataclass
class LinkResult:
    """Which MLB game each Retrosheet game is, and what didn't match."""

    links: dict[str, ScheduledGame] = field(default_factory=dict)  # our game ID -> MLB's game
    notes: list[str] = field(default_factory=list)  # matches made the second way, and differences found
    retro_only: list[str] = field(default_factory=list)  # our games MLB's schedule doesn't have
    mlb_only: list[ScheduledGame] = field(default_factory=list)  # MLB's games Retrosheet doesn't have

    def summary(self) -> str:
        return (f"{len(self.links)} linked, {len(self.retro_only)} only in Retrosheet, "
                f"{len(self.mlb_only)} only in MLB's schedule, {len(self.notes)} notes")


def _score(game: Mapping[str, Any]) -> tuple[int, int]:
    return game["away_runs"], game["home_runs"]


def _mlb_score(game: ScheduledGame) -> tuple[int | None, int | None]:
    return game.away_score, game.home_score


def link_games(games: Sequence[Mapping[str, Any]], schedule: Iterable[ScheduledGame]) -> LinkResult:
    """Match our games (rows from the games table) to MLB's played games for the same season."""
    result = LinkResult()
    mlb_left = {game.game_pk: game for game in schedule}
    ours_left = {game["game_id"]: game for game in games}

    def link(ours: Mapping[str, Any], theirs: ScheduledGame, how: str | None = None, swapped: bool = False) -> None:
        result.links[ours["game_id"]] = theirs
        del ours_left[ours["game_id"]]
        del mlb_left[theirs.game_pk]
        if how:
            result.notes.append(f"{ours['game_id']}: matched to MLB game {theirs.game_pk} {how}")
        expected = _score(ours)[::-1] if swapped else _score(ours)
        if _mlb_score(theirs) != (None, None) and _mlb_score(theirs) != expected:
            result.notes.append(f"{ours['game_id']}: Retrosheet's score {_score(ours)} differs from MLB's "
                                f"{_mlb_score(theirs)}")

    # the plain match: date, home team and doubleheader number
    by_key = {(g.us_date, g.home_team_id, g.game_number): g for g in mlb_left.values()}
    for ours in list(ours_left.values()):
        theirs = by_key.get((ours["us_date"], ours["home_team_id"], ours["game_number"]))
        if theirs is not None and theirs.game_pk in mlb_left:
            link(ours, theirs)

    # 1. same date and home team, paired in order
    groups: dict[tuple[Any, int], tuple[list[Mapping[str, Any]], list[ScheduledGame]]] = {}
    for ours in ours_left.values():
        groups.setdefault((ours["us_date"], ours["home_team_id"]), ([], []))[0].append(ours)
    for theirs in mlb_left.values():
        key = (theirs.us_date, theirs.home_team_id)
        if key in groups:
            groups[key][1].append(theirs)
    for mine, their in groups.values():
        if mine and len(mine) == len(their):
            mine.sort(key=lambda g: g["game_number"])
            their.sort(key=lambda g: (g.game_number, g.first_pitch_utc or g.us_date, g.game_pk))
            for ours, theirs in zip(mine, their, strict=True):
                link(ours, theirs, f"by date and home team (game number {ours['game_number']} here, "
                                   f"{theirs.game_number} at MLB)")

    # 2. same teams and score, a few days apart
    for ours in sorted(ours_left.values(), key=lambda g: g["game_id"]):
        near = [g for g in mlb_left.values()
                if (g.away_team_id, g.home_team_id) == (ours["away_team_id"], ours["home_team_id"])
                and _mlb_score(g) == _score(ours) and abs((g.us_date - ours["us_date"]).days) <= NEARBY_DAYS]
        if len(near) == 1:
            link(ours, near[0], f"by teams and score, dated {near[0].us_date} at MLB")

    # 3. home and away swapped
    for ours in sorted(ours_left.values(), key=lambda g: g["game_id"]):
        swapped = [g for g in mlb_left.values()
                   if (g.away_team_id, g.home_team_id) == (ours["home_team_id"], ours["away_team_id"])
                   and g.us_date == ours["us_date"] and _mlb_score(g) in {(ours["home_runs"], ours["away_runs"]),
                                                                          (None, None)}]
        if len(swapped) == 1:
            link(ours, swapped[0], "with home and away swapped", swapped=True)

    result.retro_only = sorted(ours_left)
    result.mlb_only = sorted(mlb_left.values(), key=lambda g: (g.us_date, g.game_pk))
    return result


def apply_links(games: list[dict[str, Any]], result: LinkResult, home_park_games: int) -> None:
    """Copy what MLB knows onto our game rows, then mark the neutral-site games.

    home_park_games: a park where a team played this many home games in a season is one
    of its home parks (setting data_checks.neutral_site_max_games).
    """
    for game in games:
        theirs = result.links.get(game["game_id"])
        if theirs is None:
            continue
        game["game_pk"] = theirs.game_pk
        game["venue_id"] = theirs.venue_id
        game["first_pitch_utc"] = theirs.first_pitch_utc
        if game["game_type"] == "P":
            game["game_type"] = theirs.game_type
        elif game["game_type"] != theirs.game_type:
            result.notes.append(f"{game['game_id']}: game type {game['game_type']} here, {theirs.game_type} at MLB; "
                                "MLB's is kept")
            game["game_type"] = theirs.game_type
        if game.get("completed_us_date") is None and theirs.completed_us_date is not None:
            game["completed_us_date"] = theirs.completed_us_date
        if bool(game.get("home_bats_first")) != theirs.home_bats_first:
            result.notes.append(f"{game['game_id']}: Retrosheet says the home team batted "
                                f"{'first' if game.get('home_bats_first') else 'last'}, MLB says "
                                f"{'first' if theirs.home_bats_first else 'last'}; Retrosheet's is kept")
    mark_neutral_sites(games, home_park_games)


def stored_games(session: Session, season: int) -> list[dict[str, Any]]:
    """A season's games from the database, as rows to link."""
    columns = [c for c in Game.__table__.columns]
    found = session.execute(select(*columns).where(Game.season == season).order_by(Game.us_date, Game.game_id))
    return [dict(row._mapping) for row in found]


def save_links(session: Session, games: Iterable[Mapping[str, Any]]) -> int:
    """Write the linked columns back to the games table. Run it inside one transaction."""
    games = list(games)
    items = [{"game_id": g["game_id"], **{c: g.get(c) for c in LINK_COLUMNS}} for g in games]
    if items:
        seasons = sorted({g["season"] for g in games})
        session.execute(update(Game).where(Game.season.in_(seasons)).values(game_pk=None))  # no clash on the way
        session.execute(update(Game), items)
    return len(items)
