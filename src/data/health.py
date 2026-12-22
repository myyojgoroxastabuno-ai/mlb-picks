"""python manage.py health: is every data source answering, fresh and sane?

For each source the check asks three things: does it answer, is its data fresh, and do
the values look normal (no negative runs, odds between 1.01 and 50, weather a person
could stand in). A failure sends me a plain Telegram alert (what broke, what it means,
what to do) and opens an incident, which turns off the picks that need that source until
a later health check finds it working again; then a second message says it's fixed.

The daily job (Phase 6) runs these checks before it makes picks and asks picks_blocked()
which markets are off. The go-live gate counts incidents (no incidents in the last 2 weeks).

Severity: "fail" turns picks off for the markets the source feeds; "warn" only alerts,
like when The Odds API's credits are running low.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.config import Config, ConfigError
from src.data.fetch import Fetcher, FetchError
from src.data.mlb_api import MlbApi
from src.data.odds_history import odd_prices
from src.data.tables import Game, Linescore, Player, Venue, Weather
from src.db import Incident, size_mb
from src.logs import get_logger
from src.timeutil import now_utc

OK, WARN, FAIL = "ok", "warn", "fail"
ALL_MARKETS = ("moneyline", "total")
WEATHER_RANGES = {  # values a real forecast can have; anything outside is broken data
    "temperature_c": (-30.0, 55.0), "humidity_pct": (0.0, 100.0), "wind_kmh": (0.0, 200.0), "precip_mm": (0.0, 300.0),
}

log = get_logger("health")


@dataclass(frozen=True)
class Source:
    """A data source: its name, what a breakdown means for picks, and what to do about it."""

    key: str
    name: str
    blocks: tuple[str, ...]  # the markets whose picks stop while it's broken
    meaning: str
    fix: str


SOURCES = {
    s.key: s for s in (
        Source("mlb", "MLB Stats API", ALL_MARKETS,
               "no schedule, probable starters or results, so no picks until it's fixed",
               "Check the laptop's internet. If mlb.com works but this keeps failing, MLB may have changed its "
               "data: show Claude the message, then run python manage.py health again."),
        Source("weather", "Open-Meteo forecast", ("total",),
               "no weather forecast, so no totals picks until it's fixed (moneyline picks carry on)",
               "Check the internet and open-meteo.com. If it's down, wait an hour and run python manage.py health."),
        Source("odds", "The Odds API", ALL_MARKETS,
               "no reference odds, so no picks until it's fixed",
               "Check odds_api.key in config/secrets.toml and your plan's credits at the-odds-api.com, then run "
               "python manage.py health."),
        Source("history", "History database", ALL_MARKETS,
               "the model's inputs may be wrong, so no picks until it's fixed",
               "Run python manage.py backfill (and backfill-extra), then python manage.py health. If it says the "
               "same, show Claude the message."),
        Source("live", "Live database", (),
               "the live database is getting too big to move to the cloud later",
               "Show Claude the message; old odds snapshots can be archived."),
        Source("telegram", "Telegram", (),
               "picks and alerts can't reach your phone",
               "Run python manage.py doctor and follow its Telegram line."),
    )
}


@dataclass(frozen=True)
class SourceCheck:
    """The result of checking one source."""

    source: str  # a key of SOURCES
    status: str  # ok, warn or fail
    detail: str  # what was checked, or what broke
    meaning: str | None = None  # what it means for picks, when it isn't the source's usual meaning
    fix: str | None = None  # what to do, when it isn't the source's usual fix

    @property
    def name(self) -> str:
        return SOURCES[self.source].name


# ---------------------------------------------------------------- the checks


def check_mlb(api: MlbApi, day: date, late_allowed: int) -> SourceCheck:
    """Yesterday's and today's schedule: it answers, yesterday's games are finished, no negative runs."""
    try:
        games = api.schedule(day - timedelta(days=1), day, "health/schedule.json", max_age_hours=0)
    except FetchError as err:
        return SourceCheck("mlb", FAIL, f"it didn't answer: {err}")
    negative = [g.game_pk for g in games if any(s is not None and s < 0 for s in (g.away_score, g.home_score))]
    if negative:
        return SourceCheck("mlb", FAIL, f"negative runs in games {', '.join(map(str, negative[:5]))}")
    no_score = [g.game_pk for g in games if g.state == "final" and (g.away_score is None or g.home_score is None)]
    if no_score:
        return SourceCheck("mlb", FAIL, f"finished games without a score: {', '.join(map(str, no_score[:5]))}")
    late = [g.game_pk for g in games if g.us_date < day and g.state in ("scheduled", "live")]
    if len(late) > late_allowed:
        return SourceCheck("mlb", FAIL, f"{len(late)} of yesterday's games still aren't final, so its results look "
                                        "stale")
    today = sum(g.us_date == day for g in games)
    return SourceCheck("mlb", OK, f"answers; {today} games on {day:%b %d}" if today else "answers; no games today")


