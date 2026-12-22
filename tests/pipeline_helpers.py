"""Made-up MLB, Odds API and Open-Meteo replies for the Phase 6 tests, in the real services' layouts.

Teams use MLB's real team numbers (147 is the Yankees, 111 the Red Sox), so the real
data/static/teams.csv turns them into game IDs like NYA202606150. Players are made up.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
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
             resumed_from: str | None = None, rescheduled_to: str | None = None) -> dict[str, Any]:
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
    if rescheduled_to:  # a postponed game with its make-up day set: MLB moves its official date there too
        game["rescheduleGameDate"] = game["officialDate"] = rescheduled_to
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


# ---------------------------------------------------------------- a saved model and a past day to replay

VERSION = "ml-20261221-1"
REPLAY_DAY = "2026-06-15"


def write_constant_model(root: Path, settings: Any, home_chance: float = 0.65, status: str = "live",
                         version: str = VERSION, exam_done: bool = True, elo_weight: float = 0.0) -> None:
    """A saved model that gives every home team the same chance, with today's feature version.

    elo_weight above 0 lets Elo move the chance a little, so the model has reasons to give.
    """
    import math

    from src.features.build import feature_version
    from src.model.registry import Entry, Registry

    entry = Entry(version=version, market="moneyline", learner="logistic", status=status,
                  created_utc="2026-12-21T10:00:00+00:00", feature_version=feature_version(settings),
                  inputs=["elo"], trained_seasons=[2016, 2025], trained_through="2025-11-01", tuned_on=2025,
                  calibrated_on=2025, setting={"penalty": 0.0}, calibration="none", walk_forward={},
                  final_exam={"model": {"games": 2469}} if exam_done else None)
    registry = Registry.load(root)
    registry.entries = [e for e in registry.entries if e.version != version] + [entry]
    registry.save()
    folder = root / entry.folder
    folder.mkdir(parents=True, exist_ok=True)
    model = {"kind": "logistic", "inputs": ["elo"], "penalty": 0.0, "standardize": False, "means": [0.0],
             "scales": [1.0], "coef": [elo_weight], "intercept": math.log(home_chance / (1 - home_chance))}
    (folder / "model.json").write_text(json.dumps(model), encoding="utf-8")
    (folder / "calibration.json").write_text(json.dumps(
        {"method": "none", "a": 1.0, "b": 0.0, "xs": [], "ys": [], "games": 0}), encoding="utf-8")
    (folder / "baselines.json").write_text("{}", encoding="utf-8")


# The made-up 2026-06-15 slate: (game_pk, away, home, first pitch UTC, venue, away starter, home starter,
# score, final state, market home chance at 3 PM, at the close)
REPLAY_GAMES = [
    (9001, 111, 147, "2026-06-15T23:05", 3313, (501, "Al Away"), (502, "Hal Home"), (3, 5), "Final", 0.50, 0.53),
    (9002, 121, 144, "2026-06-15T23:20", 4705, (601, "Ann Arbor"), (602, "Bea Bright"), (4, 2), "Final", 0.45, 0.47),
    (9003, 137, 119, "2026-06-16T02:10", 22, (701, "Cy Young"), (702, "Di Dodger"), (1, 6), "Final", 0.62, 0.60),
    (9004, 138, 112, "2026-06-15T18:20", 17, (801, "Ed Early"), None, (2, 2), "Final", 0.55, 0.55),
    (9005, 140, 117, "2026-06-16T00:10", 2392, (901, "Fay Far"), (902, "Gus Gone"), None, "Postponed", 0.50, None),
]
REPLAY_CODES = {111: "BOS", 147: "NYA", 121: "NYN", 144: "ATL", 137: "SFN", 119: "LAN", 138: "SLN", 112: "CHN",
                140: "TEX", 117: "HOU"}


def replay_schedule() -> dict[str, Any]:
    games = []
    for pk, away, home, when, venue, away_sp, home_sp, score, state, _, _ in REPLAY_GAMES:
        games.append(mlb_game(pk, away, home, when, state, away_sp=away_sp, home_sp=home_sp, venue=venue,
                              scores=score, official_date=REPLAY_DAY,
                              # as MLB lists a rainout: the make-up day becomes its official date
                              rescheduled_to="2026-06-17" if state == "Postponed" else None))
    return schedule_reply(REPLAY_DAY, games)


def with_static(root: Path) -> Path:
    """Copy the repo's data/static files (team codes, parks) into a test project, once."""
    import shutil

    from tests.helpers import REPO

    if not (root / "data" / "static").exists():
        shutil.copytree(REPO / "data" / "static", root / "data" / "static")
    return root


