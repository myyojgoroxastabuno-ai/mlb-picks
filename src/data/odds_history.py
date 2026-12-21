"""Past odds in the odds_history table, linked to our games, with a coverage report.

Two sources fill it, and neither is a betting site (we never scrape those):

- the free 2025 set on Hugging Face (CC BY 4.0), source "free_2025": for each game, the
  market's consensus with each bookmaker's margin taken out (the median of 12 to 17
  bookmakers), at the opening and at the close. Moneyline comes as a home-win chance at
  both moments; totals as the line at both moments and the over chance at the close only;
- The Odds API's past snapshots at 07:00 UTC (3 PM Manila), source "odds_api", one row per
  bookmaker, once the paid month is bought (src/data/odds_api.py downloads them).

A moneyline row names the team its price backs (team_id), so a source that lists the
home team differently from us still reads right. Every price is decimal odds: 2.50 pays
2.50 pesos for each peso staked, stake included.
"""

from __future__ import annotations

import csv
import io
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import and_, delete, func, insert, select, update
from sqlalchemy.orm import Session

from src.config import Config
from src.data.errors import DataError
from src.data.fetch import Fetcher
from src.data.tables import Game, OddsLine
from src.data.teams import TeamNames

FREE_SOURCE = "free_2025"
API_SOURCE = "odds_api"
CONSENSUS = "consensus"
MARKETS = ("moneyline", "total")
KINDS = ("opening", "3pm", "closing")
MIN_PRICE, MAX_PRICE = 1.01, 50.0  # decimal odds outside this range are a data problem
FREE_COLUMNS = ("game_id", "date_et", "start_time_utc", "season", "season_type", "home_team", "away_team",
                "bookmakers", "open_home_win_prob", "close_home_win_prob", "open_total", "close_total",
                "close_over_prob")


class OddsError(DataError):
    """An odds file or reply we can't use. The message says what to do."""


# ---------------------------------------------------------------- odds math


def american_to_decimal(american: float) -> float:
    """American odds as decimal odds: +150 -> 2.50 (win 150 on 100) and -200 -> 1.50 (win 100 on 200)."""
    if american >= 100:
        return round(1 + american / 100, 4)
    if american <= -100:
        return round(1 + 100 / -american, 4)
    raise OddsError(f"American odds of {american:+g} don't exist: they're +100 or more, or -100 or less.")


def fair_price(chance: float) -> float:
    """The decimal odds with no margin for a chance: 0.40 -> 2.50."""
    if not 0 < chance < 1:
        raise OddsError(f"A chance of {chance} isn't between 0 and 1.")
    return round(1 / chance, 4)


def no_vig_chances(prices: Sequence[float]) -> list[float]:
    """Each side's chance with the bookmaker's margin taken out proportionally: [1.91, 1.91] -> [0.5, 0.5]."""
    implied = [1 / p for p in prices]
    total = sum(implied)
    return [x / total for x in implied]


def price_ok(price: float | None) -> bool:
    """True for decimal odds a bookmaker could really offer (1.01 to 50)."""
    return price is not None and math.isfinite(price) and MIN_PRICE <= price <= MAX_PRICE


# ---------------------------------------------------------------- the free 2025 set


@dataclass
class OddsRows:
    """Odds rows from one source and season, before they're saved, with notes for the report."""

    source: str
    season: int
    rows: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def events(self) -> int:
        return len({row["event_id"] for row in self.rows})


def download_free_set(fetcher: Fetcher, config: Config, fresh: bool = False) -> Path:
    """The free 2025 set's CSV file, downloaded once into data/raw/odds/."""
    name = "odds/free_2025/mlb_2025_closing_odds.csv"
    if fresh:
        fetcher.cached_path(name).unlink(missing_ok=True)
    fetcher.get(config.settings.sources.free_odds_2025_url, name)
    return fetcher.cached_path(name)


