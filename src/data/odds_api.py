"""The Odds API: the free coverage check now, and the paid month's past odds later.

Reference odds come from The Odds API (the-odds-api.com), never from betting sites. Its
terms (updated Aug 31, 2026) allow storing its data for good and training models on it,
but not reselling it.

Every call costs credits, which its replies count in their headers:
- the list of sports: free, used here to read the credit counter;
- a past list of games (historical events): 1 credit, free if it finds none, used for
  the coverage check on a few dates before paying;
- a past snapshot of odds (historical odds, paid plans only): 10 credits per market per
  region, where up to 10 named bookmakers count as one region. One snapshot a day at
  07:00 UTC with moneyline and totals from 10 books costs 20 credits.

The past-odds download is resumable: each day's snapshot is kept in data/raw/odds_api/,
so a stopped download carries on without paying twice, and a credit counter stops it
before the plan's limit (settings odds_api.history_credit_limit). It runs only when asked
(python manage.py backfill-extra --paid-odds), after Myyo buys the paid month.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.config import Config
from src.data.errors import DataError
from src.data.fetch import Fetcher
from src.data.odds_history import API_SOURCE, OddsRows, price_ok
from src.data.tables import Game
from src.data.teams import TeamNames
from src.timeutil import US_EASTERN, prediction_moment

MARKETS = {"h2h": "moneyline", "totals": "total"}  # The Odds API's market names -> ours
BOOKS_PER_REGION = 10


class OddsApiError(DataError):
    """The Odds API refused, or sent something we can't use. The message says what to do."""


class CreditLimitError(OddsApiError):
    """The next call would go over the credit limit, so the download stopped before it."""


def call_cost(markets: int, bookmakers: int, historical: bool = True) -> int:
    """Credits for one odds call: markets x regions (10 books = 1 region), times 10 for a past snapshot."""
    regions = max(1, math.ceil(bookmakers / BOOKS_PER_REGION))
    return markets * regions * (10 if historical else 1)


@dataclass
class CreditCounter:
    """Keeps the month's credit count from The Odds API's replies, and stops before the limit."""

    limit: int
    used: int | None = None  # credits used this month, from the x-requests-used header
    remaining: int | None = None  # credits left this month, from x-requests-remaining
    spent: int = 0  # credits this run has spent, from x-requests-last

    def read(self, headers: Mapping[str, str]) -> None:
        """Update the count from a reply's headers (names in lower case)."""
        for name, attr in (("x-requests-used", "used"), ("x-requests-remaining", "remaining")):
            if headers.get(name) not in (None, ""):
                setattr(self, attr, int(float(headers[name])))
        if headers.get("x-requests-last") not in (None, ""):
            self.spent += int(float(headers["x-requests-last"]))

    def check(self, cost: int) -> None:
        """Raise CreditLimitError if a call costing this much would reach the limit or the plan's credits."""
        if self.used is None:
            raise OddsApiError("The credit count isn't known yet; ask for the free list of sports first.")
        if self.used + cost >= self.limit:
            raise CreditLimitError(
                f"Stopped before going over the credit limit: {self.used:,} of {self.limit:,} credits used this "
                f"month, and the next call costs {cost}. Run it again after the plan's credits reset, or raise "
                "odds_api.history_credit_limit if the plan allows more."
            )
        if self.remaining is not None and cost > self.remaining:
            raise CreditLimitError(f"Only {self.remaining:,} credits are left this month, and the next call costs "
                                   f"{cost}. The download stopped here; it carries on after the plan's reset.")

    def describe(self) -> str:
        used = f"{self.used:,}" if self.used is not None else "?"
        left = f", {self.remaining:,} left" if self.remaining is not None else ""
        return f"{used} credits used this month{left}; this run spent {self.spent:,}"


@dataclass(frozen=True)
class Snapshot:
    """One past moment from The Odds API: the time it really shows, and its games."""

    timestamp: datetime | None
    events: list[dict[str, Any]]


