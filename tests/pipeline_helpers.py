"""Made-up MLB, Odds API and Open-Meteo replies for the Phase 6 tests, in the real services' layouts.

Teams use MLB's real team numbers (147 is the Yankees, 111 the Red Sox), so the real
data/static/teams.csv turns them into game IDs like NYA202606150. Players are made up.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from src.data.fetch import Reply

STATES = {
    "Scheduled": {"abstractGameState": "Preview", "codedGameState": "S", "detailedState": "Scheduled"},
    "Pre-Game": {"abstractGameState": "Preview", "codedGameState": "P", "detailedState": "Pre-Game"},
    "In Progress": {"abstractGameState": "Live", "codedGameState": "I", "detailedState": "In Progress"},
    "Final": {"abstractGameState": "Final", "codedGameState": "F", "detailedState": "Final"},
    "Postponed": {"abstractGameState": "Final", "codedGameState": "D", "detailedState": "Postponed"},
    "Cancelled": {"abstractGameState": "Final", "codedGameState": "C", "detailedState": "Cancelled"},
    "Suspended": {"abstractGameState": "Live", "codedGameState": "U", "detailedState": "Suspended: Rain"},
}
TEAM_NAMES = {147: "New York Yankees", 111: "Boston Red Sox", 121: "New York Mets", 144: "Atlanta Braves",
              119: "Los Angeles Dodgers", 137: "San Francisco Giants", 112: "Chicago Cubs", 138: "St. Louis Cardinals",
              117: "Houston Astros", 140: "Texas Rangers"}


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def mlb_game(game_pk: int, away: int, home: int, when: str, state: str = "Scheduled",
             away_sp: tuple[int, str] | None = None, home_sp: tuple[int, str] | None = None, venue: int = 1,
             game_number: int = 1, double_header: str = "N", reverse: bool = False, tbd: bool = False,
             scores: tuple[int, int] | None = None, official_date: str | None = None, game_type: str = "R",
             resumed_from: str | None = None) -> dict[str, Any]:
    """One game as MLB's schedule lists it (with hydrate=probablePitcher). when is first pitch in UTC."""
    def team(team_id: int, pitcher: tuple[int, str] | None, score: int | None) -> dict[str, Any]:
        out: dict[str, Any] = {"team": {"id": team_id, "name": TEAM_NAMES.get(team_id, f"Team {team_id}")}}
        if pitcher is not None:
            out["probablePitcher"] = {"id": pitcher[0], "fullName": pitcher[1], "link": f"/api/v1/people/{pitcher[0]}"}
        if score is not None:
            out["score"] = score
        return out

    first = utc(when)
    game: dict[str, Any] = {
        "gamePk": game_pk, "gameType": game_type, "season": str(first.year),
        "gameDate": first.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "officialDate": official_date or (first - timedelta(hours=7)).date().isoformat(),
        "status": {**STATES[state], "startTimeTBD": tbd},
        "teams": {"away": team(away, away_sp, scores[0] if scores else None),
                  "home": team(home, home_sp, scores[1] if scores else None)},
        "venue": {"id": venue, "name": f"Park {venue}"},
        "doubleHeader": double_header, "gameNumber": game_number, "dayNight": "night", "scheduledInnings": 9,
    }
    if reverse:
        game["reverseHomeAwayStatus"] = True
    if resumed_from:
        game["resumedFromDate"] = resumed_from
    return game


def schedule_reply(day: str, games: Sequence[dict[str, Any]]) -> dict[str, Any]:
    return {"dates": [{"date": day, "games": list(games)}]}


def odds_event(event_id: str, away: str, home: str, when: str, books: Mapping[str, Mapping[str, Any]]) -> dict:
    """One game as The Odds API's /odds reply lists it. books: {book: {"h2h": (away, home), "totals": (line, o, u)}}."""
    bookmakers = []
    for key, markets in books.items():
        out = []
        if "h2h" in markets:
            away_price, home_price = markets["h2h"]
            out.append({"key": "h2h", "outcomes": [{"name": away, "price": away_price},
                                                   {"name": home, "price": home_price}]})
        if "totals" in markets:
            line, over, under = markets["totals"]
            out.append({"key": "totals", "outcomes": [{"name": "Over", "price": over, "point": line},
                                                      {"name": "Under", "price": under, "point": line}]})
        bookmakers.append({"key": key, "title": key.title(), "last_update": when, "markets": out})
    return {"id": event_id, "sport_key": "baseball_mlb", "commence_time": when, "home_team": home,
            "away_team": away, "bookmakers": bookmakers}


class FakeWeb:
    """Answers requests from a table of (address part -> reply), and remembers every call.

    A reply is a JSON-ready object, or a callable taking the request's params. Headers can be
    given per address part, like The Odds API's credit counters.
    """

    def __init__(self, routes: Mapping[str, Any], headers: Mapping[str, Mapping[str, str]] | None = None) -> None:
        self.routes = dict(routes)
        self.headers = dict(headers or {})
        self.calls: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, params: Mapping[str, str] | None, timeout: float) -> Reply:
        self.calls.append((url, dict(params or {})))
        for part, reply in self.routes.items():
            if part in url:
                body = reply(dict(params or {})) if callable(reply) else reply
                head = self.headers.get(part, {})
                head = head(dict(params or {})) if callable(head) else head
                return Reply(200, json.dumps(body).encode(), dict(head))
        return Reply(404, b"not found")

    def asked(self, part: str) -> list[dict[str, str]]:
        return [params for url, params in self.calls if part in url]


def save_reply(root: Path, cache_name: str, body: Any) -> Path:
    """Put a saved reply where the fetcher's cache looks first, as if it had been downloaded before."""
    path = root / "data" / "raw" / cache_name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def us_day(text: str) -> date:
    return date.fromisoformat(text)
