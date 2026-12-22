"""Send Telegram messages to my chat, and only to my chat.

The bot token and my chat ID come from config/secrets.toml. Every message goes to that
one chat ID; nothing here can send anywhere else. Tests swap the web call for a fake,
so they never message me.

To find your chat ID: open your bot in Telegram, press Start (or send it "hi"), then run
    python manage.py chat-id
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.config import Config

API_URL = "https://api.telegram.org"
SAFE_MESSAGE_LENGTH = 4000  # Telegram allows 4,096 characters; a margin keeps emoji safe
TIMEOUT_SECONDS = 15
MAX_RETRIES = 2  # extra tries after "too many requests" or a network hiccup
MAX_WAIT_SECONDS = 60

# A transport makes the actual web call: (method, token, payload) -> Telegram's JSON reply.
Transport = Callable[[str, str, dict[str, Any]], dict[str, Any]]


class TelegramError(Exception):
    """Telegram refused, or couldn't be reached. The message says what to do; it never holds the token."""


class TelegramNetworkError(TelegramError):
    """Telegram couldn't be reached: no internet, or it took too long to answer."""


class TelegramConflictError(TelegramError):
    """Another program is reading this bot's messages (a second listener, or a webhook)."""


def requests_transport(method: str, token: str, payload: dict[str, Any]) -> dict[str, Any]:
    """The real call to Telegram's Bot API over HTTPS."""
    import requests  # loaded only when a real call is made

    timeout = TIMEOUT_SECONDS + int(payload.get("timeout") or 0)  # a long poll waits on Telegram's side first
    try:
        response = requests.post(f"{API_URL}/bot{token}/{method}", json=payload, timeout=timeout)
    except requests.RequestException as err:
        # `from None` drops the original error, whose text includes the web address and so the token
        raise TelegramNetworkError(
            f"Couldn't reach Telegram ({type(err).__name__}). Check the internet connection and try again."
        ) from None
    try:
        return response.json()
    except ValueError:
        raise TelegramError(f"Telegram sent a reply that isn't JSON (HTTP {response.status_code}).") from None


def explain(method: str, reply: dict[str, Any]) -> str:
    """Turn Telegram's error reply into a plain-English message with the fix."""
    code = reply.get("error_code")
    description = str(reply.get("description") or "no reason given")
    text = description.lower()
    if code == 401 or "unauthorized" in text:
        return (
            "Telegram says the bot token is wrong (401 Unauthorized). Copy it again from @BotFather "
            "into telegram.bot_token in config/secrets.toml."
        )
    if "chat not found" in text:
        return (
            "Telegram can't find your chat. Open your bot in Telegram and press Start, then check "
            "telegram.chat_id in config/secrets.toml (run: python manage.py chat-id)."
        )
    if "bot was blocked" in text or "user is deactivated" in text:
        return "You blocked the bot in Telegram. Open the bot's chat and press Restart."
    if code == 409:
        return ("Another program is reading this bot's messages: the bot running on another laptop, say, or a "
                "webhook. Only one laptop may run the bot (python manage.py bot); stop the other one.")
    return f"Telegram refused {method}: {description} (error {code})."


