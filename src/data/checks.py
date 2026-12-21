"""Checks on the stored history, season by season, and the data report they go into.

The checks Phase 1 asks for:

- about 2,430 regular-season games in a normal season, 898 in 2020 (settings in [data_checks]);
- no duplicates: no team plays two games at once, and no game is stored twice;
- runs by inning add up to each team's final score;
- two starting pitchers and two full starting lineups per game;
- each game's scheduled innings: 9, or 7 for doubleheader games in 2020 and 2021.

A "problem" is something that should be fixed or explained before the data is used; a
"note" is worth knowing but expected (a rain-shortened game, a team that played 161).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from src.config import Settings
from src.data.tables import BattingLine, Game, Linescore, LineupSlot, PitchingLine, Player, Team, TeamGame

SEVEN_INNING_SEASONS = (2020, 2021)  # doubleheader games were 7 innings in these seasons only, and so was
# a game played on the day a suspended game between the same teams was finished
EXAMPLES = 10  # game IDs listed per finding in the report
POSTSEASON = ("F", "D", "L", "W", "P")


@dataclass
class Finding:
    """One thing the checks noticed, with up to EXAMPLES game IDs (or names) as examples."""

    level: str  # problem or note
    text: str
    examples: list[str] = field(default_factory=list)
    count: int = 0

    def line(self) -> str:
        shown = ", ".join(self.examples[:EXAMPLES])
        more = f" and {self.count - EXAMPLES} more" if self.count > EXAMPLES else ""
        return f"{self.text}" + (f": {shown}{more}" if shown else "")


@dataclass
class SeasonCheck:
    """The checks' results for one season."""

    season: int
    regular_games: int = 0
    expected_games: int = 0
    postseason_games: int = 0
    seven_inning_games: int = 0
    extra_inning_games: int = 0
    shortened_games: int = 0
    suspended_games: int = 0
    neutral_site_games: int = 0
    unlinked_games: int = 0
    findings: list[Finding] = field(default_factory=list)

    @property
    def problems(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "problem"]

    @property
    def ok(self) -> bool:
        return not self.problems

    def add(self, level: str, text: str, examples: Sequence[Any] = (), count: int | None = None) -> None:
        items = [str(e) for e in examples]
        self.findings.append(Finding(level, text, items[:EXAMPLES], len(items) if count is None else count))


def expected_regular_games(settings: Settings, season: int) -> int:
    checks = settings.data_checks
    return checks.season_2020_games if season == 2020 else checks.regular_season_games


def _games(session: Session, season: int) -> list[dict[str, Any]]:
    columns = [Game.game_id, Game.game_pk, Game.us_date, Game.completed_us_date, Game.game_number, Game.game_type,
               Game.away_team_id, Game.home_team_id, Game.venue_id, Game.neutral_site, Game.scheduled_innings,
               Game.innings_played, Game.away_runs, Game.home_runs, Game.away_starter_id, Game.home_starter_id]
    found = session.execute(select(*columns).where(Game.season == season).order_by(Game.us_date, Game.game_id))
    return [dict(row._mapping) for row in found]


def check_season(session: Session, season: int, settings: Settings) -> SeasonCheck:
    """Run every check on one stored season."""
    result = SeasonCheck(season)
    games = _games(session, season)
    regular = [g for g in games if g["game_type"] == "R"]
    result.regular_games = len(regular)
    result.expected_games = expected_regular_games(settings, season)
    result.postseason_games = sum(g["game_type"] in POSTSEASON for g in games)
    result.seven_inning_games = sum(g["scheduled_innings"] == 7 for g in games)
    result.extra_inning_games = sum((g["innings_played"] or 0) > g["scheduled_innings"] for g in games)
    result.suspended_games = sum(g["completed_us_date"] is not None for g in games)
    result.neutral_site_games = sum(bool(g["neutral_site"]) for g in games)
    result.unlinked_games = sum(g["game_pk"] is None for g in games)
    if not games:
        result.add("problem", "no games stored for this season")
        return result

    names = dict(session.execute(select(Team.team_id, Team.retro_code).where(Team.season == season)).all())
    _check_counts(result, regular, settings, names)
    _check_duplicates(result, games)
    _check_innings(result, games, season)
    _check_runs_by_inning(result, session, season)
    _check_starters(result, session, games, season)
    _check_lineups(result, session, season)
    _check_lines(result, session, season)
    if result.unlinked_games:
        result.add("note", f"{result.unlinked_games} games have no MLB game ID yet, so no ballpark or first-pitch time",
                   [g["game_id"] for g in games if g["game_pk"] is None])
    if not result.postseason_games:
        result.add("problem", "no postseason games")
    if any(g["game_type"] == "P" for g in games):
        result.add("note", "postseason games whose round isn't known (they get it from MLB's schedule)",
                   [g["game_id"] for g in games if g["game_type"] == "P"])
    return result


