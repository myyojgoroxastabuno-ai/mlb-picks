"""Live odds from The Odds API's free plan, inside a monthly credit budget.

Reference odds come from The Odds API, never from betting sites. The calls Phase 6 makes:

- 3 PM: one call for the whole slate, moneyline and totals, naming Pinnacle plus up to 9
  other books (10 named books count as one region): 2 credits;
- closing: one call per wave of games, filtered by start time, at most 4 a day: 2 credits each;
- a re-check: one game again, only for a pick whose starting pitcher changed: 2 credits;
- the list of sports: free; it reads the plan's counters before a job spends anything.

A call that finds no games costs nothing. Every reply says what it really cost
(x-requests-last) and what's left this month (x-requests-remaining); both are stored with
the snapshot in live.db, and the full reply is kept in data/raw/odds_api/live/<date>/.

The budget (setting odds_api.monthly_credit_budget, 400 of the plan's 500 a month):

- our own count is what our calls cost this calendar month (UTC), added up from live.db;
- a call goes only if it keeps our count within the budget and fits what the plan has left;
- a call that isn't essential must also leave enough for the rest of the month's essential
  calls (each day's 3 PM call and its closing waves). Closing waves with picks or leans
  are essential; a wave without them, and a re-check, are not. So if credits run short,
  closing prices for picks and leans come first.

The counter stops a call before it's sent, never after.
"""

from __future__ import annotations

import calendar
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.config import Config
from src.data.errors import DataError
from src.data.fetch import Fetcher
from src.data.odds_history import no_vig_chances, price_ok
from src.data.starters_live import LATEST, SlateGame
from src.data.teams import TeamNames
from src.pipeline.tables import OddsCall, OddsQuote

BOOKS_PER_REGION = 10
MARKETS = {"h2h": "moneyline", "totals": "total"}  # The Odds API's market names -> ours
MATCH_HOURS = 6.0  # an Odds API game and one of ours with the same teams must start within 6 hours of each other
SOURCE = "odds_api"
STORED = "stored"  # a replay's odds, read from data/mlb.db


class LiveOddsError(DataError):
    """The Odds API refused, or sent something we can't use. The message says what to do."""


def call_cost(markets: int, bookmakers: int) -> int:
    """Credits for one live odds call: markets x regions, where up to 10 named books are one region."""
    return markets * max(1, math.ceil(bookmakers / BOOKS_PER_REGION))


# ---------------------------------------------------------------- reading a reply


@dataclass(frozen=True)
class Quote:
    """One game and market in one snapshot: the middle bookmaker's prices and no-vig chance."""

    game_id: str
    market: str  # moneyline or total
    line: float | None  # a total's runs line
    home_price: float | None  # home (over for a total)
    away_price: float | None  # away (under)
    home_chance: float | None  # the median book's no-vig chance for home (over)
    books: int
    pinnacle_home: float | None = None
    pinnacle_away: float | None = None

    def chance(self, side: str) -> float | None:
        if self.home_chance is None:
            return None
        return self.home_chance if side in ("home", "over") else 1 - self.home_chance

    def price(self, side: str) -> float | None:
        return self.home_price if side in ("home", "over") else self.away_price

    def as_dict(self) -> dict[str, Any]:
        return {"market": self.market, "line": self.line, "home_price": self.home_price,
                "away_price": self.away_price, "home_chance": self.home_chance, "books": self.books,
                "pinnacle_home": self.pinnacle_home, "pinnacle_away": self.pinnacle_away}


@dataclass
class Reading:
    """What one reply holds for our games."""

    quotes: list[Quote] = field(default_factory=list)
    events: dict[str, str] = field(default_factory=dict)  # our game ID -> The Odds API's event ID
    notes: list[str] = field(default_factory=list)

    @property
    def games(self) -> int:
        return len({q.game_id for q in self.quotes})


def _moment(text: Any) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    return float(ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2)


