"""The two SQLite databases, through SQLAlchemy.

data/mlb.db holds history: past seasons' games, players and odds (filled from Phase 1).
data/live.db holds this season: games, picks, leans, bets, odds and job runs. It stays
small (under paths.live_db_max_mb) so it can move to the cloud in version 2.

Times are stored in UTC. A UTCDateTime column refuses a time without a time zone, so a
local time can never sneak in by mistake.
"""

from __future__ import annotations

import socket
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Date, DateTime, Engine, Float, Integer, String, Text, UniqueConstraint, create_engine, event
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.types import TypeDecorator

from src.config import Config
from src.timeutil import UTC, now_utc

MESSAGE_LIMIT = 2000  # job_runs.message keeps at most this many characters


class UTCDateTime(TypeDecorator[datetime]):
    """A date and time stored in UTC. Only time-zone-aware values go in."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Store times with a time zone, like src.timeutil.now_utc(), never a bare local time.")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        return None if value is None else value.replace(tzinfo=UTC)


class HistoryBase(DeclarativeBase):
    """Tables in data/mlb.db. Phase 1 adds games, players, ballparks and more."""


class LiveBase(DeclarativeBase):
    """Tables in data/live.db: this season's games, picks, leans, bets, odds and job runs."""


class JobRun(LiveBase):
    """One run of a command or scheduled job: what ran, when, where and how it went."""

    __tablename__ = "job_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job: Mapped[str] = mapped_column(String(40), index=True)  # like "daily" or "hello"
    for_date: Mapped[date | None] = mapped_column(Date, index=True)  # the US date it worked on, if any
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)  # when it started, UTC
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)  # when it ended, UTC; empty while running
    status: Mapped[str] = mapped_column(String(10))  # running, ok or failed
    message: Mapped[str | None] = mapped_column(Text)  # a one-line summary, or the error
    host: Mapped[str | None] = mapped_column(String(80))  # the computer that ran it

    def __repr__(self) -> str:
        return f"JobRun({self.job} {self.status} at {self.started_at:%Y-%m-%d %H:%M} UTC)"


class Incident(LiveBase):
    """A data source that broke or sent strange data: picks that need it stay off until it's fixed.

    The health check opens one when a source fails and closes it when the source works
    again. The go-live gate counts them: no incidents in the last 2 weeks (criterion 4d).
    """

    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(20), index=True)  # like mlb, weather or odds
    severity: Mapped[str] = mapped_column(String(4))  # fail (picks off) or warn (an alert only)
    blocks: Mapped[str | None] = mapped_column(String(40))  # the markets it turns off, like "moneyline,total"
    opened_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)  # empty while it's still broken
    detail: Mapped[str] = mapped_column(Text)  # what broke, in plain words

    def __repr__(self) -> str:
        state = "open" if self.closed_at is None else "closed"
        return f"Incident({self.source} {self.severity}, {state}, opened {self.opened_at:%Y-%m-%d %H:%M} UTC)"


