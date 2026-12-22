"""Tests for src/betting/behaviour.py: each overbetting warning fires in a made-up scenario, and only then."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from src.betting.behaviour import Limits, MyBet, PickNow, day_label, last_settled, ordinal, overbetting_warnings

DAY = date(2025, 7, 2)  # a Wednesday
LIMITS = Limits(max_bets_per_day=3, daily_cap=640.0, cap_share=0.06, plan_stake=100)
PICK = PickNow(number=1, suggested=100)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def bet(pick_id: int, stake: int = 100, day: date = DAY, logged: str = "2025-07-02T08:00", **graded) -> MyBet:
    return MyBet(pick_id, day, f"Team {pick_id} to win", stake, at(logged), **graded)


def warn(new: MyBet, earlier=(), pick: PickNow = PICK, paused: str | None = None) -> list[str]:
    return overbetting_warnings(new, pick, list(earlier), LIMITS, paused)


def test_a_bet_as_suggested_gets_no_warning():
    assert warn(bet(1), [bet(2), bet(3, day=date(2025, 7, 1))]) == []


def test_a_stake_above_the_suggestion_warns():
    assert warn(bet(1, 300)) == ["Warning: the suggested stake is 100 PHP and you bet 300. A bigger stake doesn't add "
                                 "edge; it only makes the swings bigger."]
    assert "your bets on it now add up to 200" in warn(bet(1), [bet(1)])[0]  # a second bet on the same pick
    assert warn(bet(1, 100)) == [] and warn(bet(1, 90)) == []


def test_a_bet_the_plan_did_not_suggest_warns():
    check = PickNow(number=4, suggested=0, not_suggested="pick 4 is a price check, not a strong pick")
    assert warn(bet(4, 300), pick=check) == ["Warning: pick 4 is a price check, not a strong pick, so the plan didn't "
                                             "suggest this bet."]  # no stake warning: nothing was suggested


def test_a_fourth_pick_in_a_day_warns():
    three = [bet(1), bet(2), bet(3)]
    assert warn(bet(4), three) == ["Warning: this is your 4th bet for Wed 2 Jul. The plan allows at most 3 strong "
                                   "picks a day."]
    assert not any("4th" in w for w in warn(bet(3, 0), three))  # more on a pick already bet isn't a new bet
    assert warn(bet(4), [bet(1), bet(2), bet(3, day=date(2025, 7, 1))]) == []  # another day's bet doesn't count


def test_stakes_above_the_daily_cap_warn():
    assert warn(bet(2, 100), [bet(1, 540)]) == []  # exactly 640, the cap
    assert warn(bet(3, 60), [bet(1, 540), bet(2, 100)])[-1] == (
        "Warning: your stakes for Wed 2 Jul are now 700 PHP, above the daily cap of 640 PHP (6% of the bankroll).")


def test_betting_while_paused_warns():
    assert warn(bet(1), paused="5 losses in a row, self-review not done") == [
        "Warning: you logged a bet while picks are paused: 5 losses in a row, self-review not done."]


def test_raising_the_stake_right_after_a_loss_is_chasing():
    lost = bet(1, 100, day=date(2025, 7, 1), logged="2025-07-01T08:00", first_pitch=at("2025-07-01T23:05"),
               outcome="loss", settled_at=at("2025-07-02T06:00"))
    assert warn(bet(2, 100), [lost]) == []  # the same stake after a loss is fine
    chase = warn(bet(2, 200), [lost], pick=PickNow(number=2, suggested=200))
    assert chase == ["Warning: you raised your stake to 200 PHP right after a loss (Team 1 to win, 100 PHP). That's "
                     "chasing. The plan's stake stays 100 PHP."]


def test_chasing_looks_only_at_the_latest_bet_graded_before_this_one():
    lost = bet(1, 100, day=date(2025, 7, 1), logged="2025-07-01T08:00", first_pitch=at("2025-07-01T23:05"),
               outcome="loss", settled_at=at("2025-07-02T06:00"))
    won_later = bet(2, 100, day=date(2025, 7, 1), logged="2025-07-01T08:05", first_pitch=at("2025-07-02T02:10"),
                    outcome="win", settled_at=at("2025-07-02T06:00"))
    void_last = bet(3, 100, day=date(2025, 7, 1), logged="2025-07-01T08:10", first_pitch=at("2025-07-02T03:00"),
                    outcome="void", settled_at=at("2025-07-02T06:00"))
    not_yet = bet(4, 100, day=date(2025, 7, 1), logged="2025-07-01T08:15", first_pitch=at("2025-07-02T04:00"),
                  outcome="loss", settled_at=at("2025-07-02T09:00"))  # graded after the new bet was logged
    big = PickNow(number=5, suggested=300)
    assert last_settled([lost, won_later, void_last, not_yet], at("2025-07-02T08:00")) == won_later
    assert warn(bet(5, 300), [lost, won_later, void_last, not_yet], pick=big) == []
    assert "chasing" in warn(bet(5, 300), [lost, void_last, not_yet], pick=big)[0]


def test_several_warnings_come_in_a_fixed_order():
    earlier = [bet(1), bet(2), bet(3, 400)]
    lines = warn(bet(4, 200), earlier, pick=PickNow(4, 0, "pick 4 is a price check, not a strong pick"),
                 paused="you paused picks")
    assert [w.split(":")[1].split()[0] for w in lines] == ["pick", "this", "your", "you"]


@pytest.mark.parametrize(("n", "text"), [(1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (11, "11th"), (12, "12th"),
                                          (13, "13th"), (21, "21st"), (22, "22nd"), (101, "101st"), (111, "111th")])
def test_ordinals(n, text):
    assert ordinal(n) == text


def test_day_labels():
    assert day_label(DAY) == "Wed 2 Jul" and day_label(date(2026, 4, 14)) == "Tue 14 Apr"