WEATHER_CHECKED = {  # Open-Meteo's day-1 variable -> (our name, plain words)
    "temperature_2m_previous_day1": ("temperature_c", "temperature"),
    "relative_humidity_2m_previous_day1": ("humidity_pct", "humidity"),
    "wind_speed_10m_previous_day1": ("wind_kmh", "wind speed"),
    "precipitation_previous_day1": ("precip_mm", "rain"),
}


def check_weather(fetcher: Fetcher, url: str, latitude: float, longitude: float, day: date) -> SourceCheck:
    """Today's day-ahead forecast at one ballpark: it answers, and every value is one a real forecast can have.

    It asks the Previous Runs API for the same day-1 values the history uses, which is what
    the daily job reads for today's games, so training and live picks see forecasts made the
    same time ahead.
    """
    params = {"latitude": f"{latitude:.4f}", "longitude": f"{longitude:.4f}", "timezone": "GMT",
              "hourly": ",".join(WEATHER_CHECKED), "start_date": day.isoformat(), "end_date": day.isoformat()}
    try:
        data = fetcher.get_json(url, "health/forecast.json", params, max_age_hours=0)
    except FetchError as err:
        return SourceCheck("weather", FAIL, f"it didn't answer: {err}")
    hourly = data.get("hourly") if isinstance(data, dict) else None
    if not isinstance(hourly, dict) or not hourly.get("time"):
        return SourceCheck("weather", FAIL, "its reply has no hourly forecast")
    for theirs, (ours, words) in WEATHER_CHECKED.items():
        values = hourly.get(theirs) or []
        low, high = WEATHER_RANGES[ours]
        known = [v for v in values if isinstance(v, (int, float))]
        if len(known) < len(hourly["time"]) // 2:
            return SourceCheck("weather", FAIL, f"most of today's {words} values are missing")
        strange = [v for v in known if not low <= v <= high]
        if strange:
            return SourceCheck("weather", FAIL, f"its {words} values are impossible, like {strange[0]}")
    return SourceCheck("weather", OK, f"answers; {len(hourly['time'])} hours of today's forecast look normal")


LOW_CREDITS_MEANING = "closing prices for picks and leans come first; other closing waves may be skipped"
LOW_CREDITS_FIX = "nothing if the month ends within a few days. Otherwise check your plan at the-odds-api.com."


def check_odds(config: Config, fetcher: Fetcher, low_credits: int, budget: Any = None) -> SourceCheck:
    """The Odds API's free list of sports: the key works, and how many credits are left this month, from the
    plan and from our own monthly budget (budget: src/data/odds_live.py's Budget, or None), whichever is less."""
    from src.data.odds_api import OddsApi, OddsApiError

    try:
        api = OddsApi.from_config(config, fetcher)
        api.sports()
    except ConfigError as err:
        return SourceCheck("odds", FAIL, str(err))
    except (FetchError, OddsApiError) as err:
        return SourceCheck("odds", FAIL, f"it didn't answer: {err}")
    left = api.counter.remaining
    detail = f"{left} credits left this month" if left is not None else ""
    if budget is not None and (left is None or budget.left < left):
        left = max(budget.left, 0)
        detail = f"{left} credits left in this month's budget of {budget.monthly}"
    if left is not None and left < low_credits:
        return SourceCheck("odds", WARN, f"{detail} (warning below {low_credits})", LOW_CREDITS_MEANING,
                           LOW_CREDITS_FIX)
    return SourceCheck("odds", OK, "answers" + (f"; {detail}" if detail else ""))