def _utc(text: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _float(text: str | None) -> float | None:
    try:
        value = float(text) if text not in (None, "") else None
    except ValueError:
        return None
    return value if value is not None and math.isfinite(value) else None


def read_free_set(path: Path, names: TeamNames) -> OddsRows:
    """The free 2025 set as odds rows: moneyline and totals, at the opening and the close."""
    text = Path(path).read_text(encoding="utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    missing = [c for c in FREE_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise OddsError(f"The free 2025 odds file has no column {', '.join(missing)}. Its layout changed; "
                        "look at the file before using it.")
    out = OddsRows(FREE_SOURCE, 2025)
    for line in reader:
        event = line["game_id"].strip()
        home_id, away_id = names.team_id(line["home_team"]), names.team_id(line["away_team"])
        us_date = _day(line["date_et"])
        if not event or us_date is None or home_id is None or away_id is None:
            out.notes.append(f"free set game {event or '?'} ({line['away_team']} at {line['home_team']}, "
                             f"{line['date_et']}) left out: unknown date or team name")
            continue
        start = _utc(line["start_time_utc"])
        base = {
            "source": FREE_SOURCE, "event_id": event, "season": int(line["season"] or 2025), "us_date": us_date,
            "start_utc": start, "home_team": line["home_team"][:40], "away_team": line["away_team"][:40],
            "game_id": None, "book": CONSENSUS, "fair": True, "books": int(_float(line["bookmakers"]) or 0) or None,
        }
        for kind, chance_column, taken in (("opening", "open_home_win_prob", None),
                                           ("closing", "close_home_win_prob", start)):
            chance = _float(line[chance_column])
            if chance is None or not 0.02 <= chance <= 0.98:
                out.notes.append(f"free set game {event}: {kind} moneyline chance {line[chance_column]!r} left out")
                continue
            for outcome, team_id, p in (("home", home_id, chance), ("away", away_id, 1 - chance)):
                out.rows.append({**base, "market": "moneyline", "outcome": outcome, "team_id": team_id, "line": None,
                                 "price": fair_price(p), "kind": kind, "taken_at_utc": taken})
        for kind, line_column, over_column, taken in (("opening", "open_total", None, None),
                                                      ("closing", "close_total", "close_over_prob", start)):
            total = _float(line[line_column])
            if total is None or not 3 <= total <= 20:
                out.notes.append(f"free set game {event}: {kind} total {line[line_column]!r} left out")
                continue
            over = _float(line[over_column]) if over_column else None
            if over is not None and not 0.02 <= over <= 0.98:
                out.notes.append(f"free set game {event}: closing over chance {line[over_column]!r} left out")
                over = None
            for outcome, p in (("over", over), ("under", None if over is None else 1 - over)):
                out.rows.append({**base, "market": "total", "outcome": outcome, "team_id": None, "line": total,
                                 "price": fair_price(p) if p is not None else None, "kind": kind,
                                 "taken_at_utc": taken})
    return out


def _day(text: str | None) -> date | None:
    try:
        return date.fromisoformat((text or "").strip())
    except ValueError:
        return None


def save_rows(session: Session, odds: OddsRows) -> int:
    """Swap the stored rows of this source and season for these. Run it inside one transaction."""
    session.execute(delete(OddsLine).where(OddsLine.source == odds.source, OddsLine.season == odds.season))
    for start in range(0, len(odds.rows), 2000):
        session.execute(insert(OddsLine), odds.rows[start:start + 2000])
    return len(odds.rows)


# ---------------------------------------------------------------- linking to our games


@dataclass
class LinkResult:
    """How one source's season matched our games."""

    source: str
    season: int
    linked: int = 0
    events: int = 0
    notes: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return f"{self.linked} of {self.events} {self.source} games linked"


@dataclass(frozen=True)
class _Event:
    event_id: str
    us_date: date
    start_utc: datetime | None
    pair: frozenset[int]
    label: str


@dataclass(frozen=True)
class _Ours:
    game_id: str
    us_date: date
    completed_us_date: date | None
    game_number: int
    first_pitch_utc: datetime | None
    pair: frozenset[int]


def _events(session: Session, source: str, season: int) -> list[_Event]:
    """One entry per source game, with the two teams its moneyline rows (or names) point to."""
    teams: dict[str, set[int]] = defaultdict(set)
    facts: dict[str, tuple[date, datetime | None, str]] = {}
    query = select(OddsLine.event_id, OddsLine.us_date, OddsLine.start_utc, OddsLine.team_id, OddsLine.home_team,
                   OddsLine.away_team).where(OddsLine.source == source, OddsLine.season == season)
    for event_id, us_date, start, team_id, home, away in session.execute(query):
        if team_id is not None:
            teams[event_id].add(team_id)
        facts.setdefault(event_id, (us_date, start, f"{away} at {home}"))
    return [_Event(e, d, s, frozenset(teams[e]), label) for e, (d, s, label) in sorted(facts.items())
            if len(teams[e]) == 2]


def _distance(event: _Event, game: _Ours) -> float:
    if event.start_utc is None or game.first_pitch_utc is None:
        return 0.0
    return abs((event.start_utc - game.first_pitch_utc).total_seconds())


def match_events(events: Iterable[_Event], games: Iterable[_Ours]) -> tuple[dict[str, str], list[str]]:
    """Which of our games each source game is: {event_id: game_id}, plus notes on anything odd.

    A source game matches ours on the date and the two teams, whoever is listed at home. In
    a doubleheader, games pair up by start time. A suspended game the source files under the
    day it ended matches on that day, and a game a day off matches as a last resort, with a note.
    """
    by_day: dict[tuple[date, frozenset[int]], list[_Ours]] = defaultdict(list)
    by_end: dict[tuple[date, frozenset[int]], list[_Ours]] = defaultdict(list)
    for game in games:
        by_day[(game.us_date, game.pair)].append(game)
        if game.completed_us_date:
            by_end[(game.completed_us_date, game.pair)].append(game)
    grouped: dict[tuple[date, frozenset[int]], list[_Event]] = defaultdict(list)
    for event in events:
        grouped[(event.us_date, event.pair)].append(event)

    links: dict[str, str] = {}
    used: set[str] = set()
    notes: list[str] = []

    def free(found: Iterable[_Ours]) -> list[_Ours]:
        return sorted((g for g in found if g.game_id not in used),
                      key=lambda g: (g.game_number, g.first_pitch_utc or datetime.min.replace(tzinfo=UTC)))

    def pair_up(event: _Event, game: _Ours, how: str = "") -> None:
        links[event.event_id] = game.game_id
        used.add(game.game_id)
        if how:
            notes.append(f"{event.label} on {event.us_date} matched {game.game_id} ({how})")

    for key, items in sorted(grouped.items(), key=lambda kv: (kv[0][0], sorted(kv[0][1]))):
        items.sort(key=lambda e: (e.start_utc or datetime.min.replace(tzinfo=UTC), e.event_id))
        day, pair = key
        same = free(by_day.get(key, []))
        left = list(items)
        if len(same) == len(left):  # the usual case, and doubleheaders: first with first
            for event, game in zip(left, same, strict=True):
                pair_up(event, game)
            continue
        if len(same) > len(left):  # the source lacks one of our games: each of its games takes the nearest
            for event in left:
                best = min(same, key=lambda g, e=event: _distance(e, g))
                same.remove(best)
                pair_up(event, best)
            continue
        for game in same:  # the source has more: our games take the nearest, the rest try other days
            best = min(left, key=lambda e, g=game: _distance(e, g))
            left.remove(best)
            pair_up(best, game)
        for event in left:
            ended = free(by_end.get(key, []))
            if ended:  # a suspended game the source files under the day it ended
                pair_up(event, ended[0], "the day it ended")
                continue
            near = [(shift, free(by_day.get((day + timedelta(days=shift), pair), []))) for shift in (-1, 1)]
            shift, found = next(((s, f) for s, f in near if f), (0, []))
            if found:
                pair_up(event, found[0], f"1 day {'earlier' if shift < 0 else 'later'}")
                continue
            notes.append(f"{event.label} on {event.us_date} (source game {event.event_id}) matches none of our games")
    return links, notes


def link_season(session: Session, source: str, season: int) -> LinkResult:
    """Give every odds row of this source and season its game_id (or none, with a note)."""
    events = _events(session, source, season)
    games = [
        _Ours(gid, d, done, number or 0, fp, frozenset((a, h)))
        for gid, d, done, number, fp, a, h in session.execute(
            select(Game.game_id, Game.us_date, Game.completed_us_date, Game.game_number, Game.first_pitch_utc,
                   Game.away_team_id, Game.home_team_id).where(Game.season == season))
    ]
    links, notes = match_events(events, games)
    session.execute(update(OddsLine).where(OddsLine.source == source, OddsLine.season == season)
                    .values(game_id=None))
    by_game: dict[str, list[str]] = defaultdict(list)
    for event_id, game_id in links.items():
        by_game[game_id].append(event_id)
    for game_id, event_ids in by_game.items():
        session.execute(update(OddsLine).where(OddsLine.source == source, OddsLine.event_id.in_(event_ids))
                        .values(game_id=game_id))
    return LinkResult(source, season, len(links), len(events), notes)


# ---------------------------------------------------------------- coverage


@dataclass(frozen=True)
class Coverage:
    """How many of a season's regular-season games have prices, by market and moment."""

    season: int
    games: int
    counts: Mapping[tuple[str, str], int]  # (market, kind) -> games with a price for both sides
    lines: Mapping[tuple[str, str], int]  # (market, kind) -> games with a totals line, priced or not

    def share(self, market: str, kind: str) -> float:
        return self.counts.get((market, kind), 0) / self.games if self.games else 0.0


def coverage(session: Session, seasons: Iterable[int]) -> list[Coverage]:
    """Coverage of regular-season games by market and moment, counting a game once whatever its books."""
    out = []
    for season in seasons:
        regular = select(Game.game_id).where(Game.season == season, Game.game_type == "R")
        games = session.scalar(select(func.count()).select_from(regular.subquery())) or 0
        priced = (
            select(OddsLine.market, OddsLine.kind, OddsLine.game_id, OddsLine.book)
            .where(OddsLine.game_id.in_(regular), OddsLine.price.is_not(None))
            .group_by(OddsLine.market, OddsLine.kind, OddsLine.game_id, OddsLine.book)
            .having(func.count(func.distinct(OddsLine.outcome)) == 2)
            .subquery()
        )
        counts = {
            (market, kind): n for market, kind, n in session.execute(
                select(priced.c.market, priced.c.kind, func.count(func.distinct(priced.c.game_id)))
                .group_by(priced.c.market, priced.c.kind))
        }
        lines = {
            (market, kind): n for market, kind, n in session.execute(
                select(OddsLine.market, OddsLine.kind, func.count(func.distinct(OddsLine.game_id)))
                .where(and_(OddsLine.game_id.in_(regular), OddsLine.line.is_not(None)))
                .group_by(OddsLine.market, OddsLine.kind))
        }
        out.append(Coverage(season, games, counts, lines))
    return out


def stand_in_kind(cov: Coverage, market: str) -> str | None:
    """Which moment stands for 3 PM in a season: 3pm itself, else the opening (the free 2025 set)."""
    if cov.counts.get((market, "3pm")):
        return "3pm"
    if cov.counts.get((market, "opening")) or cov.lines.get((market, "opening")):
        return "opening"
    return None


def render_coverage(rows: Sequence[Coverage], waiting: Iterable[int] = ()) -> list[str]:
    """The coverage table for the report, in Markdown, one line per season."""
    waiting = set(waiting)
    lines = [
        "| Season | Regular-season games | Moneyline at 3 PM | Totals at 3 PM | Moneyline at the close "
        "| Totals at the close |",
        "|---|---|---|---|---|---|",
    ]

    def cell(cov: Coverage, market: str, kind: str | None, paid: bool = True) -> str:
        if kind is None:  # the paid month brings 3 PM prices only; closing prices come from the free set
            return "none" + (" (paid month not bought)" if paid and cov.season in waiting else "")
        n = cov.counts.get((market, kind), 0)
        text = f"{n:,} ({n / cov.games:.0%})" if cov.games else "0"
        if market == "total" and kind == "opening" and not n:
            m = cov.lines.get((market, kind), 0)
            text = f"line only: {m:,} ({m / cov.games:.0%})" if cov.games else "0"
        return text + (" from the opening" if kind == "opening" else "")

    for cov in rows:
        lines.append(
            f"| {cov.season} | {cov.games:,} | {cell(cov, 'moneyline', stand_in_kind(cov, 'moneyline'))} "
            f"| {cell(cov, 'total', stand_in_kind(cov, 'total'))} "
            f"| {cell(cov, 'moneyline', 'closing' if cov.counts.get(('moneyline', 'closing')) else None, False)} "
            f"| {cell(cov, 'total', 'closing' if cov.counts.get(('total', 'closing')) else None, False)} |"
        )
    return lines


MOMENTS = ("3pm", "closing")


def market_home_chances(session: Session, seasons: Iterable[int], moment: str = "3pm") -> dict[str, float]:
    """The market's chance that our home team wins, margin taken out, for each priced game of these seasons.

    moment "3pm" uses the 3 PM prices, or the opening ones for a game that has no 3 PM price
    (the free 2025 set); "closing" uses the closing prices. Each bookmaker's two prices lose
    their margin proportionally, then the middle (median) of the bookmakers' chances is the
    market's. The free set is already one consensus, so it passes through.
    """
    if moment not in MOMENTS:
        raise OddsError(f"Unknown moment {moment!r}: use 3pm or closing.")
    kinds = ("3pm", "opening") if moment == "3pm" else ("closing",)
    query = (
        select(OddsLine.game_id, OddsLine.kind, OddsLine.book, OddsLine.team_id, OddsLine.price, Game.home_team_id)
        .join(Game, Game.game_id == OddsLine.game_id)
        .where(OddsLine.market == "moneyline", OddsLine.kind.in_(kinds), OddsLine.season.in_(list(seasons)),
               OddsLine.price.is_not(None))
    )
    books: dict[tuple[str, str, str], dict[str, float]] = defaultdict(dict)
    for game_id, kind, book, team_id, price, home_id in session.execute(query):
        if price_ok(price):
            books[(game_id, kind, book)]["home" if team_id == home_id else "away"] = price
    by_game: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for (game_id, kind, _), prices in books.items():
        if set(prices) == {"home", "away"}:
            by_game[game_id][kind].append(no_vig_chances([prices["home"], prices["away"]])[0])
    out = {}
    for game_id, kinds_found in by_game.items():
        chances = next(kinds_found[k] for k in kinds if kinds_found.get(k))
        out[game_id] = float(sorted(chances)[len(chances) // 2] if len(chances) % 2 else
                             sum(sorted(chances)[len(chances) // 2 - 1:len(chances) // 2 + 1]) / 2)
    return out


def market_prices(session: Session, seasons: Iterable[int], moment: str = "3pm") -> dict[str, dict[str, float]]:
    """The reference price for each side of each priced game: the middle (median) bookmaker's decimal odds.

    moment "3pm" uses the 3 PM prices, or the opening ones for a game that has no 3 PM price;
    "closing" uses the closing prices. Unlike market_home_chances, each price keeps its
    bookmaker's margin, as a bettor would see it. The free 2025 set has only fair prices (its
    margin already taken out), so in 2025 the reference price is the fair price.
    """
    if moment not in MOMENTS:
        raise OddsError(f"Unknown moment {moment!r}: use 3pm or closing.")
    kinds = ("3pm", "opening") if moment == "3pm" else ("closing",)
    query = (
        select(OddsLine.game_id, OddsLine.kind, OddsLine.team_id, OddsLine.price, Game.home_team_id)
        .join(Game, Game.game_id == OddsLine.game_id)
        .where(OddsLine.market == "moneyline", OddsLine.kind.in_(kinds), OddsLine.season.in_(list(seasons)),
               OddsLine.price.is_not(None))
    )
    found: dict[str, dict[str, dict[str, list[float]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for game_id, kind, team_id, price, home_id in session.execute(query):
        if price_ok(price):
            found[game_id][kind]["home" if team_id == home_id else "away"].append(price)
    out = {}
    for game_id, by_kind in found.items():
        kind = next(k for k in kinds if by_kind.get(k))
        out[game_id] = {side: _median(prices) for side, prices in by_kind[kind].items()}
    return out


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    return float(ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2)


def odd_prices(session: Session) -> list[str]:
    """Stored prices outside 1.01 to 50, which no bookmaker offers: a sign of a broken source."""
    query = select(OddsLine.source, OddsLine.event_id, OddsLine.book, OddsLine.price).where(
        OddsLine.price.is_not(None), (OddsLine.price < MIN_PRICE) | (OddsLine.price > MAX_PRICE))
    return [f"{source} game {event}, {book}: price {price}" for source, event, book, price in session.execute(query)]