def _moment(text: Any) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _zulu(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class OddsApi:
    """A polite client for The Odds API. The key travels only in the request, never in a file name or log."""

    def __init__(self, fetcher: Fetcher, url: str, key: str, sport: str, counter: CreditCounter) -> None:
        self.fetcher = fetcher
        self.url = url.rstrip("/")
        self._key = key
        self.sport = sport
        self.counter = counter

    def __repr__(self) -> str:  # never shows the key
        return f"OddsApi({self.sport}, {self.counter.describe()})"

    @classmethod
    def from_config(cls, config: Config, fetcher: Fetcher) -> OddsApi:
        settings = config.settings.odds_api
        return cls(fetcher, config.settings.sources.odds_api_url, config.secrets.require("odds_api.key"),
                   settings.sport, CreditCounter(settings.history_credit_limit))

    def _get(self, path: str, params: Mapping[str, str], cache_name: str | None = None) -> Any:
        query = {"apiKey": self._key, **params}
        cached = cache_name is not None and self.fetcher.is_cached(cache_name)
        data = self.fetcher.get_json(f"{self.url}/{path}", cache_name, query)
        if not cached:
            self.counter.read(self.fetcher.last_headers)
        return data

    def sports(self) -> list[dict[str, Any]]:
        """The list of sports: free, and the way to read the month's credit count."""
        data = self._get("sports", {})
        if not isinstance(data, list):
            raise OddsApiError("The Odds API's list of sports isn't a list.")
        return data

    def historical_events(self, moment: datetime, cache_name: str | None = None) -> Snapshot:
        """The games The Odds API listed at a past moment, without odds: 1 credit (free if none)."""
        if cache_name is None or not self.fetcher.is_cached(cache_name):
            self.counter.check(1)
        data = self._get(f"historical/sports/{self.sport}/events", {"date": _zulu(moment), "dateFormat": "iso"},
                         cache_name)
        return _snapshot(data)

    def historical_odds(self, moment: datetime, bookmakers: Sequence[str], cache_name: str) -> Snapshot:
        """Moneyline and totals at a past moment from the named books (paid plans only)."""
        if not self.fetcher.is_cached(cache_name):
            self.counter.check(call_cost(len(MARKETS), len(bookmakers)))
        params = {"date": _zulu(moment), "markets": ",".join(MARKETS), "bookmakers": ",".join(bookmakers),
                  "oddsFormat": "decimal", "dateFormat": "iso"}
        return _snapshot(self._get(f"historical/sports/{self.sport}/odds", params, cache_name))


def _snapshot(data: Any) -> Snapshot:
    if not isinstance(data, Mapping) or not isinstance(data.get("data"), list):
        raise OddsApiError("The Odds API's reply has no list of games; its layout may have changed.")
    return Snapshot(_moment(data.get("timestamp")), [e for e in data["data"] if isinstance(e, Mapping)])


def eastern_date(moment: datetime) -> date:
    """The US Eastern date of a first pitch, the date odds sources file a game under."""
    return moment.astimezone(US_EASTERN).date()


# ---------------------------------------------------------------- reading a snapshot


def read_snapshot(snapshot: Snapshot, us_date: date, season: int, names: TeamNames) -> OddsRows:
    """One day's 07:00 UTC snapshot as odds rows (kind 3pm), one per book, market and side.

    Only games on that US date that hadn't started yet count; later days' games in the same
    snapshot come from their own day's snapshot.
    """
    out = OddsRows(API_SOURCE, season)
    for event in snapshot.events:
        start = _moment(event.get("commence_time"))
        if start is None or eastern_date(start) != us_date:
            continue
        if snapshot.timestamp is not None and start <= snapshot.timestamp:
            continue  # already under way: in-play prices aren't 3 PM prices
        home, away = str(event.get("home_team") or ""), str(event.get("away_team") or "")
        ids = {home: names.team_id(home), away: names.team_id(away)}
        if None in ids.values():
            out.notes.append(f"Odds API game {event.get('id')} ({away} at {home}) left out: unknown team name")
            continue
        base = {"source": API_SOURCE, "event_id": str(event.get("id"))[:40], "season": season, "us_date": us_date,
                "start_utc": start, "home_team": home[:40], "away_team": away[:40], "game_id": None, "fair": False,
                "kind": "3pm", "taken_at_utc": snapshot.timestamp, "books": None}
        for book in event.get("bookmakers") or []:
            for market in book.get("markets") or []:
                ours = MARKETS.get(market.get("key"))
                if ours is None:
                    continue
                rows = _market_rows(base, str(book.get("key"))[:30], ours, market.get("outcomes") or [], home, ids)
                if rows is None:
                    out.notes.append(f"Odds API game {base['event_id']}, {book.get('key')} {ours}: "
                                     "odd prices or sides left out")
                    continue
                out.rows.extend(rows)
    return out


def _market_rows(base: dict[str, Any], book: str, market: str, outcomes: Iterable[Mapping[str, Any]], home: str,
                 ids: Mapping[str, int | None]) -> list[dict[str, Any]] | None:
    rows = []
    for outcome in outcomes:
        price = outcome.get("price")
        price = float(price) if isinstance(price, (int, float)) else None
        name = str(outcome.get("name") or "")
        if not price_ok(price):
            return None
        if market == "moneyline":
            if name not in ids:
                return None
            rows.append({**base, "book": book, "market": market, "outcome": "home" if name == home else "away",
                         "team_id": ids[name], "line": None, "price": price})
        else:
            point = outcome.get("point")
            if name.lower() not in ("over", "under") or not isinstance(point, (int, float)):
                return None
            rows.append({**base, "book": book, "market": market, "outcome": name.lower(), "team_id": None,
                         "line": float(point), "price": price})
    if len(rows) != 2 or len({r["outcome"] for r in rows}) != 2:
        return None
    if market == "total" and rows[0]["line"] != rows[1]["line"]:
        return None
    return rows


# ---------------------------------------------------------------- which days


def regular_season_dates(session: Session, season: int) -> list[date]:
    """Every US date with a regular-season game in our games table, in order."""
    query = select(Game.us_date).where(Game.season == season, Game.game_type == "R").distinct()
    return sorted(session.scalars(query))


def check_dates(session: Session, seasons: Sequence[int], how_many: int) -> list[date]:
    """Dates for the free coverage check: in each season, the busiest day nearest July 1, up to how_many."""
    picked = []
    for season in seasons[:how_many]:
        counts = dict(session.execute(
            select(Game.us_date, func.count()).where(Game.season == season, Game.game_type == "R")
            .group_by(Game.us_date)).all())
        if not counts:
            continue
        most = max(counts.values())
        middle = date(season, 7, 1)
        picked.append(min((d for d, n in counts.items() if n == most), key=lambda d: (abs((d - middle).days), d)))
    return picked


# ---------------------------------------------------------------- the free coverage check


@dataclass(frozen=True)
class CheckLine:
    """What The Odds API listed at 07:00 UTC on one date, against our games that day."""

    us_date: date
    listed: int  # games on that US date in the snapshot
    ours: int  # our games that day
    matched: int  # of ours, how many the snapshot lists (by the two teams)
    snapshot: datetime | None


def coverage_check(api: OddsApi, session: Session, names: TeamNames, dates: Iterable[date]) -> list[CheckLine]:
    """The 1-credit discovery calls: does The Odds API list each date's games at 07:00 UTC?"""
    api.sports()  # free; reads the credit counter
    lines = []
    for day in dates:
        snapshot = api.historical_events(prediction_moment(day), f"odds_api/check/{day:%Y-%m-%d}_events.json")
        on_day = [e for e in snapshot.events
                  if (start := _moment(e.get("commence_time"))) is not None and eastern_date(start) == day]
        listed = {frozenset(names.team_id(str(e.get(side) or "")) for side in ("home_team", "away_team"))
                  for e in on_day}
        ours = [frozenset((a, h)) for a, h in session.execute(
            select(Game.away_team_id, Game.home_team_id).where(Game.us_date == day, Game.game_type == "R"))]
        lines.append(CheckLine(day, len(on_day), len(ours), sum(1 for pair in ours if pair in listed),
                               snapshot.timestamp))
    return lines


def render_check(lines: Sequence[CheckLine], credits: str) -> str:
    out = ["# The Odds API coverage check", "",
           "Each line asks The Odds API which games it listed at 07:00 UTC (3 PM Manila) on one date, "
           "with the 1-credit discovery call, and compares them with our games that day.", "",
           "| Date | Games listed | Our games | Ours it lists | Snapshot time (UTC) |", "|---|---|---|---|---|"]
    for line in lines:
        when = f"{line.snapshot:%Y-%m-%d %H:%M}" if line.snapshot else "?"
        out.append(f"| {line.us_date} | {line.listed} | {line.ours} | {line.matched} | {when} |")
    total, matched = sum(x.ours for x in lines), sum(x.matched for x in lines)
    out += ["", f"It lists {matched} of our {total} games on these dates. Credits: {credits}.",
            "If nearly every game is listed, the paid month's 07:00 UTC snapshots should cover the seasons well."]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- the paid download


@dataclass
class DownloadResult:
    """What one season's past-odds download did."""

    season: int
    days: int = 0
    downloaded: int = 0  # days fetched this run (the rest came from data/raw/)
    rows: OddsRows | None = None
    notes: list[str] = field(default_factory=list)


def download_season(
    api: OddsApi,
    session: Session,
    names: TeamNames,
    season: int,
    bookmakers: Sequence[str],
    progress: Callable[[str], None] | None = None,
) -> DownloadResult:
    """Every regular-season day's 07:00 UTC snapshot for a season, kept in data/raw/odds_api/.

    Stops with CreditLimitError before the credit limit; run it again to carry on.
    """
    days = regular_season_dates(session, season)
    result = DownloadResult(season, len(days))
    cost = call_cost(len(MARKETS), len(bookmakers))
    names_for = {day: f"odds_api/history/{season}/{day:%Y-%m-%d}.json" for day in days}
    to_fetch = [day for day in days if not api.fetcher.is_cached(names_for[day])]
    if to_fetch:
        api.sports()  # free; reads the credit counter before spending anything
        needed = cost * len(to_fetch)
        if api.counter.remaining is not None and api.counter.remaining < needed:
            api.counter.check(needed)  # explains how many credits are left
    by_day: dict[date, OddsRows] = {}
    for n, day in enumerate(days, start=1):
        fresh = day in to_fetch
        snapshot = api.historical_odds(prediction_moment(day), bookmakers, names_for[day])
        result.downloaded += fresh
        by_day[day] = read_snapshot(snapshot, day, season, names)
        if progress and fresh and (result.downloaded % 20 == 0 or n == len(days)):
            progress(f"{season}: {n} of {len(days)} days ({api.counter.describe()})")
    rows = OddsRows(API_SOURCE, season)
    seen: dict[tuple[str, str, str, str], int] = defaultdict(int)
    for day in days:
        for row in by_day[day].rows:
            key = (row["event_id"], row["market"], row["outcome"], row["book"])
            seen[key] += 1
            if seen[key] == 1:  # a game listed in two days' snapshots keeps its own day's price
                rows.rows.append(row)
        rows.notes.extend(by_day[day].notes)
    result.rows = rows
    return result
