"""Join every feature group into the `features` table, with the labels, and check it for leakage.

    python manage.py build-features                     every season (settings history.first_season to last_season)
    python manage.py build-features --from 2024 --to 2026
    python manage.py build-features --date 2026-07-04   one day as a readable table (nothing saved)
    python manage.py build-features --game NYA202607040 every feature of one game, and its starters' last 5 starts
    python manage.py build-features --check-leakage 10  rebuild 10 random games from only what was known then

One row per game: its features, made as of 07:00 UTC on its US date from games finished on
earlier dates (see timeline.py), and its labels: who won, each team's runs and the total.
The table is rebuilt from the history in data/mlb.db, so it's never the only copy of anything.
"""

from __future__ import annotations

import hashlib
import json
import random
import time
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy import Column, Date, Engine, Float, Integer, MetaData, String, Table, delete, inspect, select
from sqlalchemy.orm import Session

from src.config import Config
from src.data.errors import DataError
from src.data.tables import Player, Team
from src.db import UTCDateTime
from src.features import bullpen, context, park_weather, pitchers, team_form, team_offense
from src.features.bullpen import Bullpens
from src.features.context import Context
from src.features.park_weather import ParksAndWeather
from src.features.pitchers import Starters
from src.features.shrink import League
from src.features.spec import Feature, columns, show
from src.features.team_form import TeamForm
from src.features.team_offense import Offenses
from src.features.timeline import GameInfo, GameResult, Group, Lookups, Values, load_history, walk
from src.logs import get_logger
from src.timeutil import now_utc

log = get_logger("features")

GROUPS: list[tuple[str, list[Feature]]] = [
    ("Starting pitchers", pitchers.FEATURES),
    ("Bullpens", bullpen.FEATURES),
    ("Team hitting", team_offense.FEATURES),
    ("Team form", team_form.FEATURES),
    ("Park and weather", park_weather.FEATURES),
    ("Context", context.FEATURES),
]
ALL_FEATURES: list[Feature] = [f for _, group in GROUPS for f in group]
FEATURE_COLUMNS: list[str] = columns(ALL_FEATURES)
LABELS = ("home_win", "away_runs", "home_runs", "total_runs")

FEATURES_METADATA = MetaData()
features_table = Table(
    "features", FEATURES_METADATA,
    Column("game_id", String(12), primary_key=True),
    Column("season", Integer, index=True),
    Column("us_date", Date, index=True),
    Column("away_team_id", Integer),
    Column("home_team_id", Integer),
    *[Column(name, Float) for name in FEATURE_COLUMNS],
    Column("home_win", Integer),  # 1 home team won, 0 away team won, empty for a tie
    Column("away_runs", Integer),
    Column("home_runs", Integer),
    Column("total_runs", Integer),
    Column("feature_version", String(12)),
    Column("built_at", UTCDateTime),
)


class FeatureError(DataError):
    """The features can't be built or checked. The message says what to do."""


def make_groups(settings: Any, lookups: Lookups) -> list[Group]:
    """Every feature group, the league averages first, ready for a walk."""
    league = League(lookups, settings.features.shrink.league_bf)
    return [league, Starters(settings, lookups, league), Bullpens(settings, league),
            Offenses(settings, lookups, league), TeamForm(settings, lookups, league),
            ParksAndWeather(settings, lookups, league), Context(settings)]