def _check_counts(result: SeasonCheck, regular: list[dict[str, Any]], settings: Settings,
                  names: Mapping[int, str]) -> None:
    """The season's game count, explained by the teams that played more or fewer games than usual."""
    checks = settings.data_checks
    low, high = result.expected_games - checks.max_games_short, result.expected_games + checks.max_games_over
    per_team: Counter[int] = Counter()
    for game in regular:
        per_team[game["away_team_id"]] += 1
        per_team[game["home_team_id"]] += 1
    teams_expected = round(result.expected_games * 2 / max(len(per_team), 1))  # 162, or 60 in 2020
    off = sorted(f"{names.get(team, f'team {team}')} played {n}"
                 for team, n in per_team.items() if n != teams_expected)
    if not low <= result.regular_games <= high:
        result.add("problem", f"{result.regular_games:,} regular-season games, expected about "
                              f"{result.expected_games:,} (between {low:,} and {high:,})", off)
    elif result.regular_games != result.expected_games:
        result.add("note", f"{result.regular_games:,} regular-season games instead of {result.expected_games:,}. "
                           f"A team under {teams_expected} lost a game that was never made up; a team over "
                           f"{teams_expected} played a tiebreaker", off)
    if len(per_team) != 30:
        result.add("problem", f"{len(per_team)} teams played regular-season games, expected 30")
    far = sorted(f"{names.get(team, f'team {team}')} played {n}"
                 for team, n in per_team.items() if abs(n - teams_expected) > 2)
    if far:
        result.add("note", f"teams far from {teams_expected} regular-season games", far)


def _check_duplicates(result: SeasonCheck, games: list[dict[str, Any]]) -> None:
    per_day: dict[tuple[date, int], list[dict[str, Any]]] = defaultdict(list)
    for game in games:
        per_day[(game["us_date"], game["away_team_id"])].append(game)
        per_day[(game["us_date"], game["home_team_id"])].append(game)
    clashes = set()
    for (_, _), day in per_day.items():
        numbers = sorted(g["game_number"] for g in day)
        if len(day) > 2 or (len(day) == 2 and numbers != [1, 2]):
            clashes.update(g["game_id"] for g in day)
    if clashes:
        result.add("problem", "teams with two games on one day that aren't a doubleheader (stored twice?)",
                   sorted(clashes))
    pks = Counter(g["game_pk"] for g in games if g["game_pk"] is not None)
    twice = sorted(str(pk) for pk, n in pks.items() if n > 1)
    if twice:
        result.add("problem", "MLB game IDs used by two of our games", twice)


def _check_innings(result: SeasonCheck, games: list[dict[str, Any]], season: int) -> None:
    def pair(game: Mapping[str, Any]) -> frozenset[int]:
        return frozenset((game["away_team_id"], game["home_team_id"]))

    resumed = {(g["completed_us_date"], pair(g)) for g in games if g["completed_us_date"] is not None}
    wrong = []
    for game in games:
        allowed = {9}
        if season in SEVEN_INNING_SEASONS and game["game_type"] == "R" and (
                game["game_number"] in (1, 2) or (game["us_date"], pair(game)) in resumed):
            allowed.add(7)
        if game["scheduled_innings"] not in allowed:
            wrong.append(f"{game['game_id']} ({game['scheduled_innings']})")
    if wrong:
        result.add("problem", "games with unexpected scheduled innings", wrong)
    short = [g["game_id"] for g in games
             if g["innings_played"] is not None and g["innings_played"] < g["scheduled_innings"]]
    result.shortened_games = len(short)
    if short:
        result.add("note", "games ended early (shortened by rain or similar); keep them out of totals training "
                           "if a sportsbook would have voided the bet", short)
    no_innings = [g["game_id"] for g in games if g["innings_played"] is None]
    if no_innings:
        result.add("problem", "games without runs by inning", no_innings)


def _check_runs_by_inning(result: SeasonCheck, session: Session, season: int) -> None:
    inning_runs = (
        select(Linescore.game_id, Linescore.team_id, func.sum(Linescore.runs).label("runs"))
        .group_by(Linescore.game_id, Linescore.team_id)
        .subquery()
    )
    query = (
        select(TeamGame.game_id, TeamGame.team_id, TeamGame.runs, inning_runs.c.runs)
        .join(Game, Game.game_id == TeamGame.game_id)
        .outerjoin(inning_runs, and_(inning_runs.c.game_id == TeamGame.game_id,
                                     inning_runs.c.team_id == TeamGame.team_id))
        .where(Game.season == season)
    )
    wrong = [f"{gid} (team {team}: {runs} runs, innings add to {added or 0})"
             for gid, team, runs, added in session.execute(query) if (added or 0) != runs]
    if wrong:
        result.add("problem", "runs by inning that don't add up to the final score", wrong)
    per_game = select(TeamGame.game_id, func.count().label("teams")).group_by(TeamGame.game_id).subquery()
    missing = session.execute(
        select(Game.game_id).outerjoin(per_game, per_game.c.game_id == Game.game_id)
        .where(Game.season == season, or_(per_game.c.teams.is_(None), per_game.c.teams != 2))
    ).scalars().all()
    if missing:
        result.add("problem", "games without both teams' totals", missing)