TEMPORARY_ID_SHARE = 0.05  # a few new players the register doesn't know yet are normal; more means it wasn't read


def check_history(engine: Engine, last_season: int) -> SourceCheck:
    """The stored history: games up to the newest season, no negative runs, sane odds and weather."""
    with Session(engine) as session:
        games, newest = session.execute(select(func.count(), func.max(Game.season))).one()
        if not games:
            return SourceCheck("history", FAIL, "no games stored yet (run python manage.py backfill)")
        if newest < last_season:
            return SourceCheck("history", FAIL, f"the newest stored season is {newest}, not {last_season}")
        negative = session.scalar(select(func.count()).select_from(Game).where(
            (Game.away_runs < 0) | (Game.home_runs < 0))) or 0
        negative += session.scalar(select(func.count()).select_from(Linescore).where(Linescore.runs < 0)) or 0
        if negative:
            return SourceCheck("history", FAIL, f"{negative} stored rows have negative runs")
        odd = odd_prices(session)
        if odd:
            return SourceCheck("history", FAIL, f"{len(odd)} stored odds are outside 1.01 to 50, like {odd[0]}")
        for name, (low, high) in WEATHER_RANGES.items():
            column = getattr(Weather, name)
            strange = session.scalar(select(func.count()).select_from(Weather).where(
                column.is_not(None), (column < low) | (column > high))) or 0
            if strange:
                return SourceCheck("history", FAIL, f"{strange} weather rows have impossible {name} values")
        players = session.scalar(select(func.count()).select_from(Player)) or 0
        temporary = session.scalar(select(func.count()).select_from(Player).where(Player.player_id < 0)) or 0
        if players and temporary > TEMPORARY_ID_SHARE * players:
            # MLB's box scores and probable starters use MLB IDs: with Retrosheet's players on temporary
            # IDs, today's starters can't find their history and every starter feature would be blank.
            return SourceCheck("history", FAIL, f"{temporary:,} of {players:,} players have a temporary ID, so the "
                               "Chadwick register's MLB IDs aren't linked (run python manage.py backfill --redo)")
    return SourceCheck("history", OK, f"{games:,} games up to {newest}; runs, odds and weather look normal")


def check_live(path: Any, max_mb: float) -> SourceCheck:
    """The live database stays small enough to move to the cloud later."""
    size = size_mb(path)
    if size > max_mb:
        return SourceCheck("live", WARN, f"{size:.1f} MB, over the {max_mb:g} MB limit")
    if size > 0.8 * max_mb:
        return SourceCheck("live", WARN, f"{size:.1f} MB, close to the {max_mb:g} MB limit")
    return SourceCheck("live", OK, f"{size:.1f} MB of {max_mb:g} MB")


def check_telegram(config: Config, transport: Any = None) -> SourceCheck:
    """The bot token works (a free call that sends nothing)."""
    from src.bot.send import Telegram, TelegramError

    try:
        Telegram.from_config(config, transport).get_me()
    except (ConfigError, TelegramError) as err:
        return SourceCheck("telegram", FAIL, str(err))
    return SourceCheck("telegram", OK, "the bot answers")


def a_ballpark(engine: Engine) -> tuple[float, float]:
    """Somewhere to ask for today's forecast: the first ballpark with a location, else Fenway Park."""
    with Session(engine) as session:
        row = session.execute(select(Venue.latitude, Venue.longitude).where(
            Venue.latitude.is_not(None), Venue.longitude.is_not(None)).order_by(Venue.venue_id).limit(1)).first()
    return (row[0], row[1]) if row else (42.3467, -71.0972)


