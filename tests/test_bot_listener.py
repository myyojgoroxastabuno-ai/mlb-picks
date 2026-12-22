"""Tests for src/bot/listener.py. A fake stands in for Telegram, so no test ever messages anyone."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from src.bot.listener import FLUSH_EVERY, MAX_BACKOFF_SECONDS, POLL_SECONDS, Listener, OffsetStore
from src.bot.send import Telegram, TelegramConflictError, TelegramNetworkError

TOKEN = "123456789:FAKE-TOKEN-FOR-TESTS"
MINE = "987654321"
NOW = datetime(2027, 4, 1, 7, 5, tzinfo=UTC)  # 3:05 PM Manila


def update(number: int, text: str, chat: int | str = MINE, sent: datetime = NOW) -> dict[str, Any]:
    return {"update_id": number, "message": {"message_id": number, "date": int(sent.timestamp()),
                                             "chat": {"id": int(chat), "type": "private"}, "text": text}}


class FakeTelegram:
    """Answers getUpdates from a list of batches (or errors) and records every message sent."""

    def __init__(self, batches: list[Any] | None = None, refuse_sends: bool = False) -> None:
        self.batches = list(batches or [])
        self.polls: list[dict[str, Any]] = []
        self.sent: list[dict[str, Any]] = []
        self.refuse_sends = refuse_sends

    def __call__(self, method: str, token: str, payload: dict[str, Any]) -> dict[str, Any]:
        if method == "sendMessage":
            if self.refuse_sends:
                return {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}
            self.sent.append(payload)
            return {"ok": True, "result": {"message_id": len(self.sent)}}
        assert method == "getUpdates"
        self.polls.append(dict(payload))
        batch = self.batches.pop(0) if self.batches else []
        if isinstance(batch, Exception):
            raise batch
        if isinstance(batch, dict):  # an error reply from Telegram
            return batch
        return {"ok": True, "result": batch}


class Answers:
    """Stands in for src/bot/commands.answer: replies to my chat only, and records what it saw."""

    def __init__(self, fail_on: str | None = None, offsets: OffsetStore | None = None) -> None:
        self.seen: list[tuple[str, Any, datetime]] = []
        self.offsets_seen: list[int | None] = []
        self.fail_on = fail_on
        self.offsets = offsets

    def __call__(self, text: str, chat: Any, sent: datetime) -> str | None:
        self.seen.append((text, chat, sent))
        if self.offsets is not None:
            self.offsets_seen.append(self.offsets.load())
        if str(chat) != MINE:
            return None
        if text == self.fail_on:
            raise RuntimeError("database is locked")
        return f"reply to {text}"


class Clock:
    def __init__(self, at: datetime = NOW) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


def listener(tmp_path, fake: FakeTelegram, answers: Answers | None = None, flush=None, clock=None) -> Listener:
    bot = Telegram(TOKEN, MINE, transport=fake, sleep=lambda seconds: None)
    offsets = OffsetStore(tmp_path / "telegram_offset.txt")
    if answers is not None and answers.offsets is None:
        answers.offsets = offsets
    return Listener(bot, offsets, answers or Answers(offsets=offsets), flush, clock or Clock())


def test_answers_my_messages_and_ignores_other_chats(tmp_path):
    fake = FakeTelegram([[update(10, "/today"), update(11, "/stats", chat=555)]])
    answers = Answers()
    bot = listener(tmp_path, fake, answers)
    assert bot.poll() == 2
    assert [payload["text"] for payload in fake.sent] == ["reply to /today"]  # nothing goes to the stranger
    assert all(payload["chat_id"] == MINE for payload in fake.sent)
    assert (bot.handled, bot.ignored) == (1, 1)
    assert answers.seen[0] == ("/today", 987654321, NOW)  # the command counts as made when I sent it


def test_the_offset_is_saved_before_each_command_runs(tmp_path):
    fake = FakeTelegram([[update(10, "/placed 1 500"), update(11, "/today")], []])
    answers = Answers()
    bot = listener(tmp_path, fake, answers)
    bot.poll()
    assert answers.offsets_seen == [11, 12]  # a crash mid-command never logs the same bet twice
    bot.poll()
    assert fake.polls[0] == {"timeout": POLL_SECONDS, "allowed_updates": ["message"]}
    assert fake.polls[1] == {"timeout": POLL_SECONDS, "allowed_updates": ["message"], "offset": 12}


def test_a_restart_carries_on_from_the_saved_offset(tmp_path):
    store = OffsetStore(tmp_path / "telegram_offset.txt")
    assert store.load() is None
    store.save(42)
    assert OffsetStore(tmp_path / "telegram_offset.txt").load() == 42
    assert not (tmp_path / "telegram_offset.tmp").exists()  # written all at once
    store.path.write_text("garbage", encoding="utf-8")
    assert store.load() is None  # a broken file starts afresh rather than crashing


def test_a_late_answer_says_when_i_sent_it(tmp_path):
    sent = NOW - timedelta(hours=2)
    fake = FakeTelegram([[update(10, "/today", sent=sent), update(11, "/stats", sent=NOW - timedelta(minutes=3))]])
    listener(tmp_path, fake).poll()
    late, prompt = (payload["text"] for payload in fake.sent)
    assert late == ("(Your message from 1:05 PM Thu 1 Apr, answered late: the bot wasn't running.)\n"
                    "reply to /today")
    assert prompt == "reply to /stats"


def test_one_bad_message_never_stops_the_listener(tmp_path):
    fake = FakeTelegram([[update(10, "/odds 1 2.10"), update(11, "/today")]])
    bot = listener(tmp_path, fake, Answers(fail_on="/odds 1 2.10"))
    assert bot.poll() == 2
    assert [payload["text"] for payload in fake.sent] == ["reply to /today"]
    assert bot.offsets.load() == 12  # the bad one isn't tried again and again


def test_a_reply_telegram_refuses_is_logged_not_raised(tmp_path):
    fake = FakeTelegram([[update(10, "/today")]], refuse_sends=True)
    bot = listener(tmp_path, fake)
    assert bot.poll() == 1
    assert bot.handled == 1


def test_the_waiting_messages_go_out_once_a_minute(tmp_path):
    clock, flushed = Clock(), []
    bot = listener(tmp_path, FakeTelegram(), flush=flushed.append, clock=clock)
    bot.maybe_flush()
    clock.at += timedelta(seconds=30)
    bot.maybe_flush()
    clock.at += FLUSH_EVERY
    bot.maybe_flush()
    assert flushed == [NOW, NOW + timedelta(seconds=30) + FLUSH_EVERY]


def test_a_broken_outbox_never_stops_the_listener(tmp_path):
    def broken(now: datetime) -> None:
        raise RuntimeError("disk full")

    bot = listener(tmp_path, FakeTelegram(), flush=broken)
    bot.maybe_flush()  # logged, not raised
    assert bot.last_flush == NOW


def test_network_trouble_waits_longer_each_time_then_recovers(tmp_path):
    drop = TelegramNetworkError("Couldn't reach Telegram (ConnectionError). Check the internet connection.")
    # each failed poll is 3 tries inside Telegram.call; then the listener waits before the next poll
    fake = FakeTelegram([drop] * 6 + [[update(10, "/today")]] + [drop] * 3 + [[]])
    bot, waits = listener(tmp_path, fake), []
    polls = iter(range(4))
    bot.run(sleep=waits.append, stop=lambda: next(polls, None) is None)
    assert waits == [5.0, 10.0, 5.0]  # 5, then 10; after a good poll it starts again at 5
    assert [payload["text"] for payload in fake.sent] == ["reply to /today"]


def test_the_wait_after_network_trouble_has_a_ceiling(tmp_path):
    drop = TelegramNetworkError("Couldn't reach Telegram (Timeout). Check the internet connection.")
    fake = FakeTelegram([drop] * 30)
    bot, waits = listener(tmp_path, fake), []
    polls = iter(range(10))
    bot.run(sleep=waits.append, stop=lambda: next(polls, None) is None)
    assert waits[-1] == MAX_BACKOFF_SECONDS and max(waits) == MAX_BACKOFF_SECONDS


def test_a_second_listener_stops_this_one(tmp_path):
    conflict = {"ok": False, "error_code": 409,
                "description": "Conflict: terminated by other getUpdates request; make sure that only one bot "
                               "instance is running"}
    bot = listener(tmp_path, FakeTelegram([conflict]))
    with pytest.raises(TelegramConflictError, match="Another program is reading this bot's messages"):
        bot.run(sleep=lambda seconds: None)


def test_other_telegram_errors_wait_and_try_again(tmp_path):
    refused = {"ok": False, "error_code": 502, "description": "Bad Gateway"}
    fake = FakeTelegram([refused, [update(10, "/today")]])
    bot, waits = listener(tmp_path, fake), []
    polls = iter(range(2))
    bot.run(sleep=waits.append, stop=lambda: next(polls, None) is None)
    assert waits == [5.0]
    assert [payload["text"] for payload in fake.sent] == ["reply to /today"]


def test_updates_without_a_message_are_skipped(tmp_path):
    fake = FakeTelegram([[{"update_id": 10, "edited_message": {"chat": {"id": int(MINE)}, "text": "/x"}}]])
    bot = listener(tmp_path, fake)
    assert bot.poll() == 1
    assert fake.sent == [] and bot.offsets.load() == 11