def _check_starters(result: SeasonCheck, session: Session, games: list[dict[str, Any]], season: int) -> None:
    missing = [g["game_id"] for g in games if g["away_starter_id"] is None or g["home_starter_id"] is None]
    if missing:
        result.add("problem", "games without both starting pitchers", missing)
    first = {
        (gid, pid)
        for gid, pid in session.execute(
            select(PitchingLine.game_id, PitchingLine.player_id)
            .join(Game, Game.game_id == PitchingLine.game_id)
            .where(Game.season == season, PitchingLine.seq == 1)
        )
    }
    mismatch = [g["game_id"] for g in games
                for side in ("away", "home")
                if g[f"{side}_starter_id"] is not None and (g["game_id"], g[f"{side}_starter_id"]) not in first]
    if mismatch:
        result.add("problem", "starting pitchers without a pitching line as their team's first pitcher",
                   sorted(set(mismatch)))


def _check_lineups(result: SeasonCheck, session: Session, season: int) -> None:
    slots = select(LineupSlot.game_id, func.count().label("slots")).group_by(LineupSlot.game_id).subquery()
    short = session.execute(
        select(Game.game_id, slots.c.slots).outerjoin(slots, slots.c.game_id == Game.game_id)
        .where(Game.season == season, or_(slots.c.slots.is_(None), slots.c.slots != 18))
    ).all()
    if short:
        result.add("problem", "games without two full starting lineups (9 batters each)",
                   [f"{gid} ({n or 0} batters)" for gid, n in short])


def _check_lines(result: SeasonCheck, session: Session, season: int) -> None:
    batting = select(BattingLine.game_id, func.count().label("n")).group_by(BattingLine.game_id).subquery()
    few = session.execute(
        select(Game.game_id).outerjoin(batting, batting.c.game_id == Game.game_id)
        .where(Game.season == season, or_(batting.c.n.is_(None), batting.c.n < 18))
    ).scalars().all()
    if few:
        result.add("problem", "games with fewer than 18 batting lines", few)


def check_players(session: Session) -> list[Finding]:
    """Checks on the players table: temporary IDs and missing hands."""
    findings = []
    temporary = session.execute(
        select(Player.retro_id, Player.name_first, Player.name_last).where(Player.player_id < 0)
    ).all()
    if temporary:
        names = [f"{first or ''} {last or ''} ({retro})".strip() for retro, first, last in temporary]
        findings.append(Finding("note", "players with a temporary ID (the Chadwick register doesn't link them "
                                        "yet; a later backfill with --redo fixes them)", names[:EXAMPLES],
                                len(names)))
    no_hand = session.scalar(select(func.count()).select_from(Player).where(
        or_(Player.bats.is_(None), Player.throws.is_(None)))) or 0
    if no_hand:
        findings.append(Finding("note", f"{no_hand} players without a known batting or throwing hand", [], no_hand))
    return findings


# ---------------------------------------------------------------- the report


def render_report(
    checks: Iterable[SeasonCheck],
    general: Sequence[Finding] = (),
    extra_sections: Mapping[str, Sequence[str]] | None = None,
    made_on: date | None = None,
) -> str:
    """The data report as Markdown: games per season, then every problem and note."""
    checks = list(checks)
    lines = [f"# Data report{f', {made_on:%Y-%m-%d}' if made_on else ''}", ""]
    bad = sum(not c.ok for c in checks)
    lines.append("All checks passed." if not bad and not any(f.level == "problem" for f in general)
                 else f"{bad} of {len(checks)} seasons have a problem to fix or explain (listed below).")
    lines += ["", "## Games per season", "",
              "| Season | Regular season | Expected | Postseason | 7-inning | Extra innings | Ended early | "
              "Suspended | Neutral site | No MLB ID | Checks |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in checks:
        lines.append(f"| {c.season} | {c.regular_games:,} | {c.expected_games:,} | {c.postseason_games} | "
                     f"{c.seven_inning_games} | {c.extra_inning_games} | {c.shortened_games} | {c.suspended_games} | "
                     f"{c.neutral_site_games} | {c.unlinked_games} | {'OK' if c.ok else 'Problem'} |")
    for c in checks:
        if c.findings:
            lines += ["", f"## {c.season}", ""]
            lines += [f"- **{f.level.title()}:** {f.line()}" for f in c.findings]
    if general:
        lines += ["", "## Players", ""]
        lines += [f"- **{f.level.title()}:** {f.line()}" for f in general]
    for title, items in (extra_sections or {}).items():
        lines += ["", f"## {title}", ""]
        lines += [f"- {item}" for item in items] if items else ["- Nothing to report."]
    return "\n".join(lines) + "\n"
