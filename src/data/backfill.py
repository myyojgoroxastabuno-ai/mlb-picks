"""python manage.py backfill: fill data/mlb.db with every game from 2015 to 2026.

The backfill works in parts. Each part is saved in one go and noted in the loads table,
so a backfill that stops halfway (Ctrl+C, a dropped connection, a closed laptop) carries
on from the first unfinished part the next time:

1. players: the Chadwick register's player ID map (once);
2. for each season, retrosheet: download and read the season, save its games and players;
3. for each season, link: MLB's schedule gives each game its gamePk, ballpark and
   first-pitch time;
4. venues: MLB's ballpark facts plus data/static/parks.csv (redone whenever a season changed);
5. the checks and the data report, reports/data_report_<date>.md (every run).

--redo downloads and loads the chosen seasons and the register again, for a corrected
Retrosheet release. A part that fails because a site can't be reached is listed at the
end, and running the backfill again retries it.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.config import Config
from src.data import parks, players, retrosheet
from src.data.checks import check_players, check_season, render_report
from src.data.errors import DataError
from src.data.fetch import Fetcher, FetchError, Transport
from src.data.link import apply_links, link_games, save_links, stored_games
from src.data.mlb_api import MlbApi, played_games
from src.data.tables import (
    Game,
    GameRows,
    Venue,
    loaded_parts,
    mark_loaded,
    replace_notes,
    replace_season,
    replace_teams,
    save_players,
    stored_notes,
)
from src.data.teams import TeamCodes
from src.db import Databases
from src.logs import get_logger

VENUES_PER_CALL = 50
NOTES_PER_SEASON = 40  # notes shown per season and part in the report; the rest are counted

log = get_logger("backfill")


class BackfillIncompleteError(DataError):
    """Some parts couldn't finish, usually because a site couldn't be reached."""


@dataclass
class BackfillResult:
    """What one run of the backfill did."""

    loaded: list[int] = field(default_factory=list)  # seasons read from Retrosheet this run
    linked: list[int] = field(default_factory=list)  # seasons linked to MLB's schedule this run
    skipped: list[int] = field(default_factory=list)  # seasons already done before this run
    failed: list[str] = field(default_factory=list)  # parts that couldn't finish, and why
    problem_seasons: list[int] = field(default_factory=list)  # seasons whose checks found a problem
    report_path: Path | None = None

    def summary(self) -> str:
        parts = [f"{len(self.loaded)} seasons loaded", f"{len(self.linked)} linked",
                 f"{len(self.skipped)} already done"]
        if self.failed:
            parts.append(f"{len(self.failed)} parts to retry")
        if self.problem_seasons:
            parts.append(f"problems in {', '.join(map(str, self.problem_seasons))}")
        return ", ".join(parts)


def team_rows(rows: GameRows, teams: TeamCodes, season: int) -> list[dict[str, Any]]:
    """The teams table's rows for a season: each team with the code Retrosheet used."""
    out = []
    for team_id, code in sorted(rows.team_codes.items()):
        row = teams.describe(code, season)
        out.append({"team_id": team_id, "retro_code": code, "name": row.name, "league": row.league})
    return out


def _season_notes(rows: GameRows) -> list[str]:
    notes = list(rows.problems)
    if rows.skipped:
        notes.append("left out: " + ", ".join(f"{n} {kind}" for kind, n in sorted(rows.skipped.items())))
    if rows.unmapped_players:
        notes.append(f"{len(rows.unmapped_players)} players got a temporary ID: "
                     + ", ".join(sorted(rows.unmapped_players)[:20]))
    return notes


