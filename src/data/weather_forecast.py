"""Today's weather forecast at each ballpark, for the daily job's games.

Live picks read the same forecasts the model learned from: Open-Meteo's Previous Runs API,
"day 1" values, made 24 hours before the hour they describe (docs/decisions.md explains
why a fresher forecast would be a different kind of number). Each game gets the values for
its first pitch rounded to the nearest hour, rain added up over its first 3 hours, and the
wind turned into "blowing out to center field" with the park's direction. A dome gets
neutral values; a retractable roof keeps the real forecast.

One call per outdoor park, kept in data/raw/open_meteo/live/<date>/ so a second run of the
daily job reuses it. The forecast feeds the totals model (week 10); the moneyline model
doesn't use weather, so a broken forecast turns off totals picks only (see health.py).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy.orm import Session

from src.config import Config
from src.data.fetch import Fetcher
from src.data.starters_live import SlateGame
from src.data.weather import VARIABLES, GameAt, Hours, SeasonWeather, all_parks, build_season, parse_hours
from src.features.timeline import WeatherInfo
from src.pipeline.tables import Forecast


class LiveForecasts:
    """Open-Meteo's day-1 forecasts for one US date's games, asked once per park and kept for the day."""

    def __init__(self, fetcher: Fetcher, url: str, day: date) -> None:
        self.fetcher = fetcher
        self.url = url
        self.day = day

    def hours(self, season: int, venue_id: int, latitude: float, longitude: float, start: date, end: date) -> Hours:
        """Every hour from start to end (UTC dates) at one ballpark (the same shape weather.py's history uses)."""
        params = {
            "latitude": f"{latitude:.4f}",
            "longitude": f"{longitude:.4f}",
            "hourly": ",".join(VARIABLES),
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "timezone": "GMT",
            "temperature_unit": "celsius",
            "wind_speed_unit": "kmh",
            "precipitation_unit": "mm",
        }
        name = f"open_meteo/live/{self.day.isoformat()}/venue_{venue_id}.json"
        return parse_hours(self.fetcher.get_json(self.url, name, params))


def forecast_games(config: Config, session: Session, fetcher: Fetcher, day: date,
                   games: Sequence[SlateGame]) -> SeasonWeather:
    """Forecast rows for the day's games (in the weather table's shape), with notes on any game left without one."""
    settings = config.settings.weather
    source = LiveForecasts(fetcher, config.settings.sources.open_meteo_previous_runs_url, day)
    wanted = [GameAt(g.game_id, g.us_date, g.venue_id, g.first_pitch_utc) for g in games if g.played]
    return build_season(day.year, wanted, all_parks(session), source, settings.game_hours,
                        settings.dome_temperature_c, settings.dome_humidity_pct)


def save_forecasts(session: Session, day: date, rows: Iterable[Mapping[str, Any]], now: datetime) -> int:
    """Store the day's forecasts in live.db, replacing any earlier ones for the same games."""
    count = 0
    for row in rows:
        values = {k: row.get(k) for k in ("venue_id", "roof", "forecast_for_utc", "lead_hours", "temperature_c",
                                          "humidity_pct", "wind_kmh", "wind_from_deg", "wind_out_kmh", "precip_mm",
                                          "source")}
        found = session.get(Forecast, row["game_id"])
        if found is None:
            session.add(Forecast(game_id=row["game_id"], us_date=day, fetched_at=now, **values))
        else:
            for name, value in values.items():
                setattr(found, name, value)
            found.fetched_at = now
        count += 1
    return count


def weather_infos(rows: Iterable[Mapping[str, Any]]) -> dict[str, WeatherInfo]:
    """The forecasts as the feature walk's lookups want them, by game ID."""
    return {row["game_id"]: WeatherInfo(row["roof"], row.get("temperature_c"), row.get("wind_out_kmh"),
                                        row.get("precip_mm")) for row in rows}
