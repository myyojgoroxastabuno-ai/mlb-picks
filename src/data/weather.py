"""Day-ahead weather for every game from 2024: Open-Meteo's archive of past forecasts.

The Prediction contract only knows weather forecasts issued before 07:00 UTC on the
game's US date. Open-Meteo's Previous Runs API keeps every forecast by how far ahead it
was made: a "previous_day1" value was predicted 24 hours before the hour it describes.
For a first pitch before 06:00 UTC the next day (every MLB start time; the latest is
about 02:15 UTC), that value comes from a model run that started before 06:00 UTC on the
game's date and was published by about 07:00 UTC, so it was known at the prediction
moment. A later first pitch gets no weather and a note.

One request per ballpark per season gets every hour of the season at once. The replies
are kept in data/raw/open_meteo/, so nothing downloads twice.

- Domes: roof "closed" and the neutral indoor values from settings [weather]; no download.
- Retractable roofs: roof "unknown", because the team decides too late for the
  prediction moment, with the outdoor forecast.
- Wind: Open-Meteo gives the direction the wind comes FROM, as weather reports do. The
  part blowing out toward center field is speed x cos(direction it blows TO minus the
  direction of center field), so wind from behind home plate toward center field counts
  as blowing out (above 0), and wind from center field toward home plate as blowing in.
- Open-Meteo's archive has no rain chance, so we keep the forecast rain amount (mm) over
  the game's first hours, which the live forecast has too.

Credit: weather data by Open-Meteo.com, under CC BY 4.0 (see the README).
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from src.config import Config
from src.data.errors import DataError
from src.data.fetch import Fetcher
from src.data.tables import Game, Venue, Weather

LEAD_HOURS = 24  # the previous_day1 values: predicted 24 hours ahead
VARIABLES = {  # Open-Meteo's hourly variable -> our name
    "temperature_2m_previous_day1": "temperature_c",
    "relative_humidity_2m_previous_day1": "humidity_pct",
    "wind_speed_10m_previous_day1": "wind_kmh",
    "wind_direction_10m_previous_day1": "wind_from_deg",
    "precipitation_previous_day1": "precip_mm",
}
LATEST_KNOWN_HOUR = timedelta(days=1, hours=6)  # a day-1 forecast is known for hours before 06:00 UTC the next day


class WeatherError(DataError):
    """Open-Meteo sent something we can't read. The message says what."""


Hours = dict[datetime, dict[str, float | None]]  # each hour's values, keyed by the hour in UTC


@dataclass
class SeasonWeather:
    """One season's weather rows, before they're saved, with notes for the data report."""

    season: int
    rows: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def summary(self) -> str:
        domes = sum(row["roof"] == "closed" for row in self.rows)
        return f"{len(self.rows)} games with weather ({domes} under a dome), {len(self.notes)} notes"


# ---------------------------------------------------------------- the math


def wind_out(speed_kmh: float | None, from_deg: float | None, cf_bearing_deg: float | None) -> float | None:
    """How much of the wind blows out toward center field, in km/h. Below 0 means blowing in.

    from_deg is where the wind comes from (0 = from the north). The wind blows toward
    from_deg + 180, so wind from behind home plate toward center field gives the full
    speed, and a crosswind gives about 0.
    """
    if speed_kmh is None or from_deg is None or cf_bearing_deg is None:
        return None
    blows_to = (from_deg + 180.0) % 360.0
    return round(speed_kmh * math.cos(math.radians(blows_to - cf_bearing_deg)), 2)


def forecast_hour(first_pitch_utc: datetime) -> datetime:
    """The hour whose forecast describes a game: first pitch rounded to the nearest hour, in UTC."""
    moment = first_pitch_utc.astimezone(UTC)
    hour = moment.replace(minute=0, second=0, microsecond=0)
    return hour + timedelta(hours=1) if moment - hour >= timedelta(minutes=30) else hour