def feature_version(settings: Any) -> str:
    """A short fingerprint of the feature list and the [features] settings, so a model knows what it learned from."""
    text = json.dumps({"columns": FEATURE_COLUMNS, "settings": _plain(settings.features)}, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _plain(value: Any) -> Any:
    if hasattr(value, "items"):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def labels(result: GameResult | None) -> dict[str, int | None]:
    if result is None:
        return dict.fromkeys(LABELS)
    away, home = result.away.runs, result.home.runs
    return {"home_win": None if away == home else int(home > away), "away_runs": away, "home_runs": home,
            "total_runs": away + home}


# ---------------------------------------------------------------- building and saving


@dataclass
class BuildResult:
    seasons: tuple[int, int]
    games: int = 0
    no_starter: int = 0
    seconds: float = 0.0
    version: str = ""
    rebuilt_table: bool = False

    def summary(self) -> str:
        text = (f"{self.games:,} games from {self.seasons[0]} to {self.seasons[1]} in {self.seconds:.0f} s "
                f"(feature version {self.version})")
        if self.no_starter:
            text += f"; {self.no_starter} games have no starting pitcher stored, so their starter numbers are empty"
        return text


def ensure_table(engine: Engine) -> bool:
    """Create the features table, or make it again if the feature list changed. True if it was made again."""
    existing = inspect(engine)
    if not existing.has_table("features"):
        features_table.create(engine)
        return False
    have = [c["name"] for c in existing.get_columns("features")]
    if have == [c.name for c in features_table.columns]:
        return False
    log.info("The feature list changed since the last build, so the features table starts again from scratch.")
    features_table.drop(engine)
    features_table.create(engine)
    return True


def build(config: Config, engine: Engine, first: int, last: int) -> BuildResult:
    """Build and save the features of every stored game from season first to last."""
    started = time.monotonic()
    rebuilt = ensure_table(engine)
    if rebuilt:
        first, last = config.settings.history.first_season, config.settings.history.last_season
    results, lookups = load_history(engine)
    if not results:
        raise FeatureError("data/mlb.db has no games yet. Run python manage.py backfill first.")
    by_id = {r.info.game_id: r for r in results}
    targets = [r.info for r in results if first <= r.info.season <= last]
    version = feature_version(config.settings)
    built_at = now_utc()
    rows = []
    out = BuildResult((first, last), version=version, rebuilt_table=rebuilt)
    for game, values in walk(results, targets, make_groups(config.settings, lookups)):
        rows.append(_row(game, values, by_id.get(game.game_id), version, built_at))
        out.no_starter += game.away_starter_id is None or game.home_starter_id is None
    with Session(engine) as session, session.begin():
        session.execute(delete(features_table).where(features_table.c.season.between(first, last)))
        for start in range(0, len(rows), 1000):
            session.execute(features_table.insert(), rows[start:start + 1000])
    out.games = len(rows)
    out.seconds = time.monotonic() - started
    return out


def _row(game: GameInfo, values: Values, result: GameResult | None, version: str,
         built_at: datetime) -> dict[str, Any]:
    return {"game_id": game.game_id, "season": game.season, "us_date": game.us_date,
            "away_team_id": game.away_team_id, "home_team_id": game.home_team_id,
            **{name: values.get(name) for name in FEATURE_COLUMNS}, **labels(result),
            "feature_version": version, "built_at": built_at}


def build_day(config: Config, results: list[GameResult], lookups: Lookups,
              day: date) -> list[tuple[GameInfo, Values]]:
    """The features of one day's stored games, from only the games finished before it."""
    targets = [r.info for r in results if r.info.us_date == day]
    return list(walk(results, targets, make_groups(config.settings, lookups), until=day))


# ---------------------------------------------------------------- reading it like a person


@dataclass
class Names:
    teams: dict[tuple[int, int], str] = field(default_factory=dict)  # (season, team) -> code like NYA
    team_names: dict[tuple[int, int], str] = field(default_factory=dict)
    players: dict[int, str] = field(default_factory=dict)  # player -> last name

    @classmethod
    def load(cls, engine: Engine) -> Names:
        names = cls()
        with Session(engine) as session:
            for team in session.scalars(select(Team)):
                names.teams[(team.season, team.team_id)] = team.retro_code
                names.team_names[(team.season, team.team_id)] = team.name
            for player_id, last in session.execute(select(Player.player_id, Player.name_last)):
                names.players[player_id] = last or str(player_id)
        return names

    def team(self, season: int, team_id: int) -> str:
        return self.teams.get((season, team_id), str(team_id))

    def player(self, player_id: int | None) -> str:
        return "unknown" if player_id is None else self.players.get(player_id, str(player_id))


def _pair(values: Values, name: str, kind: str) -> str:
    return f"{show(kind, values.get(name.format(side='away')))} / {show(kind, values.get(name.format(side='home')))}"


def day_table(day: date, rows: Sequence[tuple[GameInfo, Values]], names: Names) -> str:
    """One day's games with their key features, readable on a laptop screen."""
    lines = [f"Features for {day:%a %d %b %Y} · {len(rows)} game{'s' if len(rows) != 1 else ''}",
             "Made as of 3:00 PM Manila (07:00 UTC) that day: only games finished on earlier US dates count.",
             "Numbers are away / home. Every feature of one game: python manage.py build-features --game <game ID>", ""]
    if not rows:
        lines.append("No stored games on this date. Live days come with Phase 6's daily job.")
        return "\n".join(lines)
    header = ("Game", "Matchup", "Starters", "K% last 5", "Bullpen FIP", "wOBA vs hand", "Elo home", "Park", "Temp")
    table = [header]
    for game, values in rows:
        starters = " / ".join(f"{names.player(game.starter(side))} {_hand(values.get(f'{side}_sp_throws_left'))}"
                              for side in ("away", "home"))
        table.append((game.game_id, f"{names.team(game.season, game.away_team_id)} @ "
                                    f"{names.team(game.season, game.home_team_id)}", starters,
                      _pair(values, "{side}_sp_k_rate_l5", "share"), _pair(values, "{side}_bp_fip_30d", "number"),
                      _pair(values, "{side}_off_woba_vs_hand_60d", "rate"),
                      show("share", values.get("elo_home_win_prob")), show("factor", values.get("park_factor")),
                      show("temperature", values.get("temperature_c"))))
    widths = [max(len(str(row[i])) for row in table) for i in range(len(header))]
    lines += ["  ".join(str(cell).ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
              for row in table]
    return "\n".join(lines)


def _hand(throws_left: float | None) -> str:
    return "?" if throws_left is None else ("L" if throws_left else "R")


def game_detail(game: GameInfo, values: Values, names: Names, results: Iterable[GameResult],
                recent: int) -> str:
    """Every feature of one game, side by side, then each starter's last starts for a hand check."""
    away, home = names.team(game.season, game.away_team_id), names.team(game.season, game.home_team_id)
    lines = [f"{game.game_id}: {away} at {home}, {game.us_date:%a %d %b %Y}",
             "Made as of 3:00 PM Manila (07:00 UTC) that day: only games finished on earlier US dates count.", ""]
    width = max(len(f.name.replace("{side}_", "")) for f in ALL_FEATURES) + 2
    for title, group in GROUPS:
        lines.append(f"{title}:".ljust(width + 2) + (f"{away:>14}  {home:>14}" if any(f.per_side for f in group)
                                                     else ""))
        for feature in group:
            label = feature.name.replace("{side}_", "")
            if feature.per_side:
                cells = [show(feature.kind, values.get(feature.column(side))) for side in ("away", "home")]
                lines.append(f"  {label.ljust(width)}{cells[0]:>14}  {cells[1]:>14}")
            else:
                lines.append(f"  {label.ljust(width)}{show(feature.kind, values.get(feature.name)):>14}")
        lines.append("")
    for side in ("away", "home"):
        lines += starter_starts(game, side, names, results, recent)
    return "\n".join(lines).rstrip()


def starter_starts(game: GameInfo, side: str, names: Names, results: Iterable[GameResult], recent: int) -> list[str]:
    """A starter's last starts before this game, with the raw rates the shrunk features start from."""
    pid = game.starter(side)
    if pid is None:
        return [f"The {side} starter isn't known.", ""]
    starts = sorted(((r.info.us_date, line) for r in results if r.known_on < game.us_date
                     for line in r.pitchers if line.player_id == pid and line.seq == 1), key=lambda x: x[0])
    shown = starts[-recent:]
    if not shown:
        return [f"{names.player(pid)} ({side} starter) has no earlier start, so his last-5 numbers lean on his "
                "season and the league.", ""]
    lines = [f"{names.player(pid)} ({side} starter): his last {len(shown)} starts before this game"]
    lines.append("  date         batters  strikeouts  walks  home runs")
    for day, line in shown:
        lines.append(f"  {day:%Y-%m-%d}  {line.bf:>7}  {line.k:>10}  {line.bb:>5}  {line.hr:>9}")
    bf = sum(line.bf for _, line in shown)
    for stat, word in (("k", "strikeouts"), ("bb", "walks"), ("hr", "home runs")):
        total = sum(getattr(line, stat) for _, line in shown)
        lines.append(f"  {word}: {total} of {bf} batters = {total / bf:.1%} before shrinking" if bf
                     else f"  {word}: no batters faced")
    lines.append("  The sp_..._l5 features above are these rates blended with his season rate "
                 "(see features.shrink.starter_bf).")
    return [*lines, ""]


# ---------------------------------------------------------------- the leakage check


@dataclass
class LeakageResult:
    checked: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def summary(self) -> str:
        if self.problems:
            return f"{len(self.problems)} of {len(self.checked)} games changed when rebuilt: leakage or a bug"
        return f"all {len(self.checked)} games rebuilt exactly from only what was known at their prediction moment"


def stored_rows(engine: Engine, game_ids: Iterable[str] | None = None) -> dict[str, dict[str, Any]]:
    if not inspect(engine).has_table("features"):
        return {}
    query = select(features_table)
    if game_ids is not None:
        query = query.where(features_table.c.game_id.in_(list(game_ids)))
    with engine.connect() as connection:
        return {row["game_id"]: dict(row) for row in connection.execute(query).mappings()}


def rebuild_as_of(config: Config, results: Sequence[GameResult], lookups: Lookups,
                  targets: Sequence[GameInfo]) -> dict[str, Values]:
    """Rebuild these games (all on one US date) from only the games finished before that date."""
    day = targets[0].us_date
    known = [r for r in results if r.known_on < day]  # nothing from the same date, nothing later
    return {g.game_id: v for g, v in walk(known, targets, make_groups(config.settings, lookups))}


def leakage_check(config: Config, engine: Engine, samples: int, seed: int = 2027,
                  results: Sequence[GameResult] | None = None, lookups: Lookups | None = None) -> LeakageResult:
    """Pick random stored games, rebuild each from only what was known at its prediction moment, compare exactly."""
    stored = stored_rows(engine)
    if not stored:
        raise FeatureError("The features table is empty. Run python manage.py build-features first.")
    if results is None or lookups is None:
        results, lookups = load_history(engine)
    picked = random.Random(seed).sample(sorted(stored), min(samples, len(stored)))
    info = {r.info.game_id: r.info for r in results}
    by_day: dict[date, list[GameInfo]] = defaultdict(list)
    for game_id in picked:
        if game_id in info:
            by_day[info[game_id].us_date].append(info[game_id])
    out = LeakageResult()
    for day in sorted(by_day):
        rebuilt = rebuild_as_of(config, results, lookups, by_day[day])
        for game in by_day[day]:
            out.checked.append(game.game_id)
            row = stored[game.game_id]
            changed = [name for name in FEATURE_COLUMNS if row[name] != rebuilt[game.game_id].get(name)]
            if changed:
                out.problems.append(f"{game.game_id}: {', '.join(changed[:5])}"
                                    + (f" and {len(changed) - 5} more" if len(changed) > 5 else ""))
    return out


# ---------------------------------------------------------------- the data dictionary


def dictionary_markdown() -> str:
    """The Features section of docs/data_dictionary.md, made from the feature lists so the two never differ."""
    lines = ["| Feature | Meaning | Known by 07:00 UTC on the game's US date because | Reason template |",
             "|---|---|---|---|"]
    for title, group in GROUPS:
        lines.append(f"| **{title}** | | | |")
        for f in group:
            names = ", ".join(f"`{c}`" for c in f.columns())
            meaning = f.meaning + (" Totals only." if f.markets == ("total",) else "")
            lines.append(f"| {names} | {meaning} | {f.known_because} | \"{f.reason}\" |")
    return "\n".join(lines)