class ModelPrediction(LiveBase):
    """A model's chance for one game, as it was made: the record that judges a model later.

    The daily job (Phase 6) logs each game's 3 PM prediction here. After the paper test, a
    challenger model must beat these logged chances on the latest 1,000 finished games
    before it may replace the live model (the Brief).
    """

    __tablename__ = "predictions"
    __table_args__ = (UniqueConstraint("game_id", "market", "model_version", "kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    game_id: Mapped[str] = mapped_column(String(12), index=True)
    us_date: Mapped[date] = mapped_column(Date, index=True)
    market: Mapped[str] = mapped_column(String(10))  # moneyline (totals later)
    model_version: Mapped[str] = mapped_column(String(30), index=True)
    home_chance: Mapped[float] = mapped_column(Float)  # the home team's chance (totals: the over's)
    kind: Mapped[str] = mapped_column(String(8))  # 3pm (the daily run) or replay (a --date rerun)
    made_at: Mapped[datetime] = mapped_column(UTCDateTime)
    reasons: Mapped[str | None] = mapped_column(Text)  # JSON: {"home": [...], "away": [...]}


class ShadowLean(LiveBase):
    """A shadow lean: the side the model likes at least 1 point more than the market does at 3 PM.

    Never sent as a pick. The daily job (Phase 6) logs each game's lean at 3 PM, and the results
    job adds the closing no-vig chance and the CLV (closing minus 3 PM), which feed go-live bar (a).
    Backtests never write here, so replays can't mix with the paper test.
    """

    __tablename__ = "leans"
    __table_args__ = (UniqueConstraint("game_id", "market"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    game_id: Mapped[str] = mapped_column(String(12), index=True)
    us_date: Mapped[date] = mapped_column(Date, index=True)
    market: Mapped[str] = mapped_column(String(10))  # moneyline (totals later)
    side: Mapped[str] = mapped_column(String(5))  # home or away (over or under)
    model_version: Mapped[str] = mapped_column(String(30))
    model_chance: Mapped[float] = mapped_column(Float)  # the model's chance for this side
    market_3pm: Mapped[float] = mapped_column(Float)  # the market's no-vig chance for this side at 3 PM
    market_close: Mapped[float | None] = mapped_column(Float)  # the same at the close, once known
    clv: Mapped[float | None] = mapped_column(Float)  # market_close - market_3pm
    made_at: Mapped[datetime] = mapped_column(UTCDateTime)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


def _sqlite_settings(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")  # keep links between tables honest
    cursor.execute("PRAGMA busy_timeout = 10000")  # wait up to 10 s if another job is writing
    cursor.close()


def make_engine(path: Path) -> Engine:
    """Open (or create) one SQLite database file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(URL.create("sqlite", database=str(path)))  # URL.create copes with spaces in paths
    event.listen(engine, "connect", _sqlite_settings)
    return engine


@dataclass(frozen=True)
class Databases:
    """The two open databases."""

    history: Engine
    live: Engine
    history_path: Path
    live_path: Path

    def dispose(self) -> None:
        """Close every connection, so the files can be copied or deleted."""
        self.history.dispose()
        self.live.dispose()


def open_databases(config: Config, replay: bool = False) -> Databases:
    """Open both databases, creating the files and any missing tables. Safe to run any time.

    replay=True opens data/replay.db (setting paths.replay_db) in place of live.db, for a
    `--date` replay of a past day: it has the same tables, so the jobs work the same way, and
    the paper test's numbers in live.db are never touched.
    """
    paths = config.settings.paths
    history_path = config.path(paths.history_db)
    live_path = config.path(paths.replay_db if replay else paths.live_db)
    history = make_engine(history_path)
    live = make_engine(live_path)
    import src.data.tables
    import src.pipeline.tables  # noqa: F401  (registers Phase 6's live tables)

    HistoryBase.metadata.create_all(history)  # adds missing tables, never changes existing ones
    LiveBase.metadata.create_all(live)
    return Databases(history, live, history_path, live_path)


def size_mb(path: Path) -> float:
    """A database file's size in megabytes, or 0 if it doesn't exist yet."""
    path = Path(path)
    return path.stat().st_size / 1_000_000 if path.exists() else 0.0


@dataclass
class RunNote:
    """Handed to the code inside job_run(); set .message to a one-line summary."""

    id: int
    message: str | None = None


def _finish(engine: Engine, run_id: int, status: str, message: str | None) -> None:
    with Session(engine) as session:
        run = session.get(JobRun, run_id)
        if run is not None:
            run.status = status
            run.ended_at = now_utc()
            run.message = message[:MESSAGE_LIMIT] if message else None
            session.commit()


@contextmanager
def job_run(
    engine: Engine,
    job: str,
    for_date: date | None = None,
    redact: Callable[[str], str] | None = None,
) -> Iterator[RunNote]:
    """Record a job in job_runs: 'running' at the start, then 'ok' or 'failed' with the reason.

        with job_run(dbs.live, "hello") as run:
            ...do the work...
            run.message = "Sent the hello message"
    """
    with Session(engine) as session:
        row = JobRun(job=job, for_date=for_date, started_at=now_utc(), status="running", host=socket.gethostname()[:80])
        session.add(row)
        session.commit()
        note = RunNote(row.id)
    try:
        yield note
    except BaseException as err:  # also record Ctrl+C, then let it stop the program
        text = "Stopped by hand (Ctrl+C)" if isinstance(err, KeyboardInterrupt) else f"{type(err).__name__}: {err}"
        _finish(engine, note.id, "failed", redact(text) if redact else text)
        raise
    _finish(engine, note.id, "ok", redact(note.message) if (redact and note.message) else note.message)