def known_in_time(us_date: date, hour: datetime) -> bool:
    """True if a day-1 forecast for this hour was out by the prediction moment (07:00 UTC on us_date)."""
    return hour < datetime(us_date.year, us_date.month, us_date.day, tzinfo=UTC) + LATEST_KNOWN_HOUR


# ---------------------------------------------------------------- Open-Meteo's replies


def parse_hours(payload: Mapping[str, Any]) -> Hours:
    """Open-Meteo's hourly reply (times in GMT) as {hour in UTC: {our name: value}}."""
    if payload.get("error"):
        raise WeatherError(f"Open-Meteo refused the request: {payload.get('reason', 'no reason given')}")
    hourly = payload.get("hourly")
    if not isinstance(hourly, Mapping) or not isinstance(hourly.get("time"), list):
        raise WeatherError("Open-Meteo's reply has no hourly times.")
    if payload.get("utc_offset_seconds", 0) != 0:
        raise WeatherError("Open-Meteo's reply isn't in GMT; ask for timezone=GMT.")
    times = hourly["time"]
    columns = {}
    for name, ours in VARIABLES.items():
        values = hourly.get(name)
        if not isinstance(values, list) or len(values) != len(times):
            raise WeatherError(f"Open-Meteo's reply is missing {name}.")
        columns[ours] = values
    out: Hours = {}
    for n, text in enumerate(times):
        try:
            hour = datetime.fromisoformat(text).replace(tzinfo=UTC)
        except (TypeError, ValueError):
            raise WeatherError(f"Open-Meteo sent a time we can't read: {text!r}") from None
        out[hour] = {ours: _number(values[n]) for ours, values in columns.items()}
    return out


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


class OpenMeteo:
    """Open-Meteo's Previous Runs API, asked politely and cached in data/raw/open_meteo/."""

    def __init__(self, fetcher: Fetcher, url: str) -> None:
        self.fetcher = fetcher
        self.url = url

    def hours(self, season: int, venue_id: int, latitude: float, longitude: float, start: date, end: date) -> Hours:
        """Every hour from start to end (UTC dates) at one ballpark, from the day-1 forecasts."""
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
        name = f"open_meteo/{season}/venue_{venue_id}_{start:%Y%m%d}_{end:%Y%m%d}.json"
        return parse_hours(self.fetcher.get_json(self.url, name, params))


# ---------------------------------------------------------------- one season


@dataclass(frozen=True)
class GameAt:
    """What weather needs to know about one game."""

    game_id: str
    us_date: date
    venue_id: int | None
    first_pitch_utc: datetime | None


@dataclass(frozen=True)
class Park:
    """What weather needs to know about one ballpark."""

    venue_id: int
    name: str
    latitude: float | None
    longitude: float | None
    roof: str | None
    cf_bearing_deg: float | None


def season_games(session: Session, season: int) -> list[GameAt]:
    query = select(Game.game_id, Game.us_date, Game.venue_id, Game.first_pitch_utc).where(Game.season == season)
    return [GameAt(*row) for row in session.execute(query.order_by(Game.us_date, Game.game_id))]


def all_parks(session: Session) -> dict[int, Park]:
    query = select(Venue.venue_id, Venue.name, Venue.latitude, Venue.longitude, Venue.roof, Venue.cf_bearing_deg)
    return {row[0]: Park(*row) for row in session.execute(query)}


def roof_status(park: Park) -> str:
    """closed for a dome, unknown for a retractable roof, open otherwise."""
    if park.roof == "dome":
        return "closed"
    return "unknown" if park.roof == "retractable" else "open"