Checks = Sequence[tuple[str, Callable[[], SourceCheck]]]  # (source key, the check) pairs


def odds_budget(live: Engine | None, settings: Any) -> Any:
    """This month's odds budget from live.db (src/data/odds_live.py), or None without the database."""
    if live is None:
        return None
    from src.data.odds_live import load_budget

    with Session(live) as session:
        return load_budget(session, settings, now_utc().date())


def default_checks(config: Config, history: Engine, live_path: Any, day: date, transport: Any = None,
                   telegram_transport: Any = None, live: Engine | None = None) -> Checks:
    """Every check, ready to run, in the order the report shows them. With live.db's engine, the odds check
    also counts this month's own odds budget."""
    settings = config.settings
    fetcher = Fetcher.from_config(config, transport)
    latitude, longitude = a_ballpark(history)
    return [
        ("mlb", lambda: check_mlb(MlbApi(fetcher, settings.sources.mlb_api_url), day,
                                  settings.health.late_games_allowed)),
        ("weather", lambda: check_weather(fetcher, settings.sources.open_meteo_previous_runs_url, latitude,
                                          longitude, day)),
        ("odds", lambda: check_odds(config, fetcher, settings.health.low_odds_credits, odds_budget(live, settings))),
        ("history", lambda: check_history(history, settings.history.last_season)),
        ("live", lambda: check_live(live_path, settings.paths.live_db_max_mb)),
        ("telegram", lambda: check_telegram(config, telegram_transport)),
    ]


# ---------------------------------------------------------------- incidents and alerts


def alert_text(check: SourceCheck) -> str:
    """The Telegram alert for a broken source: what broke, what it means, what to do."""
    source = SOURCES[check.source]
    heading = "PS5 warning" if check.status == WARN else "PS5 alert"
    lines = [f"⚠️ {heading}: {source.name} needs a look", f"What broke: {check.detail.rstrip('.')}.",
             f"What it means: {check.meaning or source.meaning}.", f"What to do: {check.fix or source.fix}"]
    if check.status == FAIL and source.blocks:
        markets = " and ".join("moneyline" if m == "moneyline" else "totals" for m in source.blocks)
        lines.append(f"{markets.capitalize()} picks are off until a health check finds it working.")
    return "\n".join(lines)


def fixed_text(source_key: str, was_blocking: bool, still_broken: Sequence[str], was_warning: bool = False) -> str:
    """The message once a source works again (or, after a warning, looks normal again)."""
    name = SOURCES[source_key].name
    words = "looks normal again" if was_warning else "works again"
    if still_broken:
        return f"✅ PS5: {name} {words}. Still broken: {', '.join(still_broken)}."
    return f"✅ PS5: {name} {words}." + (" Picks are back on." if was_blocking else "")


@dataclass
class HealthRun:
    """What one health run found and did."""

    checks: list[SourceCheck] = field(default_factory=list)
    opened: list[str] = field(default_factory=list)  # sources that broke this run
    closed: list[str] = field(default_factory=list)  # sources fixed this run
    sent: list[str] = field(default_factory=list)  # messages that went to Telegram
    unsent: list[str] = field(default_factory=list)  # messages Telegram couldn't take
    queued: bool = False  # the unsent messages wait in the outbox, which tries them again

    @property
    def failed(self) -> bool:
        return any(c.status == FAIL for c in self.checks)

    def summary(self) -> str:
        bad = [c.name for c in self.checks if c.status != OK]
        return "all sources OK" if not bad else f"needs a look: {', '.join(bad)}"


def open_incidents(session: Session) -> list[Incident]:
    return list(session.scalars(select(Incident).where(Incident.closed_at.is_(None)).order_by(Incident.opened_at)))


