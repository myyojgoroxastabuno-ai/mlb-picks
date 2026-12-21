"""Ballparks and weather: how many runs a park gives, its roof and height, and the day-ahead forecast.

Park factor: runs per game (both teams) in the home team's games at this park, divided by
runs per game in its road games, over this season so far and the 2 before (setting
features.park_seasons). Comparing a team with itself cancels out how good its hitters and
pitchers are. It's shrunk toward neutral (1.00) by the games behind it (setting
features.shrink.park_games), so a new park or a one-off site starts at 1.00. A game away
from the home team's usual parks compares the park's runs per game with the league's.

Weather, for totals only: the day-ahead forecast for first pitch (Phase 2's weather
table): temperature, wind blowing out (or in, below 0) and rain, capped at 10 mm. Games
before 2024 have none; the model treats that as missing, never as zeros.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from src.features.shrink import Counts, League, blend
from src.features.spec import TOTALS_ONLY, Feature
from src.features.timeline import GameInfo, GameResult, Lookups, Values

KNOWN_PARK = "It only uses games finished on earlier US dates; where a game is played is known in advance."
KNOWN_FORECAST = "It's Open-Meteo's forecast made 24 hours before first pitch, out before 07:00 UTC."

FEATURES = [
    Feature("park_factor", "How many runs this park gives compared with an average one (1.10 = 10% more), from the "
            "home team's games here against its road games over 3 seasons, shrunk toward 1.00 by games played.",
            KNOWN_PARK, "The park adds {value} times the usual runs", "factor"),
    Feature("park_elevation_ft", "The park's height above sea level, in feet: thin air carries the ball.",
            "Ballparks are known in advance.", "The park is {value} feet above sea level", "feet"),
    Feature("park_dome", "1 if the park is a fixed dome.", "Ballparks are known in advance.",
            "The game is under a dome", "flag"),
    Feature("park_retractable", "1 if the park has a retractable roof (open or closed is decided on the day).",
            "Ballparks are known in advance.", "The park has a retractable roof", "flag"),
    Feature("neutral_site", "1 if the game is away from the home team's usual parks that season, like London or "
            "Tokyo.", "The schedule is known in advance.", "The game is at a neutral site", "flag"),
    Feature("temperature_c", "The forecast temperature at first pitch, in °C (empty before 2024).", KNOWN_FORECAST,
            "The forecast is {value} at first pitch", "temperature", TOTALS_ONLY),
    Feature("wind_out_kmh", "The forecast wind blowing from home plate toward center field, in km/h; below 0 it blows "
            "in (empty before 2024).", KNOWN_FORECAST, "The wind is forecast at {value}", "speed", TOTALS_ONLY),
    Feature("rain_mm", "The forecast rain over the game's first 3 hours, in mm, capped at 10 (empty before 2024).",
            KNOWN_FORECAST, "{value} of rain is forecast", "rain", TOTALS_ONLY),
]


class ParksAndWeather:
    """The park and weather feature group."""

    def __init__(self, settings: Any, lookups: Lookups, league: League) -> None:
        f = settings.features
        self.lookups, self.league = lookups, league
        self.seasons = f.park_seasons
        self.k = f.shrink.park_games
        self.rain_cap = f.rain_cap_mm
        self.home_games: dict[tuple[int, int, int], Counts] = defaultdict(Counts)  # (park, home team, season)
        self.park_games: dict[tuple[int, int], Counts] = defaultdict(Counts)  # (park, season), every game there
        self.road_games: dict[tuple[int, int], Counts] = defaultdict(Counts)  # (team, season), its road games

    def values(self, game: GameInfo) -> Values:
        venue = self.lookups.venues.get(game.venue_id) if game.venue_id is not None else None
        weather = self.lookups.weather.get(game.game_id)
        rain = weather.precip_mm if weather else None
        return {
            "park_factor": self.park_factor(game),
            "park_elevation_ft": float(venue.elevation_ft) if venue and venue.elevation_ft is not None else None,
            "park_dome": float(venue.roof == "dome") if venue and venue.roof else None,
            "park_retractable": float(venue.roof == "retractable") if venue and venue.roof else None,
            "neutral_site": float(game.neutral_site),
            "temperature_c": weather.temperature_c if weather else None,
            "wind_out_kmh": weather.wind_out_kmh if weather else None,
            "rain_mm": None if rain is None else min(rain, self.rain_cap),
        }

    def park_factor(self, game: GameInfo) -> float:
        if game.venue_id is None:
            return 1.0
        seasons = range(game.season - self.seasons + 1, game.season + 1)
        if not game.neutral_site:
            here, road = Counts(), Counts()
            for season in seasons:
                here.merge(self.home_games.get((game.venue_id, game.home_team_id, season), Counts()))
                road.merge(self.road_games.get((game.home_team_id, season), Counts()))
            if here["games"] and road["games"] and road["runs"]:
                raw = (here["runs"] / here["games"]) / (road["runs"] / road["games"])
                return blend(raw, here["games"], 1.0, self.k)
            return 1.0
        here = Counts()
        for season in seasons:
            here.merge(self.park_games.get((game.venue_id, season), Counts()))
        if not here["games"]:
            return 1.0
        raw = (here["runs"] / here["games"]) / (2 * self.league.runs_per_game(game.season))
        return blend(raw, here["games"], 1.0, self.k)

    def add(self, result: GameResult) -> None:
        info = result.info
        runs = result.away.runs + result.home.runs
        if info.venue_id is not None:
            self.park_games[(info.venue_id, info.season)].add(games=1, runs=runs)
            if not info.neutral_site:
                self.home_games[(info.venue_id, info.home_team_id, info.season)].add(games=1, runs=runs)
        self.road_games[(info.away_team_id, info.season)].add(games=1, runs=runs)
