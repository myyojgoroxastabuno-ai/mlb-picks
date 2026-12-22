"""The live database's tables for the daily pipeline (Phase 6): today's games, odds, picks and results.

Every Phase 6 job writes here: data/live.db for the paper test, or data/replay.db for a
`--date` replay of a past day, so a replay can never mix with the paper test's numbers.
Each table says which job fills it. Times are stored in UTC, and game IDs are ours (like
NYA202704010, the same form as in data/mlb.db).

Size: about 15 games, 6 odds calls and a few picks a day stay far under the 50 MB limit
(setting paths.live_db_max_mb). Each odds call's full reply is kept on disk in
data/raw/odds_api/live/, so the database only needs one summary row per game and market.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.db import LiveBase, UTCDateTime

PICK = "pick"
PRICE_CHECK = "price_check"
KINDS = (PICK, PRICE_CHECK)

# A pick's state, set by the update job and my book's price:
OPEN = "open"  # as made at 3 PM
STILL_GOOD = "still_good"  # re-checked after a change and still strong
CHANGED = "changed"  # re-checked after a starter change and no longer strong (or its chance moved)
CANCELLED = "cancelled"  # the game was postponed or cancelled: the pick is void
DROPPED = "dropped"  # my book's price is below the lowest odds worth taking, so it isn't bet
STATES = (OPEN, STILL_GOOD, CHANGED, CANCELLED, DROPPED)

# What I did with a pick (Phase 7's /placed and /skip)
PLACED = "placed"
SKIPPED = "skipped"
BET_ACTIONS = (PLACED, SKIPPED)


class LiveGame(LiveBase):
    """One game of a US date the jobs looked at, as MLB lists it now. Filled by daily, update and results."""

    __tablename__ = "games"

    game_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    game_pk: Mapped[int] = mapped_column(Integer, index=True)  # MLB's game ID; a makeup game keeps it
    season: Mapped[int] = mapped_column(Integer)
    us_date: Mapped[date] = mapped_column(Date, index=True)
    game_number: Mapped[int] = mapped_column(Integer)  # 0 single game; 1 or 2 in a doubleheader
    game_type: Mapped[str] = mapped_column(String(1))  # R regular season; F, D, L, W postseason rounds
    away_team_id: Mapped[int] = mapped_column(Integer)
    home_team_id: Mapped[int] = mapped_column(Integer)
    venue_id: Mapped[int | None] = mapped_column(Integer)
    neutral_site: Mapped[bool] = mapped_column(Boolean, default=False)
    first_pitch_utc: Mapped[datetime | None] = mapped_column(UTCDateTime)
    time_tbd: Mapped[bool] = mapped_column(Boolean, default=False)  # a doubleheader's game 2 with no set time
    day_night: Mapped[str | None] = mapped_column(String(5))
    scheduled_innings: Mapped[int] = mapped_column(Integer, default=9)
    state: Mapped[str] = mapped_column(String(10))  # scheduled, live, final, postponed, cancelled or suspended
    status: Mapped[str] = mapped_column(String(40))  # MLB's own words, like "Pre-Game" or "Postponed"
    away_probable_id: Mapped[int | None] = mapped_column(Integer)  # the announced starting pitchers (MLB IDs)
    home_probable_id: Mapped[int | None] = mapped_column(Integer)
    away_probable_name: Mapped[str | None] = mapped_column(String(60))
    home_probable_name: Mapped[str | None] = mapped_column(String(60))
    away_score: Mapped[int | None] = mapped_column(Integer)
    home_score: Mapped[int | None] = mapped_column(Integer)
    innings: Mapped[int | None] = mapped_column(Integer)  # innings played, once final (a shortened game voids totals)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Forecast(LiveBase):
    """The day-ahead weather forecast for one game's first pitch, as the daily job used it."""

    __tablename__ = "forecasts"

    game_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    us_date: Mapped[date] = mapped_column(Date, index=True)
    venue_id: Mapped[int | None] = mapped_column(Integer)
    roof: Mapped[str] = mapped_column(String(8))  # open, closed (a dome) or unknown (a retractable roof)
    forecast_for_utc: Mapped[datetime] = mapped_column(UTCDateTime)  # first pitch, to the nearest hour
    lead_hours: Mapped[int | None] = mapped_column(Integer)  # 24: made a day before that hour; empty for a dome
    temperature_c: Mapped[float | None] = mapped_column(Float)
    humidity_pct: Mapped[float | None] = mapped_column(Float)
    wind_kmh: Mapped[float | None] = mapped_column(Float)
    wind_from_deg: Mapped[float | None] = mapped_column(Float)
    wind_out_kmh: Mapped[float | None] = mapped_column(Float)  # toward center field; below 0 blows in
    precip_mm: Mapped[float | None] = mapped_column(Float)  # rain over the game's first 3 hours
    source: Mapped[str] = mapped_column(String(12))  # open-meteo, dome or stored (a replay)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime)


