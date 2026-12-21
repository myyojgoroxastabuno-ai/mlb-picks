"""python manage.py backfill-extra: weather and past odds on top of the game history.

It works in parts, each saved in one go and noted in the loads table, so a stopped run
carries on from the first unfinished part the next time:

1. for each season from settings weather.first_season (2024), weather: the day-ahead
   forecast for every game (src/data/weather.py);
2. odds_free: the free 2025 odds set, loaded and linked to our games (src/data/odds_history.py);
3. only with --paid-odds, for each season in odds_api.history_seasons, odds_api: The Odds
   API's 07:00 UTC snapshots (src/data/odds_api.py), which need the paid month;
4. the report, reports/extra_report_<date>.md, with weather and odds coverage (every run).

It needs the game history first (python manage.py backfill). --redo builds the parts again
from the saved downloads.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from src.config import Config
from src.data import odds_api, odds_history, weather
from src.data.errors import DataError
from src.data.fetch import Fetcher, FetchError, Transport
from src.data.tables import Game, Weather, loaded_parts, mark_loaded, replace_notes, stored_notes
from src.data.teams import TeamNames
from src.db import Databases
from src.logs import get_logger

NOTES_SHOWN = 40

log = get_logger("backfill-extra")


class ExtraIncompleteError(DataError):
    """Some parts couldn't finish, usually because a site couldn't be reached."""


@dataclass
class ExtraResult:
    """What one run of backfill-extra did."""

    done: list[str] = field(default_factory=list)  # parts finished this run
    skipped: list[str] = field(default_factory=list)  # parts finished before
    failed: list[str] = field(default_factory=list)  # parts that couldn't finish, and why
    report_path: Path | None = None

    def summary(self) -> str:
        parts = [f"{len(self.done)} parts done", f"{len(self.skipped)} already done"]
        if self.failed:
            parts.append(f"{len(self.failed)} to retry")
        return ", ".join(parts)


class BackfillExtra:
    """One run of backfill-extra. See the module's description for the parts."""

    def __init__(self, config: Config, dbs: Databases, today: date, transport: Transport | None = None,
                 progress: Callable[[str], None] | None = None) -> None:
        self.config = config
        self.dbs = dbs
        self.today = today
        self.fetcher = Fetcher.from_config(config, transport)
        self.names = TeamNames.load(config.root)
        self.say = progress or log.info
        self.result = ExtraResult()

    def session(self) -> Session:
        return Session(self.dbs.history)

    def weather_seasons(self) -> list[int]:
        settings = self.config.settings
        return list(range(settings.weather.first_season, settings.history.last_season + 1))

    def run(self, redo: bool = False, paid_odds: bool = False) -> ExtraResult:
        with self.session() as session:
            done = set(loaded_parts(session))
        parts: list[tuple[int, str, Callable[..., Any]]] = [(s, "weather", self.load_weather)
                                                            for s in self.weather_seasons()]
        parts.append((2025, "odds_free", self.load_free_odds))
        if paid_odds:
            parts += [(s, "odds_api", self.load_paid_odds) for s in self.config.settings.odds_api.history_seasons]
        for season, part, work in parts:
            label = f"{season} {part}"
            if not redo and (season, part) in done:
                self.result.skipped.append(label)
                continue
            if self._try(label, work, season):
                self.result.done.append(label)
        self.write_report()
        return self.result

    def _try(self, label: str, work: Callable[..., Any], *args: Any) -> bool:
        """Run one part; a site that can't be reached, or the credit limit, is noted and the run carries on."""
        try:
            work(*args)
            return True
        except (FetchError, odds_api.OddsApiError, weather.WeatherError, odds_history.OddsError) as err:
            self.result.failed.append(f"{label}: {err}")
            log.warning("%s didn't finish: %s", label, err)
            return False

    def _needs_games(self, session: Session, season: int) -> None:
        if not session.scalar(select(func.count()).select_from(Game).where(Game.season == season)):
            raise odds_history.OddsError(f"No {season} games are stored yet. Run python manage.py backfill first.")

    def load_weather(self, season: int) -> None:
        self.say(f"{season}: day-ahead weather from Open-Meteo (one download per ballpark, kept for next time)...")
        with self.session() as session, session.begin():
            self._needs_games(session, season)
            result = weather.load_season(session, self.fetcher, self.config, season)
            saved = weather.save_season(session, result)
            replace_notes(session, season, "weather", result.notes)
            mark_loaded(session, season, "weather", saved, result.summary())
        self.say(f"{season}: weather saved, {result.summary()}.")

    def load_free_odds(self, season: int) -> None:
        self.say("2025: the free odds set (Hugging Face, CC BY 4.0)...")
        path = odds_history.download_free_set(self.fetcher, self.config)
        odds = odds_history.read_free_set(path, self.names)
        with self.session() as session, session.begin():
            self._needs_games(session, season)
            saved = odds_history.save_rows(session, odds)
            link = odds_history.link_season(session, odds.source, season)
            replace_notes(session, season, "odds_free", odds.notes + link.notes)
            mark_loaded(session, season, "odds_free", saved, link.summary())
        self.say(f"2025: {saved:,} odds rows saved; {link.summary()}.")

    def load_paid_odds(self, season: int) -> None:
        settings = self.config.settings.odds_api
        api = odds_api.OddsApi.from_config(self.config, self.fetcher)
        self.say(f"{season}: The Odds API's 07:00 UTC snapshots (paid plan; {settings.history_credit_limit:,} "
                 "credit limit)...")
        with self.session() as session:
            self._needs_games(session, season)
            download = odds_api.download_season(api, session, self.names, season, settings.history_bookmakers,
                                                self.say)
        assert download.rows is not None
        with self.session() as session, session.begin():
            saved = odds_history.save_rows(session, download.rows)
            link = odds_history.link_season(session, odds_history.API_SOURCE, season)
            replace_notes(session, season, "odds_api", download.rows.notes + link.notes)
            mark_loaded(session, season, "odds_api", saved, f"{link.summary()}; {api.counter.describe()}")
        self.say(f"{season}: {saved:,} odds rows from {download.days} days ({download.downloaded} downloaded now); "
                 f"{link.summary()}. {api.counter.describe()}.")

    def write_report(self) -> None:
        settings = self.config.settings
        seasons = list(range(min([*settings.odds_api.history_seasons, 2025]), settings.history.last_season + 1))
        with self.session() as session:
            notes = stored_notes(session)
            weather_lines = self._weather_table(session)
            cov = odds_history.coverage(session, seasons)
            odd = odds_history.odd_prices(session)
            done = set(loaded_parts(session))
        waiting = [s for s in settings.odds_api.history_seasons if (s, "odds_api") not in done]
        lines = [f"# Weather and odds report, {self.today:%Y-%m-%d}", ""]
        if self.result.failed:
            lines += ["## Parts to retry (run backfill-extra again)", ""]
            lines += [f"- {item}" for item in self.result.failed] + [""]
        lines += ["## Day-ahead weather (Open-Meteo)", "",
                  f"Games from {settings.weather.first_season} on. A dome gets neutral values; a retractable roof is "
                  "marked unknown, because the team decides after the prediction moment.", ""]
        lines += [*weather_lines, ""]
        lines += ["## Odds coverage", "",
                  "Regular-season games with a price for both sides. 2025's 3 PM prices are the free set's "
                  "opening prices (its totals have the opening line but no opening price).", ""]
        lines += [*odds_history.render_coverage(cov, waiting), ""]
        if waiting:
            lines += [f"Seasons waiting for The Odds API's paid month: {', '.join(map(str, waiting))}. Myyo chose to "
                      "paper-test first (docs/decisions.md).", ""]
        if odd:
            lines += ["## Prices no bookmaker offers (below 1.01 or above 50)", ""] + [f"- {x}" for x in odd] + [""]
        for (season, part), items in sorted(notes.items()):
            if part in ("weather", "odds_free", "odds_api") and items:
                shown = items[:NOTES_SHOWN]
                if len(items) > NOTES_SHOWN:
                    shown.append(f"... and {len(items) - NOTES_SHOWN} more")
                lines += [f"## {season}: notes from {part}", ""] + [f"- {item}" for item in shown] + [""]
        reports = self.config.path("reports")
        reports.mkdir(parents=True, exist_ok=True)
        path = reports / f"extra_report_{self.today:%Y-%m-%d}.md"
        path.write_text("\n".join(lines), encoding="utf-8")
        self.result.report_path = path
        self.say(f"Report: {path.relative_to(self.config.root).as_posix()}")

    def _weather_table(self, session: Session) -> list[str]:
        lines = ["| Season | Games | With weather | Under a dome | Retractable roof | Missing a value |",
                 "|---|---|---|---|---|---|"]
        for season in self.weather_seasons():
            games = session.scalar(select(func.count()).select_from(Game).where(Game.season == season)) or 0
            in_season = Weather.game_id.in_(select(Game.game_id).where(Game.season == season))
            missing = (Weather.temperature_c.is_(None)) | (Weather.wind_kmh.is_(None)) | (Weather.precip_mm.is_(None))
            rows = session.execute(select(
                func.count(), _count_if(Weather.roof == "closed"), _count_if(Weather.roof == "unknown"),
                _count_if(missing),
            ).where(in_season)).one()
            total, domes, retractable, missing = (int(x or 0) for x in rows)
            lines.append(f"| {season} | {games:,} | {total:,} | {domes:,} | {retractable:,} | {missing:,} |")
        return lines


def _count_if(condition: Any) -> Any:
    """SQL that counts the rows where a condition holds (a plain sum of a condition reads back as true/false)."""
    return func.sum(case((condition, 1), else_=0))


def run_extra(config: Config, dbs: Databases, today: date, redo: bool = False, paid_odds: bool = False,
              transport: Transport | None = None) -> ExtraResult:
    """Run backfill-extra, then raise ExtraIncompleteError if a part must be retried."""
    result = BackfillExtra(config, dbs, today, transport).run(redo, paid_odds)
    if result.failed:
        raise ExtraIncompleteError(
            f"backfill-extra saved what it could, but {len(result.failed)} parts couldn't finish:\n  "
            + "\n  ".join(result.failed) + "\nRun the same command again later; it carries on from there."
        )
    return result