class Telegram:
    """A Telegram bot that talks only to my chat."""

    def __init__(
        self,
        token: str,
        chat_id: str,
        transport: Transport | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._token = token
        self.chat_id = str(chat_id)
        self._transport = transport or requests_transport
        self._sleep = sleep if sleep is not None else time.sleep  # tests pass a fake that doesn't wait

    def __repr__(self) -> str:  # never shows the token
        return f"Telegram(chat_id={self.chat_id!r})"

    @classmethod
    def from_config(cls, config: Config, transport: Transport | None = None) -> Telegram:
        """The bot from config/secrets.toml. A missing token or chat ID gives the friendly error."""
        secrets = config.secrets
        return cls(secrets.require("telegram.bot_token"), secrets.require("telegram.chat_id"), transport)

    def _scrub(self, text: str) -> str:
        return text.replace(self._token, "***") if self._token else text

    def call(self, method: str, payload: dict[str, Any] | None = None) -> Any:
        """Call one Bot API method, retrying briefly when Telegram asks us to slow down."""
        payload = payload or {}
        for attempt in range(MAX_RETRIES + 1):
            try:
                reply = self._transport(method, self._token, payload)
            except TelegramNetworkError:
                if attempt == MAX_RETRIES:
                    raise
                self._sleep(2**attempt)
                continue
            if reply.get("ok"):
                return reply.get("result")
            wait = (reply.get("parameters") or {}).get("retry_after")
            if reply.get("error_code") == 429 and wait is not None and attempt < MAX_RETRIES:
                self._sleep(min(float(wait), MAX_WAIT_SECONDS))
                continue
            error = TelegramConflictError if reply.get("error_code") == 409 else TelegramError
            raise error(self._scrub(explain(method, reply)))
        raise TelegramError(f"Telegram kept asking us to wait, so {method} was given up.")

    def send(self, text: str, silent: bool = False) -> list[int]:
        """Send text to my chat, split into parts if it's too long. Returns the message IDs."""
        if not text.strip():
            raise ValueError("Refusing to send an empty message.")
        ids = []
        for part in split_text(text):
            payload = {
                "chat_id": self.chat_id,
                "text": part,
                "disable_notification": silent,
                "link_preview_options": {"is_disabled": True},
            }
            ids.append(int(self.call("sendMessage", payload)["message_id"]))
        return ids

    def get_me(self) -> dict[str, Any]:
        """Telegram's details for the bot. A cheap way to check the token works."""
        return self.call("getMe")

    def get_chat(self) -> dict[str, Any]:
        """Telegram's details for my chat. Checks the chat ID without sending a message."""
        return self.call("getChat", {"chat_id": self.chat_id})


def split_text(text: str, limit: int = SAFE_MESSAGE_LENGTH) -> list[str]:
    """Split a long message into parts Telegram accepts.

    Messages are made of blocks separated by a blank line (one pick, the price checks, the
    parlay), so a part breaks between blocks; only a block too long on its own breaks between lines.
    """
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    current = ""
    for block in text.split("\n\n"):
        joined = f"{current}\n\n{block}" if current else block
        if len(joined) <= limit:
            current = joined
            continue
        if current:
            parts.append(current)
        if len(block) <= limit:
            current = block
        else:  # one block longer than a whole message: break it between lines
            pieces = _split_lines(block, limit)
            parts += pieces[:-1]
            current = pieces[-1] if pieces else ""
    if current:
        parts.append(current)
    return [part.strip("\n") for part in parts if part.strip()]


def _split_lines(text: str, limit: int) -> list[str]:
    """Split text between lines, cutting a single line only when it's longer than a whole message."""
    parts: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:  # a single very long line has to be cut
            if current:
                parts.append(current)
                current = ""
            parts.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) > limit:
            parts.append(current)
            current = ""
        current += line
    if current:
        parts.append(current)
    return [part.rstrip("\n") for part in parts if part.strip()]


def send_message(config: Config, text: str, transport: Transport | None = None) -> list[int]:
    """Send one message to my chat. The everyday way to message me."""
    return Telegram.from_config(config, transport).send(text)


@dataclass(frozen=True)
class ChatSeen:
    """A chat that recently messaged the bot."""

    chat_id: str
    kind: str  # private, group, supergroup or channel
    name: str
    last_text: str


def recent_chats(token: str, transport: Transport | None = None) -> list[ChatSeen]:
    """Chats that messaged the bot in the last 24 hours, newest first. How you find your chat ID.

    This only reads; it doesn't mark messages as handled, so running it again is harmless.
    """
    updates = Telegram(token, chat_id="", transport=transport).call("getUpdates", {"timeout": 0})
    seen: dict[str, ChatSeen] = {}
    for update in reversed(updates or []):  # newest first
        message = update.get("message") or update.get("edited_message") or update.get("channel_post")
        if not message or "chat" not in message:
            continue
        chat = message["chat"]
        chat_id = str(chat.get("id"))
        if chat_id in seen:
            continue
        name = chat.get("title") or " ".join(p for p in (chat.get("first_name"), chat.get("last_name")) if p)
        if chat.get("username"):
            name = f"{name} (@{chat['username']})".strip()
        text = str(message.get("text") or "")
        seen[chat_id] = ChatSeen(chat_id, str(chat.get("type", "?")), name or "?", text[:40])
    return list(seen.values())