def replay_world(root: Path, config: Any) -> None:
    """data/mlb.db with the day's games, teams and stored odds; MLB's saved schedule; a constant model."""
    from sqlalchemy.orm import Session

    from src.data.tables import OddsLine, Team
    from src.db import open_databases
    from tests.helpers import game_row, save_games

    with_static(root)
    day = us_day(REPLAY_DAY)
    dbs = open_databases(config)
    try:
        with Session(dbs.history) as session, session.begin():
            session.add_all([Team(season=2026, team_id=t, retro_code=c, name=TEAM_NAMES[t],
                                  league="AL" if c in ("BOS", "NYA", "TEX", "HOU") else "NL")
                             for t, c in REPLAY_CODES.items()])
        rows, odds = [], []
        for pk, away, home, when, venue, away_sp, home_sp, score, state, market, close in REPLAY_GAMES:
            game_id = f"{REPLAY_CODES[home]}{day:%Y%m%d}0"
            if state == "Final":
                rows.append(game_row(game_id, day, game_pk=pk, away_team_id=away, home_team_id=home, venue_id=venue,
                                     first_pitch_utc=utc(when), away_runs=score[0], home_runs=score[1],
                                     away_starter_id=away_sp[0], home_starter_id=(home_sp or (803, ""))[0]))
            for kind, chance in (("opening", market), ("closing", close)):
                if chance is None or state != "Final":
                    continue
                for outcome, team, p in (("home", home, chance), ("away", away, 1 - chance)):
                    odds.append(OddsLine(source="free_2025", event_id=f"e{pk}", season=2026, us_date=day,
                                         home_team=TEAM_NAMES[home], away_team=TEAM_NAMES[away], game_id=game_id,
                                         market="moneyline", outcome=outcome, team_id=team, book="consensus",
                                         price=round(1 / p, 4), fair=True, kind=kind))
        save_games(dbs.history, 2026, rows)
        with Session(dbs.history) as session, session.begin():
            session.add_all(odds)
    finally:
        dbs.dispose()
    save_reply(root, f"mlb/schedule/day/{REPLAY_DAY}.json", replay_schedule())
    save_reply(root, "mlb/schedule/2026.json", replay_schedule())
    write_constant_model(root, config.settings)


# ---------------------------------------------------------------- fakes for the jobs


def slate_game(game_id: str, when: str, state: str = "scheduled", away_sp: int | None = 501,
               home_sp: int | None = 502, away: int = 111, home: int = 147, day: str = REPLAY_DAY,
               game_number: int = 0, time_tbd: bool = False) -> Any:
    """One of today's games as the jobs see it (first pitch in UTC)."""
    from src.data.starters_live import SlateGame

    return SlateGame(game_id, 1, int(day[:4]), us_day(day), game_number, "R", away, home, 1, False, utc(when),
                     time_tbd, "night", 9, state, state.title(), away_sp, home_sp)


@dataclass
class FakeSources:
    """Live-mode sources that answer from memory: no web, no budget."""

    games: list[Any]
    market: dict[str, float]  # game ID -> the market's home chance at 3 PM
    close: dict[str, float] | None = None  # game ID -> the closing home chance (default: the 3 PM one)
    fail: str | None = None  # a source the health check finds broken
    refuse: str | None = None  # the odds budget's reason to refuse a call
    replay: bool = False
    odds_calls: list[str] = field(default_factory=list)  # the kind of each odds call
    odds_args: list[dict[str, Any]] = field(default_factory=list)  # everything each call was given

    def slate(self, day, now):
        return list(self.games), []

    def weather(self, live, day, games, now):
        return {}, []

    def health(self, live_engine, live_path, day):
        from sqlalchemy.orm import Session

        from src.data.health import FAIL
        from src.db import Incident

        if self.fail:
            with Session(live_engine) as session, session.begin():
                session.add(Incident(source=self.fail, severity=FAIL, blocks="moneyline,total",
                                     opened_at=utc("2026-06-15T07:00"), detail="it didn't answer"))

    def odds(self, session, *, kind, day, now, games, **rest):
        from src.data.odds_live import Quote, Reading, Taken, record_call

        self.odds_calls.append(kind)
        self.odds_args.append({"kind": kind, "now": now, "games": [g.game_id for g in games], **rest})
        if self.refuse:
            return Taken(refused=self.refuse)
        chances = self.close if (kind == "closing" and self.close is not None) else self.market
        quotes = [Quote(g.game_id, "moneyline", None, round(1 / chances[g.game_id], 4),
                        round(1 / (1 - chances[g.game_id]), 4), chances[g.game_id], 3)
                  for g in games if g.game_id in chances]
        call = record_call(session, us_date=day, kind=kind, taken_at=now, source="odds_api", quotes=quotes,
                           wave=rest.get("wave"))
        return Taken(call, Reading(quotes=quotes))


def constant(home: float):
    """A predictor for the daily job that gives every home team the same chance, with one reason a side."""
    from src.model.explain import GameNames
    from src.model.predict import GamePrediction, LivePredictions

    def predict(job, entry, games, weather):
        found = {g.game_id: GamePrediction(g.game_id, g.us_date, g.away_team_id, g.home_team_id, home, entry.version,
                                           GameNames({"away": "Away team", "home": "Home team"},
                                                     {"away": "A", "home": "B"}),
                                           {"home": ["Home reason."], "away": ["Away reason."]}) for g in games}
        return LivePredictions(entry, "fv", found, {g.game_id: {"elo_home_win_prob": 0.5} for g in games})
    return predict