def build_season(
    season: int,
    games: Iterable[GameAt],
    parks: Mapping[int, Park],
    source: OpenMeteo,
    game_hours: int,
    dome_temperature_c: float,
    dome_humidity_pct: float,
) -> SeasonWeather:
    """Weather rows for one season's games: one download per outdoor park, none for domes."""
    result = SeasonWeather(season)
    by_park: dict[int, list[tuple[GameAt, datetime]]] = defaultdict(list)
    for game in games:
        if game.venue_id is None or game.venue_id not in parks:
            result.notes.append(f"{game.game_id}: no ballpark stored, so no weather")
            continue
        if game.first_pitch_utc is None:
            result.notes.append(f"{game.game_id}: no first-pitch time, so no weather")
            continue
        hour = forecast_hour(game.first_pitch_utc)
        if not known_in_time(game.us_date, hour):
            result.notes.append(f"{game.game_id}: first pitch too late for a forecast known at 07:00 UTC; no weather")
            continue
        park = parks[game.venue_id]
        if park.roof == "dome":
            result.rows.append({
                "game_id": game.game_id, "venue_id": park.venue_id, "roof": "closed", "forecast_for_utc": hour,
                "lead_hours": None, "temperature_c": dome_temperature_c, "humidity_pct": float(dome_humidity_pct),
                "wind_kmh": 0.0, "wind_from_deg": None, "wind_out_kmh": 0.0, "precip_mm": 0.0, "source": "dome",
            })
            continue
        if park.latitude is None or park.longitude is None:
            result.notes.append(f"{game.game_id}: {park.name} (venue {park.venue_id}) has no location, so no weather")
            continue
        by_park[park.venue_id].append((game, hour))

    for venue_id, items in sorted(by_park.items()):
        park = parks[venue_id]
        first = min(hour for _, hour in items)
        last = max(hour for _, hour in items) + timedelta(hours=game_hours)
        hours = source.hours(season, venue_id, park.latitude or 0.0, park.longitude or 0.0, first.date(), last.date())
        if park.cf_bearing_deg is None:
            result.notes.append(f"{park.name} (venue {venue_id}) has no center-field direction, so its "
                                f"{len(items)} games have no wind-out value")
        missing = 0
        for game, hour in items:
            values = hours.get(hour, {})
            rain = [hours.get(hour + timedelta(hours=n), {}).get("precip_mm") for n in range(1, game_hours + 1)]
            row = {
                "game_id": game.game_id, "venue_id": venue_id, "roof": roof_status(park), "forecast_for_utc": hour,
                "lead_hours": LEAD_HOURS, "temperature_c": values.get("temperature_c"),
                "humidity_pct": values.get("humidity_pct"), "wind_kmh": values.get("wind_kmh"),
                "wind_from_deg": values.get("wind_from_deg"),
                "wind_out_kmh": wind_out(values.get("wind_kmh"), values.get("wind_from_deg"), park.cf_bearing_deg),
                "precip_mm": round(sum(r for r in rain if r is not None), 2) if None not in rain else None,
                "source": "open-meteo",
            }
            if any(row[name] is None for name in ("temperature_c", "humidity_pct", "wind_kmh", "precip_mm")):
                missing += 1
            result.rows.append(row)
        if missing:
            result.notes.append(f"{park.name} (venue {venue_id}): {missing} games are missing some forecast values")
    return result


def save_season(session: Session, result: SeasonWeather) -> int:
    """Swap the season's stored weather for these rows. Run it inside one transaction."""
    session.execute(delete(Weather).where(Weather.game_id.in_(
        select(Game.game_id).where(Game.season == result.season))))
    if result.rows:
        session.execute(insert(Weather), result.rows)
    return len(result.rows)


def load_season(session: Session, fetcher: Fetcher, config: Config, season: int) -> SeasonWeather:
    """Download (or reuse) and build one season's weather. Saving is up to the caller."""
    settings = config.settings.weather
    if season < settings.first_season:
        raise WeatherError(f"Open-Meteo's archive of past forecasts starts in {settings.first_season}; "
                           f"{season} games get no weather values (the model treats them as missing).")
    source = OpenMeteo(fetcher, config.settings.sources.open_meteo_previous_runs_url)
    return build_season(season, season_games(session, season), all_parks(session), source,
                        settings.game_hours, settings.dome_temperature_c, settings.dome_humidity_pct)