def match_events(events: Iterable[Mapping[str, Any]], games: Sequence[SlateGame],
                 names: TeamNames) -> tuple[list[tuple[Mapping[str, Any], SlateGame]], list[str]]:
    """Pair The Odds API's games with ours: the same two teams (either one may be called home), starting
    within 6 hours. A doubleheader's two games pair up in start-time order."""
    notes: list[str] = []
    by_pair: dict[frozenset[int], list[Mapping[str, Any]]] = defaultdict(list)
    for event in events:
        home, away = names.team_id(str(event.get("home_team") or "")), names.team_id(str(event.get("away_team") or ""))
        start = _moment(event.get("commence_time"))
        if home is None or away is None or start is None:
            notes.append(f"Odds API game {event.get('id')} ({event.get('away_team')} at {event.get('home_team')}) "
                         "left out: unknown team name or start time")
            continue
        by_pair[frozenset((home, away))].append(event)
    ours: dict[frozenset[int], list[SlateGame]] = defaultdict(list)
    for game in games:
        ours[frozenset((game.away_team_id, game.home_team_id))].append(game)
    pairs = []
    for key, found in by_pair.items():
        mine = sorted(ours.get(key, []), key=lambda g: (g.game_number, g.first_pitch_utc or LATEST))
        found = sorted(found, key=lambda e: e["commence_time"])
        if len(found) == len(mine):
            candidates = list(zip(found, mine, strict=True))
        else:  # unequal counts: each Odds API game takes the nearest of ours
            candidates = []
            left = list(mine)
            for event in found:
                start = _moment(event["commence_time"])
                timed = [g for g in left if g.first_pitch_utc is not None]
                if not timed or start is None:
                    break
                best = min(timed, key=lambda g: (abs((g.first_pitch_utc - start).total_seconds()), g.game_number))
                candidates.append((event, best))
                left.remove(best)
        for event, game in candidates:
            start = _moment(event["commence_time"])
            if game.first_pitch_utc is None or start is None or abs(
                    (game.first_pitch_utc - start).total_seconds()) > MATCH_HOURS * 3600:
                notes.append(f"Odds API game {event.get('id')} matches no game of ours at a similar time")
                continue
            pairs.append((event, game))
    return pairs, notes


def _book_markets(event: Mapping[str, Any], key: str) -> Iterable[tuple[str, list[Mapping[str, Any]]]]:
    for book in event.get("bookmakers") or []:
        for market in book.get("markets") or []:
            if market.get("key") == key:
                yield str(book.get("key") or ""), list(market.get("outcomes") or [])


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def moneyline_quote(event: Mapping[str, Any], game: SlateGame, names: TeamNames) -> Quote | None:
    """The moneyline in our home and away terms, whichever team The Odds API calls home."""
    books: list[tuple[str, float, float]] = []
    for book, outcomes in _book_markets(event, "h2h"):
        prices: dict[str, float] = {}
        for outcome in outcomes:
            team, price = names.team_id(str(outcome.get("name") or "")), _number(outcome.get("price"))
            if not price_ok(price):
                continue
            if team == game.home_team_id:
                prices["home"] = price  # type: ignore[assignment]
            elif team == game.away_team_id:
                prices["away"] = price  # type: ignore[assignment]
        if set(prices) == {"home", "away"}:
            books.append((book, prices["home"], prices["away"]))
    if not books:
        return None
    pinnacle = next(((h, a) for b, h, a in books if b == "pinnacle"), (None, None))
    return Quote(game.game_id, "moneyline", None, _median([h for _, h, _ in books]), _median([a for _, _, a in books]),
                 _median([no_vig_chances([h, a])[0] for _, h, a in books]), len(books), *pinnacle)