class OddsCall(LiveBase):
    """One odds snapshot: a call to The Odds API (or, in a replay, the stored odds). Filled by daily and closing."""

    __tablename__ = "odds_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    us_date: Mapped[date] = mapped_column(Date, index=True)
    kind: Mapped[str] = mapped_column(String(8))  # 3pm, closing or recheck
    wave: Mapped[int | None] = mapped_column(Integer)  # the closing wave's number
    event_id: Mapped[str | None] = mapped_column(String(40))  # a re-check's single game, in The Odds API's terms
    taken_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)  # when the snapshot was taken
    source: Mapped[str] = mapped_column(String(10))  # odds_api, or stored in a replay
    cost: Mapped[int] = mapped_column(Integer, default=0)  # credits it cost (The Odds API's x-requests-last)
    used: Mapped[int | None] = mapped_column(Integer)  # the plan's credits used after it (x-requests-used)
    remaining: Mapped[int | None] = mapped_column(Integer)  # the plan's credits left after it
    games: Mapped[int] = mapped_column(Integer, default=0)  # our games it priced
    file: Mapped[str | None] = mapped_column(String(160))  # the saved reply, under data/raw/
    note: Mapped[str | None] = mapped_column(Text)


class OddsQuote(LiveBase):
    """One game and market in one snapshot: the middle bookmaker's prices and the no-vig chance."""

    __tablename__ = "odds_quotes"
    __table_args__ = (UniqueConstraint("call_id", "game_id", "market"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    call_id: Mapped[int] = mapped_column(ForeignKey("odds_calls.id"), index=True)
    game_id: Mapped[str] = mapped_column(String(12), index=True)
    market: Mapped[str] = mapped_column(String(10))  # moneyline or total
    line: Mapped[float | None] = mapped_column(Float)  # a total's runs line, like 8.5
    home_price: Mapped[float | None] = mapped_column(Float)  # the median book's price for home (totals: over)
    away_price: Mapped[float | None] = mapped_column(Float)  # ... for away (totals: under)
    home_chance: Mapped[float | None] = mapped_column(Float)  # the median book's no-vig chance for home (over)
    books: Mapped[int] = mapped_column(Integer, default=0)
    pinnacle_home: Mapped[float | None] = mapped_column(Float)
    pinnacle_away: Mapped[float | None] = mapped_column(Float)


class DayRun(LiveBase):
    """What the daily job decided for one US date. One row a date, so a second run changes nothing."""

    __tablename__ = "days"

    us_date: Mapped[date] = mapped_column(Date, primary_key=True)
    made_at: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(10))  # picks, no_picks, no_games, paused or blocked
    model_version: Mapped[str | None] = mapped_column(String(30))
    games: Mapped[int] = mapped_column(Integer, default=0)  # the date's games
    predicted: Mapped[int] = mapped_column(Integer, default=0)  # games with a model chance
    picks: Mapped[int] = mapped_column(Integer, default=0)
    price_checks: Mapped[int] = mapped_column(Integer, default=0)
    leans: Mapped[int] = mapped_column(Integer, default=0)
    parlay: Mapped[bool] = mapped_column(Boolean, default=False)
    on_time: Mapped[bool] = mapped_column(Boolean)  # made by 3:30 PM Manila (go-live bar 4d)
    note: Mapped[str | None] = mapped_column(Text)  # why there are no picks, and the games left out


class Pick(LiveBase):
    """A strong pick or a price check, as made at 3 PM, with what happened to it later."""

    __tablename__ = "picks"
    __table_args__ = (UniqueConstraint("us_date", "game_id", "market", "side"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    us_date: Mapped[date] = mapped_column(Date, index=True)
    number: Mapped[int] = mapped_column(Integer)  # as shown that day: picks first, then price checks
    kind: Mapped[str] = mapped_column(String(11))  # pick or price_check
    game_id: Mapped[str] = mapped_column(String(12), index=True)
    market: Mapped[str] = mapped_column(String(10))
    side: Mapped[str] = mapped_column(String(5))  # home or away (over or under)
    line: Mapped[float | None] = mapped_column(Float)
    label: Mapped[str] = mapped_column(String(80))  # like "New York Yankees to win"
    model_version: Mapped[str] = mapped_column(String(30))
    model_chance: Mapped[float] = mapped_column(Float)
    market_chance: Mapped[float] = mapped_column(Float)  # the market's no-vig chance at 3 PM
    chance: Mapped[float] = mapped_column(Float)  # the blended chance (a starter change can update it)
    reference_price: Mapped[float] = mapped_column(Float)  # the median book's price at 3 PM
    worse_by: Mapped[float] = mapped_column(Float)
    book_price: Mapped[float | None] = mapped_column(Float)  # my book's price, once typed in
    price: Mapped[float] = mapped_column(Float)  # the price it's judged at: my book's, else the reference made worse
    edge: Mapped[float] = mapped_column(Float)
    min_odds: Mapped[float] = mapped_column(Float)  # the lowest odds worth taking, as shown
    stake: Mapped[int] = mapped_column(Integer, default=0)  # PHP; 0 for a price check
    first_pitch_utc: Mapped[datetime | None] = mapped_column(UTCDateTime)
    away_starter_id: Mapped[int | None] = mapped_column(Integer)  # the probable starters it was made with
    home_starter_id: Mapped[int | None] = mapped_column(Integer)
    reasons: Mapped[str | None] = mapped_column(Text)  # JSON: 2 or 3 plain sentences
    state: Mapped[str] = mapped_column(String(10), default=OPEN)
    state_note: Mapped[str | None] = mapped_column(Text)
    made_at: Mapped[datetime] = mapped_column(UTCDateTime)
    promoted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)  # a price check my book's price made strong
    updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    outcome: Mapped[str | None] = mapped_column(String(4))  # win, loss, push or void, once graded
    profit: Mapped[float | None] = mapped_column(Float)  # PHP
    close_chance: Mapped[float | None] = mapped_column(Float)  # the market's no-vig chance at the close
    clv: Mapped[float | None] = mapped_column(Float)  # price x closing no-vig chance - 1
    settled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Parlay(LiveBase):
    """The day's parlay of strong picks from different games, tracked apart from the singles."""

    __tablename__ = "parlays"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    us_date: Mapped[date] = mapped_column(Date, unique=True)
    legs: Mapped[str] = mapped_column(Text)  # JSON list of pick IDs
    price: Mapped[float] = mapped_column(Float)
    chance: Mapped[float] = mapped_column(Float)
    edge: Mapped[float] = mapped_column(Float)
    stake: Mapped[int] = mapped_column(Integer)
    made_at: Mapped[datetime] = mapped_column(UTCDateTime)
    outcome: Mapped[str | None] = mapped_column(String(4))
    profit: Mapped[float | None] = mapped_column(Float)
    settled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    note: Mapped[str | None] = mapped_column(Text)


class PickUpdate(LiveBase):
    """A change to a pick after 3 PM: a new starter, a postponement or my book's price. Filled by update."""

    __tablename__ = "pick_updates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pick_id: Mapped[int] = mapped_column(ForeignKey("picks.id"), index=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    reason: Mapped[str] = mapped_column(String(12))  # starter, postponed, cancelled or price
    state: Mapped[str] = mapped_column(String(10))  # the pick's state after it
    detail: Mapped[str] = mapped_column(Text)  # what changed, in plain words
    chance: Mapped[float | None] = mapped_column(Float)
    edge: Mapped[float | None] = mapped_column(Float)


class BookPrice(LiveBase):
    """A price I typed in from my book for a pick or price check, kept to measure its CLV (go-live bar 4b)."""

    __tablename__ = "book_prices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pick_id: Mapped[int] = mapped_column(ForeignKey("picks.id"), index=True)
    us_date: Mapped[date] = mapped_column(Date, index=True)
    game_id: Mapped[str] = mapped_column(String(12))
    market: Mapped[str] = mapped_column(String(10))
    side: Mapped[str] = mapped_column(String(5))
    price: Mapped[float] = mapped_column(Float)
    logged_at: Mapped[datetime] = mapped_column(UTCDateTime)
    edge: Mapped[float] = mapped_column(Float)  # the edge at this price when it was typed in
    promoted: Mapped[bool] = mapped_column(Boolean, default=False)  # it made a price check a strong pick
    close_chance: Mapped[float | None] = mapped_column(Float)
    clv: Mapped[float | None] = mapped_column(Float)  # price x closing no-vig chance - 1


class Bet(LiveBase):
    """What I did with a pick or price check: placed a bet at my price and stake, or skipped it.

    Filled by /placed and /skip (or python manage.py placed and skip). Nothing here places a bet
    anywhere: it's my own record. Several bets on one pick are allowed; a skip can't follow a bet.
    """

    __tablename__ = "bets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pick_id: Mapped[int] = mapped_column(ForeignKey("picks.id"), index=True)
    us_date: Mapped[date] = mapped_column(Date, index=True)
    action: Mapped[str] = mapped_column(String(7))  # placed or skipped
    price: Mapped[float | None] = mapped_column(Float)  # my book's decimal odds, for a placed bet
    stake: Mapped[int | None] = mapped_column(Integer)  # PHP, for a placed bet
    reason: Mapped[str | None] = mapped_column(Text)  # why I skipped it
    warnings: Mapped[str | None] = mapped_column(Text)  # JSON list: the warnings it got when logged
    logged_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Note(LiveBase):
    """A note I wrote on a pick or price check with /note (or python manage.py note)."""

    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pick_id: Mapped[int] = mapped_column(ForeignKey("picks.id"), index=True)
    us_date: Mapped[date] = mapped_column(Date, index=True)
    text: Mapped[str] = mapped_column(Text)
    logged_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Snapshot(LiveBase):
    """Exactly what a pick, price check or lean was made from: its features, odds and model version."""

    __tablename__ = "snapshots"
    __table_args__ = (UniqueConstraint("us_date", "game_id", "market"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    us_date: Mapped[date] = mapped_column(Date, index=True)
    game_id: Mapped[str] = mapped_column(String(12))
    market: Mapped[str] = mapped_column(String(10))
    model_version: Mapped[str] = mapped_column(String(30))
    feature_version: Mapped[str] = mapped_column(String(20))
    made_at: Mapped[datetime] = mapped_column(UTCDateTime)
    features: Mapped[str] = mapped_column(Text)  # JSON: every feature the model was given
    odds: Mapped[str] = mapped_column(Text)  # JSON: the 3 PM quote it was priced from
    detail: Mapped[str] = mapped_column(Text)  # JSON: starters, weather, chances and blend weights


class RiskEvent(LiveBase):
    """Something I did to the stop rules: restarted after stop 1, finished the self-review, paused or resumed."""

    __tablename__ = "risk_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    kind: Mapped[str] = mapped_column(String(12))  # restart, review_done, pause or resume
    note: Mapped[str | None] = mapped_column(Text)


class ClosingWave(LiveBase):
    """One of a day's closing-odds waves: when its snapshot is due, its games, and whether it was taken."""

    __tablename__ = "closing_waves"
    __table_args__ = (UniqueConstraint("us_date", "number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    us_date: Mapped[date] = mapped_column(Date, index=True)
    number: Mapped[int] = mapped_column(Integer)  # 1 to 4, in start-time order
    due_at: Mapped[datetime] = mapped_column(UTCDateTime)  # 5 minutes before its first game
    first_pitch_utc: Mapped[datetime] = mapped_column(UTCDateTime)
    last_pitch_utc: Mapped[datetime] = mapped_column(UTCDateTime)
    games: Mapped[str] = mapped_column(Text)  # JSON list of game IDs
    status: Mapped[str] = mapped_column(String(8))  # planned, taken, skipped (the budget said no) or failed
    call_id: Mapped[int | None] = mapped_column(ForeignKey("odds_calls.id"))
    done_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    note: Mapped[str | None] = mapped_column(Text)


class Message(LiveBase):
    """A Telegram message a job made, and whether it went out: each is sent once, and a failed send is retried.

    Filled by src/bot/outbox.py. The key names what the message is about, like "daily:2027-04-01", so a
    repeat run never sends the same message twice.
    """

    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(60), unique=True)
    kind: Mapped[str] = mapped_column(String(12))  # daily, update, cancel, results, weekly or alert
    us_date: Mapped[date | None] = mapped_column(Date, index=True)
    text: Mapped[str] = mapped_column(Text)
    made_at: Mapped[datetime] = mapped_column(UTCDateTime)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)  # empty until Telegram took it
    error: Mapped[str | None] = mapped_column(Text)  # why the last try failed


class Alert(LiveBase):
    """A one-time alert, like "the daily job hasn't run by 3:30 PM", so it's sent once a day, not every hour."""

    __tablename__ = "alerts"
    __table_args__ = (UniqueConstraint("kind", "us_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    us_date: Mapped[date] = mapped_column(Date)
    sent_at: Mapped[datetime] = mapped_column(UTCDateTime)
    text: Mapped[str] = mapped_column(Text)
