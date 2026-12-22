"""Where the jobs get their data: the live services for today's slate, or stored history for a replay.

Live (today, no --date): MLB's schedule with the probable starters, The Odds API and
Open-Meteo, each asked fresh, and the health check before any pick.

Replay (a past day, with --date): MLB's schedule for that date (downloaded once and kept for
good, since the past doesn't change), the odds stored in data/mlb.db and the weather stored
there too. The free 2025 set's opening price stands in for 3 PM, as in the backtest; the
paid month adds real 3 PM prices. A replay never calls The Odds API: past odds cost ten
times as much, and the history already has them.

A replay sees each game as it was at the moment asked: before its first pitch a game is
"scheduled" with no score, even if MLB now lists it as final or postponed. MLB's past
schedule keeps the last probable starters it listed, which are nearly always the men who
started; a replay can't see a starter change that happened before the game.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from src.bot.outbox import outbox_sender
from src.config import Config
from src.data.errors import DataError
from src.data.fetch import Fetcher
from src.data.health import HealthRun, default_checks, run_health
from src.data.mlb_api import MlbApi
from src.data.odds_history import market_home_chances, market_prices
from src.data.odds_live import STORED, OddsLive, Quote, Reading, Taken, record_call, take_snapshot
from src.data.starters_live import SlateGame, schedule_homes, season_teams, slate_from_schedule
from src.data.tables import Weather
from src.data.teams import TeamCodes, TeamNames
from src.data.weather_forecast import forecast_games, save_forecasts, weather_infos
from src.db import Databases, open_databases
from src.features.timeline import WeatherInfo
from src.model.registry import Registry
from src.pipeline.tables import Forecast
from src.timeutil import now_utc, slate_date

PROBABLES = "probablePitcher"


class LiveSources:
    """Today's data from the live services."""

    replay = False

    def __init__(self, config: Config, root: Path, history: Engine, fetcher: Fetcher,
                 send: Callable[[str], Any] | None = None, transport: Any = None) -> None:
        self.config = config
        self.root = root
        self.history = history
        self.fetcher = fetcher
        self.send = send
        self.transport = transport
        self.mlb = MlbApi(fetcher, config.settings.sources.mlb_api_url)
        self._odds: OddsLive | None = None
        self.names = TeamNames.load(root)

    def schedule(self, day: date) -> list[Any]:
        return self.mlb.schedule(day, day, f"live/schedule_{day.isoformat()}.json", max_age_hours=0, hydrate=PROBABLES)

    def slate(self, day: date, now: datetime) -> tuple[list[SlateGame], list[str]]:
        """The day's games as MLB lists them right now."""
        return _slate(self, self.schedule(day), day, now.date())

    @property
    def odds_api(self) -> OddsLive:
        if self._odds is None:
            self._odds = OddsLive.from_config(self.config, self.fetcher)
        return self._odds

    def odds(self, session: Session, *, kind: str, day: date, now: datetime, games: Sequence[SlateGame],
             start: datetime | None = None, end: datetime | None = None, event_id: str | None = None,
             essential: bool = True, later_today: int = 0, wave: int | None = None) -> Taken:
        return take_snapshot(session, self.odds_api, self.config.settings, self.names, kind=kind, us_date=day,
                             now=now, games=games, start=start, end=end, event_id=event_id, essential=essential,
                             later_today=later_today, wave=wave)

    def weather(self, live: Session, day: date, games: Sequence[SlateGame],
                now: datetime) -> tuple[dict[str, WeatherInfo], list[str]]:
        with Session(self.history) as session:
            found = forecast_games(self.config, session, self.fetcher, day, games)
        save_forecasts(live, day, found.rows, now)
        return weather_infos(found.rows), list(found.notes)

    def health(self, live: Engine, live_path: Path, day: date) -> HealthRun | None:
        checks = default_checks(self.config, self.history, live_path, day, self.transport, live=live)
        return run_health(live, checks, send=outbox_sender(live, self.send, now_utc()))