def total_quote(event: Mapping[str, Any], game: SlateGame) -> Quote | None:
    """The total at the line most books offer, with its over and under prices."""
    books: list[tuple[str, float, float, float]] = []
    for book, outcomes in _book_markets(event, "totals"):
        sides: dict[str, tuple[float, float]] = {}
        for outcome in outcomes:
            name, price, point = str(outcome.get("name") or "").lower(), _number(outcome.get("price")), \
                _number(outcome.get("point"))
            if name in ("over", "under") and price_ok(price) and point is not None:
                sides[name] = (point, price)  # type: ignore[assignment]
        if set(sides) == {"over", "under"} and sides["over"][0] == sides["under"][0]:
            books.append((book, sides["over"][0], sides["over"][1], sides["under"][1]))
    if not books:
        return None
    counts = Counter(line for _, line, _, _ in books)
    middle = _median([line for _, line, _, _ in books])
    line = min(counts, key=lambda x: (-counts[x], abs(x - middle), x))
    at_line = [b for b in books if b[1] == line]
    pinnacle = next(((o, u) for b, x, o, u in at_line if b == "pinnacle"), (None, None))
    return Quote(game.game_id, "total", line, _median([o for _, _, o, _ in at_line]),
                 _median([u for _, _, _, u in at_line]), _median([no_vig_chances([o, u])[0] for _, _, o, u in at_line]),
                 len(at_line), *pinnacle)


def read_events(events: Iterable[Mapping[str, Any]], games: Sequence[SlateGame], names: TeamNames,
                not_started_by: datetime | None = None) -> Reading:
    """Our games' quotes from a reply. A game already under way at not_started_by is left out (in-play prices)."""
    reading = Reading()
    pairs, reading.notes = match_events(events, games, names)
    for event, game in pairs:
        start = _moment(event.get("commence_time"))
        if not_started_by is not None and start is not None and start <= not_started_by:
            reading.notes.append(f"{game.game_id}: already under way, so its prices aren't used")
            continue
        reading.events[game.game_id] = str(event.get("id"))[:40]
        for quote in (moneyline_quote(event, game, names), total_quote(event, game)):
            if quote is not None:
                reading.quotes.append(quote)
    return reading


# ---------------------------------------------------------------- the budget


def month_spent(session: Session, today: date) -> int:
    """Credits our live calls cost in today's calendar month (UTC dates), from live.db."""
    first = today.replace(day=1)
    last = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    total = session.scalar(select(func.coalesce(func.sum(OddsCall.cost), 0)).where(
        OddsCall.source == SOURCE, func.date(OddsCall.taken_at) >= first.isoformat(),
        func.date(OddsCall.taken_at) <= last.isoformat()))
    return int(total or 0)


def latest_remaining(session: Session) -> int | None:
    """What the plan had left after our latest call, from its reply's headers."""
    return session.scalar(select(OddsCall.remaining).where(OddsCall.source == SOURCE, OddsCall.remaining.is_not(None))
                          .order_by(OddsCall.taken_at.desc(), OddsCall.id.desc()).limit(1))


@dataclass
class Budget:
    """This month's credits: what we may still spend, and whether a call fits."""

    monthly: int  # odds_api.monthly_credit_budget
    spent: int  # what our calls cost this month
    plan_remaining: int | None  # what the plan has left, from the latest reply
    daily_need: int  # the essential credits of one day: the 3 PM call and every closing wave

    @property
    def left(self) -> int:
        return self.monthly - self.spent

    def reserve(self, today: date) -> int:
        """Credits kept for the essential calls of the days left in the month after today."""
        days_after = calendar.monthrange(today.year, today.month)[1] - today.day
        return days_after * self.daily_need

    def refuse(self, cost: int, today: date, essential: bool, later_today: int = 0) -> str | None:
        """Why a call costing this much can't go now, or None if it may. later_today: essential credits still
        needed today after this call (the closing waves with picks or leans still to come)."""
        if self.plan_remaining is not None and cost > self.plan_remaining:
            return (f"The Odds API plan has only {self.plan_remaining} credits left this month and the call costs "
                    f"{cost}")
        if self.spent + cost > self.monthly:
            return (f"this month's odds budget of {self.monthly} credits would be passed ({self.spent} spent, the "
                    f"call costs {cost})")
        if not essential and self.spent + cost + later_today + self.reserve(today) > self.monthly:
            return ("credits are kept for the closing prices of picks and leans this month "
                    f"({self.spent} of {self.monthly} spent)")
        return None

    def describe(self) -> str:
        plan = f"; the plan has {self.plan_remaining} left" if self.plan_remaining is not None else ""
        return f"{self.spent} of {self.monthly} odds credits used this month{plan}"


