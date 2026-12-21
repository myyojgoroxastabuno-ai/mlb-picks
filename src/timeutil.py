"""Time helpers. We store times in UTC, think in US baseball dates and show Manila time.

Manila is UTC+8 all year. US Eastern is UTC-4 in summer (daylight saving time) and
UTC-5 in winter, so Manila is 12 hours ahead in summer and 13 hours ahead in winter.
A 7:10 PM game in New York starts at 7:10 AM the next day in Manila.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

US_EASTERN = ZoneInfo("America/New_York")
MANILA = ZoneInfo("Asia/Manila")

# The Prediction contract in AGENTS.md: every prediction is made as of 07:00 UTC on the
# game's US date (3:00 PM in Manila, 3:00 AM US Eastern in season). Training, backtests
# and live picks all depend on it, so it's a fixed rule here rather than a setting.
PREDICTION_TIME_UTC = time(7, 0)


def now_utc() -> datetime:
    """The current moment, in UTC."""
    return datetime.now(UTC)


def _require_aware(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(
            f"{moment!r} has no time zone, so it's unclear which clock it means. "
            "Attach one first, for example moment.replace(tzinfo=UTC)."
        )
    return moment


def to_utc(moment: datetime) -> datetime:
    """Convert a time-zone-aware moment to UTC, the zone we store."""
    return _require_aware(moment).astimezone(UTC)


def to_eastern(moment: datetime) -> datetime:
    """Convert a moment to US Eastern time (New York), daylight saving included."""
    return _require_aware(moment).astimezone(US_EASTERN)


def to_manila(moment: datetime) -> datetime:
    """Convert a moment to Manila time, the zone shown to me."""
    return _require_aware(moment).astimezone(MANILA)


def us_baseball_date(first_pitch: datetime, ballpark_tz: str | ZoneInfo | None = None) -> date:
    """The date a game belongs to: its calendar date where it's played.

    MLB files every game under the local date at the ballpark, even though Manila is
    usually on the next day by first pitch. Pass the ballpark's time zone when known
    (it matters for games abroad, such as in Tokyo); otherwise US Eastern is used, which
    gives the right date for every regular US start time.
    """
    zone = ZoneInfo(ballpark_tz) if isinstance(ballpark_tz, str) else ballpark_tz or US_EASTERN
    return _require_aware(first_pitch).astimezone(zone).date()


def prediction_moment(us_date: date) -> datetime:
    """When the predictions for a US date are made: 07:00 UTC that day (3 PM in Manila)."""
    if isinstance(us_date, datetime):
        raise TypeError("prediction_moment() takes a date, like date(2027, 4, 1), not a datetime.")
    return datetime.combine(us_date, PREDICTION_TIME_UTC, tzinfo=UTC)


def slate_date(moment: datetime | None = None) -> date:
    """The US date whose picks are current at a moment.

    A new slate starts at each prediction moment, so from 3 PM Manila on 1 April until
    2:59 PM on 2 April, the current slate is US date 1 April.
    """
    moment = to_utc(moment) if moment is not None else now_utc()
    return (moment - timedelta(hours=PREDICTION_TIME_UTC.hour, minutes=PREDICTION_TIME_UTC.minute)).date()


def manila_today(moment: datetime | None = None) -> date:
    """Today's date in Manila."""
    return to_manila(moment if moment is not None else now_utc()).date()


def parse_date(text: str) -> date:
    """Read a date typed as YYYY-MM-DD, as every --date option expects."""
    try:
        return date.fromisoformat(text.strip())
    except (AttributeError, ValueError):
        raise ValueError(f"'{text}' isn't a date in the form YYYY-MM-DD, like 2026-07-04.") from None


def format_manila(moment: datetime, with_day: bool = True) -> str:
    """A moment in Manila time for messages, like '7:10 AM Fri 16 Apr'."""
    local = to_manila(moment)
    clock = local.strftime("%I:%M %p").lstrip("0")  # %-I doesn't work on Windows
    return f"{clock} {local.strftime('%a')} {local.day} {local.strftime('%b')}" if with_day else clock