def picks_blocked(session: Session, market: str) -> list[Incident]:
    """The open incidents that turn off picks for this market (moneyline or total). Empty means picks may go."""
    return [i for i in open_incidents(session)
            if i.severity == FAIL and market in (i.blocks or "").split(",")]


def record(live: Engine, checks: Iterable[SourceCheck], send: Callable[[str], Any] | None,
           now: datetime | None = None) -> HealthRun:
    """Open an incident (and alert) for each newly broken source; close it (and say so) once it works."""
    now = now or now_utc()
    run = HealthRun(list(checks))
    with Session(live) as session, session.begin():
        current = {i.source: i for i in open_incidents(session)}
        messages = []
        fixed: list[tuple[str, bool, bool]] = []
        for check in run.checks:
            incident = current.get(check.source)
            if check.status == OK:
                if incident is not None:
                    incident.closed_at = now
                    run.closed.append(check.source)
                    fixed.append((check.source, incident.severity == FAIL and bool(incident.blocks),
                                  incident.severity == WARN))
                continue
            if incident is not None and incident.severity != check.status:
                # A warning that became a failure (or the other way): close it and open the new one,
                # so picks stop (or start again) and the gate sees when the failure began.
                incident.closed_at = now
                incident = None
            if incident is None:
                source = SOURCES[check.source]
                session.add(Incident(source=check.source, severity=check.status, opened_at=now,
                                     blocks=",".join(source.blocks) if check.status == FAIL else None,
                                     detail=check.detail[:2000]))
                run.opened.append(check.source)
                messages.append(alert_text(check))
            else:
                incident.detail = check.detail[:2000]
        still = [SOURCES[c.source].name for c in run.checks if c.status == FAIL]
        messages += [fixed_text(key, blocking, still, warning) for key, blocking, warning in fixed]
    for text in messages:
        log.warning(text.replace("\n", " | "))
        if send is None:
            run.unsent.append(text)
            continue
        try:
            send(text)
            run.sent.append(text)
        except Exception as err:  # a broken Telegram mustn't hide the other problems
            log.error("Couldn't send the alert to Telegram: %s", err)
            run.unsent.append(text)
            run.queued = run.queued or bool(getattr(err, "queued", False))
    return run


def run_health(live: Engine, checks: Checks, send: Callable[[str], Any] | None = None,
               now: datetime | None = None) -> HealthRun:
    """Run the checks, record incidents and send alerts. send(text) delivers a message to my Telegram."""
    results = []
    for key, check in checks:
        try:
            results.append(check())
        except Exception as err:  # a check that crashes counts as that source failing, never as a pass
            log.exception("The %s health check crashed", key)
            results.append(SourceCheck(key, FAIL, f"the check itself crashed ({type(err).__name__}: {err})"))
    return record(live, results, send, now)


def render(run: HealthRun, now_text: str = "") -> str:
    """The report for the screen: one line per source."""
    labels = {OK: "OK  ", WARN: "WARN", FAIL: "FAIL"}
    width = max((len(c.name) for c in run.checks), default=10)
    lines = [f"Project PS5 health{' · ' + now_text if now_text else ''}", ""]
    lines += [f"  {labels[c.status]}  {c.name.ljust(width)}  {c.detail}" for c in run.checks]
    lines.append("")
    if run.failed:
        lines.append("Picks that need a broken source are off until it works again."
                     + (" Alerts went to Telegram." if run.sent else ""))
    else:
        lines.append("Every source answers and its data looks normal." if run.summary() == "all sources OK"
                     else "No source is broken, but something needs a look.")
    if run.unsent:
        lines.append(f"{len(run.unsent)} message(s) couldn't reach Telegram; they're in today's log."
                     + (" The next job tries again." if run.queued else ""))
    return "\n".join(lines)


def practice_alert() -> str:
    """A made-up alert, to check that alerts reach my phone (python manage.py health --test-alert)."""
    check = SourceCheck("odds", FAIL, "this is a practice alert; nothing is broken")
    return alert_text(check).replace("⚠️ PS5 alert", "⚠️ PS5 practice alert", 1)