def load_budget(session: Session, settings: Any, today: date) -> Budget:
    odds = settings.odds_api
    per_call = call_cost(len(odds.live_markets), len(odds.live_bookmakers))
    return Budget(int(odds.monthly_credit_budget), month_spent(session, today), latest_remaining(session),
                  per_call * (1 + int(settings.pipeline.closing_waves)))


# ---------------------------------------------------------------- the calls


@dataclass(frozen=True)
class Counters:
    """The plan's counters from a reply's headers."""

    cost: int  # what this call cost (x-requests-last)
    used: int | None  # credits used this month (x-requests-used)
    remaining: int | None  # credits left this month (x-requests-remaining)

    @classmethod
    def read(cls, headers: Mapping[str, str], estimate: int) -> Counters:
        def number(name: str) -> int | None:
            value = headers.get(name)
            try:
                return int(float(value)) if value not in (None, "") else None
            except (TypeError, ValueError):
                return None

        last = number("x-requests-last")
        return cls(estimate if last is None else last, number("x-requests-used"), number("x-requests-remaining"))


def _zulu(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class OddsLive:
    """A polite client for The Odds API's live odds. The key travels only in the request, never in a file or log."""

    def __init__(self, fetcher: Fetcher, url: str, key: str, sport: str, bookmakers: Sequence[str],
                 markets: Sequence[str]) -> None:
        self.fetcher = fetcher
        self.url = url.rstrip("/")
        self._key = key
        self.sport = sport
        self.bookmakers = list(bookmakers)
        self.markets = list(markets)

    def __repr__(self) -> str:  # never shows the key
        return f"OddsLive({self.sport}, {len(self.bookmakers)} books, {','.join(self.markets)})"

    @classmethod
    def from_config(cls, config: Config, fetcher: Fetcher) -> OddsLive:
        odds = config.settings.odds_api
        return cls(fetcher, config.settings.sources.odds_api_url, config.secrets.require("odds_api.key"), odds.sport,
                   odds.live_bookmakers, odds.live_markets)

    @property
    def cost(self) -> int:
        """What one call costs at most."""
        return call_cost(len(self.markets), len(self.bookmakers))

    def _params(self) -> dict[str, str]:
        return {"apiKey": self._key, "markets": ",".join(self.markets), "bookmakers": ",".join(self.bookmakers),
                "oddsFormat": "decimal", "dateFormat": "iso"}

    def counters(self) -> Counters:
        """The free list of sports, read for the plan's counters."""
        data = self.fetcher.get_json(f"{self.url}/sports", None, {"apiKey": self._key})
        if not isinstance(data, list):
            raise LiveOddsError("The Odds API's list of sports isn't a list; its layout may have changed.")
        return Counters.read(self.fetcher.last_headers, 0)

    def slate(self, start: datetime, end: datetime, cache_name: str) -> tuple[list[dict[str, Any]], Counters]:
        """Every game starting from start to end, with moneyline and totals from the named books."""
        params = {**self._params(), "commenceTimeFrom": _zulu(start), "commenceTimeTo": _zulu(end)}
        data = self.fetcher.get_json(f"{self.url}/sports/{self.sport}/odds", cache_name, params)
        if not isinstance(data, list):
            raise LiveOddsError("The Odds API's odds reply isn't a list of games; its layout may have changed.")
        return [e for e in data if isinstance(e, dict)], Counters.read(self.fetcher.last_headers, self.cost)

    def event(self, event_id: str, cache_name: str) -> tuple[list[dict[str, Any]], Counters]:
        """One game again (a re-check), as a list of one game, or none if it's gone."""
        data = self.fetcher.get_json(f"{self.url}/sports/{self.sport}/events/{event_id}/odds", cache_name,
                                     self._params())
        if not isinstance(data, dict):
            raise LiveOddsError("The Odds API's reply for one game isn't a game; its layout may have changed.")
        return ([data] if data.get("id") else []), Counters.read(self.fetcher.last_headers, self.cost)


def record_call(session: Session, *, us_date: date, kind: str, taken_at: datetime, source: str,
                quotes: Sequence[Quote], counters: Counters | None = None, wave: int | None = None,
                event_id: str | None = None, file: str | None = None, note: str | None = None) -> OddsCall:
    """Store one snapshot and its quotes. Run it straight after the call, so spent credits are always counted."""
    call = OddsCall(us_date=us_date, kind=kind, wave=wave, event_id=event_id, taken_at=taken_at, source=source,
                    cost=counters.cost if counters else 0, used=counters.used if counters else None,
                    remaining=counters.remaining if counters else None,
                    games=len({q.game_id for q in quotes}), file=file, note=note)
    session.add(call)
    session.flush()
    for q in quotes:
        session.add(OddsQuote(call_id=call.id, game_id=q.game_id, market=q.market, line=q.line,
                              home_price=q.home_price, away_price=q.away_price, home_chance=q.home_chance,
                              books=q.books, pinnacle_home=q.pinnacle_home, pinnacle_away=q.pinnacle_away))
    return call


def stored_quotes(session: Session, call_id: int) -> list[Quote]:
    rows = session.scalars(select(OddsQuote).where(OddsQuote.call_id == call_id))
    return [Quote(r.game_id, r.market, r.line, r.home_price, r.away_price, r.home_chance, r.books, r.pinnacle_home,
                  r.pinnacle_away) for r in rows]


def quotes_json(quotes: Iterable[Quote]) -> str:
    return json.dumps([q.as_dict() for q in quotes], sort_keys=True)


@dataclass
class Taken:
    """What one snapshot attempt did: the stored call and its reading, or why no call went."""

    call: OddsCall | None = None
    reading: Reading | None = None
    refused: str | None = None


def take_snapshot(session: Session, api: OddsLive, settings: Any, names: TeamNames, *, kind: str, us_date: date,
                  now: datetime, games: Sequence[SlateGame], start: datetime | None = None,
                  end: datetime | None = None, event_id: str | None = None, essential: bool = True,
                  later_today: int = 0, wave: int | None = None) -> Taken:
    """Ask The Odds API for one snapshot if the budget allows it, and store it straight away.

    A slate or wave call gives start and end (first pitches from start to end); a re-check
    gives event_id. now is when the call is made: games already under way are left out.
    """
    budget = load_budget(session, settings, now.date())
    if budget.plan_remaining is None:  # no reply this month yet: read the plan's counters for free first
        budget.plan_remaining = api.counters().remaining
    why = budget.refuse(api.cost, now.date(), essential, later_today)
    if why is not None:
        return Taken(refused=why)
    stamp = f"{kind}{wave or ''}_{now.astimezone(UTC):%H%M%S}"
    cache_name = f"odds_api/live/{us_date.isoformat()}/{stamp}.json"
    if event_id is not None:
        events, counters = api.event(event_id, cache_name)
    elif start is not None and end is not None:
        events, counters = api.slate(start, end, cache_name)
    else:
        raise ValueError("take_snapshot needs start and end, or an event_id")
    reading = read_events(events, games, names, not_started_by=now)
    call = record_call(session, us_date=us_date, kind=kind, taken_at=now, source=SOURCE, quotes=reading.quotes,
                       counters=counters, wave=wave, event_id=event_id, file=cache_name,
                       note="; ".join(reading.notes)[:2000] or None)
    return Taken(call, reading)