class ReplaySources:
    """A past day's data, from what's stored, as it was known at the moment asked."""

    replay = True

    def __init__(self, config: Config, root: Path, history: Engine, fetcher: Fetcher) -> None:
        self.config = config
        self.root = root
        self.history = history
        self.fetcher = fetcher
        self.mlb = MlbApi(fetcher, config.settings.sources.mlb_api_url)
        self.send = None

    def schedule(self, day: date) -> list[Any]:
        return self.mlb.schedule(day, day, f"schedule/day/{day.isoformat()}.json", max_age_hours=None,
                                 hydrate=PROBABLES)

    def slate(self, day: date, now: datetime) -> tuple[list[SlateGame], list[str]]:
        games, notes = _slate(self, self.schedule(day), day, now.date())
        return [as_known_at(g, now) for g in games], notes

    def odds(self, session: Session, *, kind: str, day: date, now: datetime, games: Sequence[SlateGame],
             start: datetime | None = None, end: datetime | None = None, event_id: str | None = None,
             essential: bool = True, later_today: int = 0, wave: int | None = None) -> Taken:
        """The stored odds for these games: 3 PM (the opening for 2025) or the close. Costs nothing."""
        moment = "closing" if kind == "closing" else "3pm"
        seasons = sorted({g.season for g in games}) or [day.year]
        with Session(self.history) as history:
            chances = market_home_chances(history, seasons, moment)
            prices = market_prices(history, seasons, moment)
        quotes = []
        for game in games:
            if game.game_id in chances and {"home", "away"} <= set(prices.get(game.game_id, {})):
                price = prices[game.game_id]
                quotes.append(Quote(game.game_id, "moneyline", None, price["home"], price["away"],
                                    chances[game.game_id], 1))
        note = ("stored odds from data/mlb.db (in 2025 the free set's opening price stands in for 3 PM)"
                if moment == "3pm" else "stored closing odds from data/mlb.db")
        call = record_call(session, us_date=day, kind=kind, taken_at=now, source=STORED, quotes=quotes, wave=wave,
                           event_id=event_id, note=note)
        return Taken(call, Reading(quotes=quotes))

    def weather(self, live: Session, day: date, games: Sequence[SlateGame],
                now: datetime) -> tuple[dict[str, WeatherInfo], list[str]]:
        ids = [g.game_id for g in games]
        with Session(self.history) as history:
            rows = [{c.name: getattr(w, c.name) for c in Weather.__table__.columns}
                    for w in history.scalars(select(Weather).where(Weather.game_id.in_(ids)))]
        for row in rows:
            row["source"] = "stored"
        save_forecasts(live, day, rows, now)
        missing = [i for i in ids if i not in {r["game_id"] for r in rows}]
        return weather_infos(rows), [f"no stored weather for {len(missing)} games"] if missing else []

    def health(self, live: Engine, live_path: Path, day: date) -> HealthRun | None:
        return None  # a past day's health can't be checked now


def _slate(sources: LiveSources | ReplaySources, entries: list[Any], day: date,
           today: date) -> tuple[list[SlateGame], list[str]]:
    settings = sources.config.settings
    season = entries[0].season if entries else day.year
    homes = schedule_homes(sources.mlb.season_schedule(season, today), settings.data_checks.neutral_site_max_games)
    with Session(sources.history) as session:
        teams = season_teams(session, season)
    return slate_from_schedule(entries, day, TeamCodes.load(sources.root), teams, homes)


def as_known_at(game: SlateGame, now: datetime) -> SlateGame:
    """A game as it was before its first pitch: scheduled, with no score yet."""
    if game.first_pitch_utc is not None and now < game.first_pitch_utc:
        return replace(game, state="scheduled", status="Scheduled", away_score=None, home_score=None, innings=None)
    return game


@dataclass
class Job:
    """Everything one run of a pipeline job needs."""

    config: Config
    root: Path
    dbs: Databases
    registry: Registry
    sources: LiveSources | ReplaySources

    @property
    def replay(self) -> bool:
        return self.sources.replay

    @property
    def settings(self) -> Any:
        return self.config.settings


def stored_forecast_infos(live: Session, day: date) -> dict[str, WeatherInfo]:
    rows = live.scalars(select(Forecast).where(Forecast.us_date == day))
    return {f.game_id: WeatherInfo(f.roof, f.temperature_c, f.wind_out_kmh, f.precip_mm) for f in rows}


def current_slate(now: datetime, settings: Any) -> date:
    """The US date the jobs work on now: the one whose 3 PM has passed, allowing a slightly early start."""
    return slate_date(now + timedelta(minutes=int(settings.pipeline.early_start_minutes)))


def resolve_day(asked: date | None, now: datetime, settings: Any) -> tuple[date, bool]:
    """The US date to work on, and whether it's a replay (a past day, into replay.db)."""
    today = current_slate(now, settings)
    if asked is None or asked == today:
        return today, False
    if asked > today:
        raise DataError(f"{asked} hasn't come yet: the current slate is {today}. A job works on today's slate, or "
                        "replays a past day with --date.")
    return asked, True


def open_job(config: Config, root: Path, replay: bool, send: Callable[[str], Any] | None = None,
             transport: Any = None) -> Job:
    """The databases, the saved models and the data sources for one job. Close it with job.dbs.dispose()."""
    dbs = open_databases(config, replay=replay)
    fetcher = Fetcher.from_config(config, transport)
    sources: LiveSources | ReplaySources
    if replay:
        sources = ReplaySources(config, root, dbs.history, fetcher)
    else:
        sources = LiveSources(config, root, dbs.history, fetcher, send, transport)
    return Job(config, root, dbs, Registry.load(root), sources)
