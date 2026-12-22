"""Tests for src/bot/send.py. A fake stands in for Telegram, so no test ever messages anyone."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.bot.send import (
    SAFE_MESSAGE_LENGTH,
    TIMEOUT_SECONDS,
    Telegram,
    TelegramConflictError,
    TelegramError,
    TelegramNetworkError,
    recent_chats,
    requests_transport,
    send_message,
    split_text,
)
from src.config import MissingSecretError, load_config

SAMPLES = Path(__file__).parent / "samples"
TOKEN = "123456789:FAKE-TOKEN-FOR-TESTS"


class FakeTelegram:
    """Records every call and answers like Telegram would."""

    def __init__(self, replies: list[dict[str, Any]] | None = None) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.replies = list(replies or [])

    def __call__(self, method: str, token: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((method, token, payload))
        if self.replies:
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return {"ok": True, "result": {"message_id": len(self.calls)}}


def bot(fake: FakeTelegram) -> Telegram:
    return Telegram(TOKEN, "987654321", transport=fake, sleep=lambda seconds: None)


def test_sends_to_my_chat_id_from_the_secrets(config):
    fake = FakeTelegram()
    ids = send_message(config, "Hello from Project PS5", transport=fake)
    method, token, payload = fake.calls[0]
    assert (method, token) == ("sendMessage", TOKEN)
    assert payload["chat_id"] == "987654321"
    assert payload["text"] == "Hello from Project PS5"
    assert payload["link_preview_options"] == {"is_disabled": True}
    assert ids == [1]


def test_there_is_no_way_to_pick_another_chat():
    fake = FakeTelegram()
    with pytest.raises(TypeError):
        bot(fake).send("hi", chat_id="111")  # type: ignore[call-arg]
    assert fake.calls == []


def test_missing_token_gives_the_friendly_error(project):
    (project / "config/secrets.toml").unlink()
    with pytest.raises(MissingSecretError, match=r"telegram\.bot_token"):
        send_message(load_config(project, environ={}), "hi", transport=FakeTelegram())


def test_long_messages_are_split_between_lines():
    lines = [f"Line {n}: " + "x" * 90 for n in range(100)]  # about 10,000 characters
    parts = split_text("\n".join(lines))
    assert len(parts) == 3
    assert all(len(part) <= SAFE_MESSAGE_LENGTH for part in parts)
    assert "\n".join(parts) == "\n".join(lines)  # nothing lost, no line cut in half


def test_a_single_huge_line_is_cut_into_pieces():
    parts = split_text("y" * 9000)
    assert [len(p) for p in parts] == [4000, 4000, 1000]


def test_long_message_is_sent_in_order():
    fake = FakeTelegram()
    ids = bot(fake).send("\n".join("z" * 100 for _ in range(90)))
    assert len(fake.calls) == 3 and ids == [1, 2, 3]


def test_empty_message_is_refused():
    with pytest.raises(ValueError):
        bot(FakeTelegram()).send("   ")


def test_waits_and_retries_when_telegram_says_slow_down():
    waits: list[float] = []
    slow_down = {"ok": False, "error_code": 429, "description": "Too Many Requests", "parameters": {"retry_after": 3}}
    fake = FakeTelegram([slow_down])
    telegram = Telegram(TOKEN, "1", transport=fake, sleep=waits.append)
    assert telegram.send("hi") == [2]
    assert waits == [3.0]


def test_retries_a_network_hiccup_then_gives_up_with_a_clear_message():
    hiccup = TelegramNetworkError("Couldn't reach Telegram (ConnectionError). Check the internet connection.")
    fake = FakeTelegram([hiccup, hiccup, hiccup])
    with pytest.raises(TelegramNetworkError, match="Check the internet connection"):
        bot(fake).send("hi")
    assert len(fake.calls) == 3


@pytest.mark.parametrize(
    ("reply", "advice"),
    [
        ({"ok": False, "error_code": 401, "description": "Unauthorized"}, "bot token is wrong"),
        ({"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}, "press Start"),
        ({"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}, "press Restart"),
        ({"ok": False, "error_code": 400, "description": "Bad Request: something odd"}, "something odd"),
    ],
)
def test_telegram_errors_are_explained_in_plain_english(reply, advice):
    with pytest.raises(TelegramError, match=advice):
        bot(FakeTelegram([reply])).send("hi")


def test_errors_never_contain_the_token():
    reply = {"ok": False, "error_code": 400, "description": f"Bad Request: weird url /bot{TOKEN}/x"}
    with pytest.raises(TelegramError) as caught:
        bot(FakeTelegram([reply])).send("hi")
    assert TOKEN not in str(caught.value)
    assert TOKEN not in repr(bot(FakeTelegram()))


def test_real_transport_hides_the_token_when_the_network_fails(monkeypatch):
    import requests

    def broken_post(url: str, **kwargs: Any) -> None:
        raise requests.ConnectionError(f"Max retries exceeded with url: {url}")

    monkeypatch.setattr(requests, "post", broken_post)
    with pytest.raises(TelegramNetworkError) as caught:
        requests_transport("getMe", TOKEN, {})
    assert TOKEN not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_get_me_and_get_chat_send_nothing():
    fake = FakeTelegram([{"ok": True, "result": {"username": "ps5_bot"}}, {"ok": True, "result": {"type": "private"}}])
    telegram = bot(fake)
    assert telegram.get_me()["username"] == "ps5_bot"
    assert telegram.get_chat()["type"] == "private"
    assert [call[0] for call in fake.calls] == ["getMe", "getChat"]
    assert fake.calls[1][2] == {"chat_id": "987654321"}


def test_recent_chats_lists_each_chat_once_newest_first():
    sample = json.loads((SAMPLES / "telegram_getupdates.json").read_text(encoding="utf-8"))
    fake = FakeTelegram([sample])
    chats = recent_chats(TOKEN, transport=fake)
    assert [c.chat_id for c in chats] == ["987654321", "-1001234567890"]
    assert chats[0].kind == "private"
    assert chats[0].name == "Test Person (@test_person)"
    assert chats[0].last_text.startswith("hi bot") and len(chats[0].last_text) <= 40
    assert chats[1].name == "PS5 group"
    assert fake.calls[0][0] == "getUpdates"


def test_recent_chats_with_no_messages():
    assert recent_chats(TOKEN, transport=FakeTelegram([{"ok": True, "result": []}])) == []


def test_long_messages_are_split_between_blocks_never_inside_one():
    blocks = [f"{n}) Pick {n}\n" + "\n".join("   line " + "x" * 80 for _ in range(10)) for n in range(1, 9)]
    text = "\n\n".join(blocks)  # 8 blocks of about 900 characters
    parts = split_text(text)
    assert len(parts) == 2 and all(len(part) <= SAFE_MESSAGE_LENGTH for part in parts)
    assert "\n\n".join(parts) == text  # nothing lost
    assert [part.split(")")[0] for part in parts] == ["1", "5"]  # each part starts with a whole pick


def test_a_block_longer_than_a_message_breaks_between_its_lines():
    huge = "\n".join("y" * 100 for _ in range(50))  # one block of about 5,000 characters
    parts = split_text(f"Intro\n\n{huge}\n\nOutro")
    assert parts[0] == "Intro" and parts[-1].endswith("\n\nOutro")
    assert all(len(part) <= SAFE_MESSAGE_LENGTH for part in parts)
    assert sum(line == "y" * 100 for part in parts for line in part.splitlines()) == 50


def test_a_long_poll_gets_time_to_wait_on_telegrams_side(monkeypatch):
    import requests

    seen = []

    class Reply:
        status_code = 200

        @staticmethod
        def json():
            return {"ok": True, "result": []}

    def post(url: str, **kwargs: Any) -> Reply:
        seen.append(kwargs["timeout"])
        return Reply()

    monkeypatch.setattr(requests, "post", post)
    requests_transport("getUpdates", TOKEN, {"timeout": 25})
    requests_transport("sendMessage", TOKEN, {"text": "hi"})
    assert seen == [TIMEOUT_SECONDS + 25, TIMEOUT_SECONDS]


def test_a_second_reader_of_the_messages_is_its_own_error():
    reply = {"ok": False, "error_code": 409, "description": "Conflict: terminated by other getUpdates request"}
    with pytest.raises(TelegramConflictError, match="Another program is reading this bot's messages"):
        bot(FakeTelegram([reply])).call("getUpdates", {"timeout": 0})
