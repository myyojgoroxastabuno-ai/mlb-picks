"""Tests for src/timeutil.py: UTC, US Eastern and Manila time, US dates and the prediction moment."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from src.timeutil import (
    MANILA,
    US_EASTERN,
    UTC,
    format_manila,
    manila_today,
    parse_date,
    prediction_moment,
    slate_date,
    to_eastern,
    to_manila,
    to_utc,
    us_baseball_date,
)


def eastern(*args: int) -> datetime:
    return datetime(*args, tzinfo=US_EASTERN)


def test_march_daylight_saving_change():
    # US clocks moved forward on Sunday 14 March 2027. Manila never changes.
    before = eastern(2027, 3, 13, 13, 5)  # Saturday 1:05 PM, winter time (UTC-5)
    after = eastern(2027, 3, 15, 13, 5)  # Monday 1:05 PM, summer time (UTC-4)
    assert to_utc(before) == datetime(2027, 3, 13, 18, 5, tzinfo=UTC)
    assert to_utc(after) == datetime(2027, 3, 15, 17, 5, tzinfo=UTC)
    assert to_manila(before) == datetime(2027, 3, 14, 2, 5, tzinfo=MANILA)  # 13 hours ahead
    assert to_manila(after) == datetime(2027, 3, 16, 1, 5, tzinfo=MANILA)  # 12 hours ahead


def test_november_daylight_saving_change():
    # US clocks moved back on Sunday 1 November 2026.
    before = eastern(2026, 10, 31, 20, 8)  # 8:08 PM, summer time
    after = eastern(2026, 11, 2, 20, 8)  # 8:08 PM, winter time
    assert to_manila(before).replace(tzinfo=None) - before.replace(tzinfo=None) == timedelta(hours=12)
    assert to_manila(after).replace(tzinfo=None) - after.replace(tzinfo=None) == timedelta(hours=13)
    assert to_utc(after) == datetime(2026, 11, 3, 1, 8, tzinfo=UTC)


def test_round_trip_between_all_three_zones():
    moment = datetime(2027, 7, 4, 23, 10, tzinfo=UTC)
    assert to_utc(to_eastern(moment)) == moment
    assert to_utc(to_manila(moment)) == moment
    assert to_eastern(moment).hour == 19  # 7:10 PM in New York
    assert to_manila(moment).hour == 7  # 7:10 AM the next morning in Manila


def test_times_without_a_zone_are_refused():
    with pytest.raises(ValueError, match="has no time zone"):
        to_manila(datetime(2027, 4, 1, 19, 10))


def test_us_baseball_date_is_the_ballpark_date_not_manila():
    # A 7:10 PM game in New York on 1 April starts at 7:10 AM on 2 April in Manila.
    first_pitch = eastern(2027, 4, 1, 19, 10)
    assert to_manila(first_pitch).date() == date(2027, 4, 2)
    assert us_baseball_date(first_pitch) == date(2027, 4, 1)


def test_late_west_coast_game_keeps_its_us_date():
    first_pitch = datetime(2027, 4, 1, 22, 10, tzinfo=US_EASTERN).astimezone(UTC)  # 7:10 PM in Los Angeles
    assert us_baseball_date(first_pitch, "America/Los_Angeles") == date(2027, 4, 1)
    assert us_baseball_date(first_pitch) == date(2027, 4, 1)


def test_game_abroad_uses_the_ballpark_zone():
    # Tokyo Series style: 7:10 PM in Tokyo is still the morning of the same date in New York.
    first_pitch = datetime(2025, 3, 18, 10, 10, tzinfo=UTC)
    assert us_baseball_date(first_pitch, "Asia/Tokyo") == date(2025, 3, 18)


def test_prediction_moment_is_0700_utc_for_every_us_date():
    day = date(2026, 1, 1)
    while day <= date(2027, 12, 31):  # two full years, both daylight saving changes each year
        moment = prediction_moment(day)
        assert moment == datetime(day.year, day.month, day.day, 7, 0, tzinfo=UTC)
        assert to_manila(moment).date() == day and to_manila(moment).hour == 15  # 3 PM Manila
        assert to_eastern(moment).hour in (2, 3)  # 3 AM US Eastern in season, 2 AM in winter
        day += timedelta(days=1)


def test_prediction_moment_is_3_am_eastern_during_the_season():
    assert to_eastern(prediction_moment(date(2027, 4, 1))).hour == 3
    assert to_eastern(prediction_moment(date(2027, 1, 15))).hour == 2


def test_prediction_moment_comes_before_every_normal_first_pitch():
    earliest_normal_start = eastern(2027, 4, 1, 11, 5)  # an 11:05 AM game, the earliest in a normal US slate
    assert prediction_moment(date(2027, 4, 1)) < earliest_normal_start


def test_prediction_moment_needs_a_date_not_a_datetime():
    with pytest.raises(TypeError):
        prediction_moment(datetime(2027, 4, 1, 7, 0, tzinfo=UTC))


def test_slate_date_switches_at_3_pm_manila():
    assert slate_date(datetime(2027, 4, 1, 15, 0, tzinfo=MANILA)) == date(2027, 4, 1)
    assert slate_date(datetime(2027, 4, 2, 9, 30, tzinfo=MANILA)) == date(2027, 4, 1)  # games still going
    assert slate_date(datetime(2027, 4, 2, 14, 59, tzinfo=MANILA)) == date(2027, 4, 1)
    assert slate_date(datetime(2027, 4, 2, 15, 0, tzinfo=MANILA)) == date(2027, 4, 2)


def test_manila_today_crosses_midnight_before_utc():
    assert manila_today(datetime(2027, 4, 1, 16, 30, tzinfo=UTC)) == date(2027, 4, 2)


def test_parse_date_accepts_only_yyyy_mm_dd():
    assert parse_date("2026-07-04") == date(2026, 7, 4)
    assert parse_date(" 2026-07-04 ") == date(2026, 7, 4)
    for bad in ("07/04/2026", "2026-13-01", "yesterday", ""):
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            parse_date(bad)


def test_format_manila_has_no_leading_zero_on_any_computer():
    first_pitch = eastern(2027, 4, 15, 19, 10)
    assert format_manila(first_pitch) == "7:10 AM Fri 16 Apr"
    assert format_manila(first_pitch, with_day=False) == "7:10 AM"
    assert format_manila(datetime(2027, 4, 16, 4, 5, tzinfo=UTC)) == "12:05 PM Fri 16 Apr"