class Backfill:
    """One run of the backfill. See the module's description for the parts."""

    def __init__(self, config: Config, dbs: Databases, today: date, transport: Transport | None = None,
                 progress: Callable[[str], None] | None = None) -> None:
        self.config = config
        self.dbs = dbs
        self.today = today
        self.fetcher = Fetcher.from_config(config, transport)
        self.api = MlbApi(self.fetcher, config.settings.sources.mlb_api_url)
        self.teams = TeamCodes.load(config.root)
        self.say = progress or log.info
        self.result = BackfillResult()

    def session(self) -> Session:
        return Session(self.dbs.history)

    def run(self, first: int, last: int, redo: bool = False) -> BackfillResult:
        with self.session() as session:
            done = set(loaded_parts(session))
        if redo or (0, "players") not in done:
            self.load_players(fresh=redo)
        with self.session() as session:
            retro_map = players.load_retro_to_mlb(session)
        changed = False
        for season in range(first, last + 1):
            if not redo and {(season, "retrosheet"), (season, "link")} <= done:
                self.result.skipped.append(season)
                continue
            if redo or (season, "retrosheet") not in done:
                if not self._try(f"{season} Retrosheet", self.load_season, season, retro_map, redo):
                    continue
                changed = True
            if self._try(f"{season} link", self.link_season, season, redo):
                changed = True
        if changed or (0, "venues") not in done:
            self._try("ballparks", self.load_venues)
        self.write_report(first, last)
        return self.result

    def _try(self, part: str, work: Callable[..., Any], *args: Any) -> bool:
        """Run one part; a site that can't be reached is noted and the backfill carries on."""
        try:
            work(*args)
            return True
        except FetchError as err:
            self.result.failed.append(f"{part}: {err}")
            log.warning("%s didn't finish: %s", part, err)
            return False

    def load_players(self, fresh: bool = False) -> None:
        self.say("Player IDs: reading the Chadwick register (16 files, downloaded once)...")
        paths = players.download_register(self.fetcher, self.config, fresh=fresh)
        register = players.read_register(paths)
        with self.session() as session, session.begin():
            saved = players.save_id_map(session, register.rows)
            replace_notes(session, 0, "players", register.problems)
            mark_loaded(session, 0, "players", saved, f"{register.read} rows read")
        self.say(f"Player IDs: {saved:,} people saved ({len(register.problems)} notes for the report).")

    def load_season(self, season: int, retro_map: dict[str, int], fresh: bool = False) -> None:
        self.say(f"{season}: reading Retrosheet's season file...")
        path = retrosheet.download_season(self.fetcher, self.config, season, fresh=fresh)
        rows = retrosheet.read_season(path, season, self.teams, retro_map)
        if not retrosheet.has_postseason(rows):
            extra_path = retrosheet.download_postseason(self.fetcher, self.config, fresh=fresh)
            extra = retrosheet.read_season(extra_path, season, self.teams, retro_map, many_seasons=True)
            added = rows.merge(extra)
            rows.problems.append(f"the season file has no postseason games; {added} came from postseason.zip")
        with self.session() as session, session.begin():
            replace_season(session, rows)
            save_players(session, rows.players.values())
            replace_teams(session, season, team_rows(rows, self.teams, season))
            replace_notes(session, season, "retrosheet", _season_notes(rows))
            mark_loaded(session, season, "retrosheet", len(rows.games), str(rows.counts()))
        regular = sum(g["game_type"] == "R" for g in rows.games)
        self.say(f"{season}: saved {regular:,} regular-season and {len(rows.games) - regular} postseason games, "
                 f"{len(rows.players):,} players.")
        self.result.loaded.append(season)

    def link_season(self, season: int, fresh: bool = False) -> None:
        schedule = played_games(self.api.season_schedule(season, self.today, fresh=fresh))
        with self.session() as session, session.begin():
            games = stored_games(session, season)
            result = link_games(games, schedule)
            apply_links(games, result, self.config.settings.data_checks.neutral_site_max_games)
            save_links(session, games)
            notes = list(result.notes)
            notes += [f"only in Retrosheet: {gid}" for gid in result.retro_only]
            notes += [f"only in MLB's schedule: game {g.game_pk} on {g.us_date}, team {g.away_team_id} at "
                      f"{g.home_team_id} ({g.game_type})" for g in result.mlb_only]
            replace_notes(session, season, "link", notes)
            mark_loaded(session, season, "link", len(result.links), result.summary())
        self.say(f"{season}: linked to MLB's game IDs: {result.summary()}.")
        self.result.linked.append(season)

    def load_venues(self) -> None:
        with self.session() as session:
            counts: dict[int, dict[int, int]] = defaultdict(dict)
            for venue_id, season, n in session.execute(
                select(Game.venue_id, Game.season, func.count()).where(Game.venue_id.is_not(None))
                .group_by(Game.venue_id, Game.season)
            ):
                counts[venue_id][season] = n
            codes: dict[int, Counter[str]] = defaultdict(Counter)
            for venue_id, code, n in session.execute(
                select(Game.venue_id, Game.retro_park_id, func.count())
                .where(Game.venue_id.is_not(None), Game.retro_park_id.is_not(None))
                .group_by(Game.venue_id, Game.retro_park_id)
            ):
                codes[venue_id][code] += n
        ids = sorted(counts)
        facts: dict[int, dict[str, Any]] = {}
        for start in range(0, len(ids), VENUES_PER_CALL):
            facts.update(parks.parse_venues(self.api.venues(ids[start:start + VENUES_PER_CALL])))
        rows = parks.build_venues(
            facts, parks.load_overrides(self.config.root), counts,
            {venue: c.most_common(1)[0][0] for venue, c in codes.items()},
            self.config.settings.data_checks.neutral_site_max_games,
        )
        with self.session() as session, session.begin():
            saved = parks.save_venues(session, rows)
            replace_notes(session, 0, "venues", parks.missing_facts(rows))
            mark_loaded(session, 0, "venues", saved)
        self.say(f"Ballparks: {saved} saved, {sum(r['neutral'] for r in rows)} of them one-off neutral sites.")

    def write_report(self, first: int, last: int) -> None:
        settings = self.config.settings
        with self.session() as session:
            checks = [check_season(session, season, settings) for season in range(first, last + 1)]
            general = check_players(session)
            notes = stored_notes(session)
            venues = session.scalar(select(func.count()).select_from(Venue)) or 0
        sections: dict[str, list[str]] = {}
        if self.result.failed:
            sections["Parts to retry (run the backfill again)"] = self.result.failed
        sections["Ballparks missing facts (add them to data/static/parks.csv)"] = (
            notes.get((0, "venues"), []) if venues else ["Ballparks aren't loaded yet."])
        sections["Player ID register notes"] = notes.get((0, "players"), [])
        for season in range(first, last + 1):
            for part, title in (("retrosheet", "loading"), ("link", "linking to MLB")):
                items = notes.get((season, part), [])
                if items:
                    shown = items[:NOTES_PER_SEASON]
                    if len(items) > NOTES_PER_SEASON:
                        shown.append(f"... and {len(items) - NOTES_PER_SEASON} more")
                    sections[f"{season}: notes from {title}"] = shown
        text = render_report(checks, general, sections, made_on=self.today)
        reports = self.config.path("reports")
        reports.mkdir(parents=True, exist_ok=True)
        path = reports / f"data_report_{self.today:%Y-%m-%d}.md"
        path.write_text(text, encoding="utf-8")
        self.result.report_path = path
        self.result.problem_seasons = [c.season for c in checks if not c.ok]
        self.say(f"Data report: {path.relative_to(self.config.root).as_posix()} "
                 f"({'all checks passed' if not self.result.problem_seasons else 'some seasons need a look'}).")


def check_range(config: Config, first: int, last: int) -> None:
    """Refuse seasons outside what the project covers, with a plain message."""
    history = config.settings.history
    if first > last:
        raise BackfillIncompleteError(f"--from {first} is after --to {last}.")
    if first < history.first_season or last > history.last_season:
        raise BackfillIncompleteError(
            f"The backfill covers {history.first_season} to {history.last_season} (settings [history]); "
            f"{first} to {last} goes outside that. data/static/teams.csv only lists teams from "
            f"{history.first_season} on."
        )


def run_backfill(config: Config, dbs: Databases, first: int, last: int, today: date, redo: bool = False,
                 transport: Transport | None = None) -> BackfillResult:
    """Run the backfill for the seasons first to last, then raise BackfillIncompleteError if a part must be retried."""
    check_range(config, first, last)
    result = Backfill(config, dbs, today, transport).run(first, last, redo)
    if result.failed:
        raise BackfillIncompleteError(
            f"The backfill saved what it could, but {len(result.failed)} parts couldn't finish:\n  "
            + "\n  ".join(result.failed)
            + "\nRun the same command again later; it carries on from there."
        )
    return result
