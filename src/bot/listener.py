"""python manage.py bot: the bot listens for my commands while the laptop is on (Phase 7, step 5).

It asks Telegram for new messages with long polling: each request waits up to 25 seconds for a
message, so a reply comes within a second or two of my command, without a web server. Each message
goes to src/bot/commands.py, which answers only my own chat; the reply goes back to my chat only.

- At most once: the number of the last message handled is saved in data/telegram_offset.txt before
  the command runs. If the laptop dies mid-command, that command is lost (send it again) rather than
  logged twice; a bet logged twice would be worse than one I have to resend.
- A command counts as made when I sent it. If the laptop was off, Telegram keeps my messages for 24
  hours, and a late answer starts by saying when I sent it.
- Every minute it also sends the messages Telegram didn't take earlier (the outbox), so a short
  Wi-Fi drop at 3 PM delays the picks by a minute, not until the next job.
- One listener at a time: data/bot.lock. Task Scheduler starts it every 5 minutes; while it runs,
  those starts do nothing, so a bot that stopped (a crash, a restart of Windows) is back within 5
  minutes. If another program reads the same bot's messages (the bot on a second laptop), this one
  stops rather than fight over them: run the bot on one laptop only.

Version 2 (Phase 9) runs the jobs on GitHub Actions instead of the laptop, and nothing there keeps
running between jobs. Then each scheduled run reads the new messages first (getUpdates, the same
offset file kept as a cloud secret or artifact) and answers them, so a reply can wait until the next
run, up to an hour at night. Telegram keeps unread messages for 24 hours, so none are lost.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.bot.send import Telegram, TelegramConflictError, TelegramError, TelegramNetworkError
from src.logs import get_logger
from src.timeutil import format_manila

POLL_SECONDS = 25  # how long one request waits for a new message
FLUSH_EVERY = timedelta(minutes=1)  # how often the outbox's waiting messages are tried again
LATE_AFTER = timedelta(minutes=10)  # an answer this long after my message says when I sent it
MAX_BACKOFF_SECONDS = 300  # the longest wait after a network error

log = get_logger("bot")


class OffsetStore:
    """The next Telegram update to ask for, kept in a small text file so a restart doesn't answer twice."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> int | None:
        try:
            return int(self.path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None

    def save(self, offset: int) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(str(offset), encoding="utf-8")
        temporary.replace(self.path)  # all at once, so a crash never leaves half a number


Answer = Callable[[str, Any, datetime], str | None]  # (text, chat ID, when I sent it) -> the reply, or None


@dataclass
class Listener:
    """Reads my messages from Telegram, answers them, and keeps the outbox moving."""

    bot: Telegram
    offsets: OffsetStore
    answer: Answer
    flush: Callable[[datetime], Any] | None = None  # sends the outbox's waiting messages
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    last_flush: datetime | None = None
    handled: int = 0
    ignored: int = 0

    def poll(self, wait: int = POLL_SECONDS) -> int:
        """One request for new messages; each is answered. Returns how many came."""
        payload: dict[str, Any] = {"timeout": wait, "allowed_updates": ["message"]}
        offset = self.offsets.load()
        if offset is not None:
            payload["offset"] = offset
        updates = self.bot.call("getUpdates", payload) or []
        for update in updates:
            self.offsets.save(int(update["update_id"]) + 1)  # before the command runs: at most once
            self.handle(update.get("message") or {})
        return len(updates)

    def handle(self, message: dict[str, Any]) -> None:
        chat = (message.get("chat") or {}).get("id")
        if chat is None:
            return
        sent = datetime.fromtimestamp(int(message.get("date") or 0), UTC) if message.get("date") else self.clock()
        try:
            reply = self.answer(str(message.get("text") or ""), chat, sent)
        except Exception:  # one bad message must never stop the listener (it was already marked as read)
            log.exception("Answering a message failed")
            return
        if reply is None:
            self.ignored += 1
            log.info("Ignored a message from another chat (%s).", chat)
            return
        if self.clock() - sent > LATE_AFTER:
            reply = f"(Your message from {format_manila(sent)}, answered late: the bot wasn't running.)\n{reply}"
        self.handled += 1
        log.info("Answered %s", (str(message.get("text") or "").split() or ["(no text)"])[0][:20])
        try:
            self.bot.send(reply)
        except TelegramError as err:
            log.error("Couldn't send the reply to Telegram: %s", err)

    def maybe_flush(self) -> None:
        now = self.clock()
        if self.flush is None or (self.last_flush is not None and now - self.last_flush < FLUSH_EVERY):
            return
        self.last_flush = now
        try:
            self.flush(now)
        except Exception:  # the outbox must never stop the listener
            log.exception("Sending the waiting messages failed")

    def run(self, sleep: Callable[[float], Any] = time.sleep, stop: Callable[[], bool] = lambda: False) -> None:
        """Listen until stopped. Network trouble waits and tries again; a second listener stops this one."""
        backoff = 5.0
        while not stop():
            self.maybe_flush()
            try:
                self.poll()
                backoff = 5.0
            except TelegramConflictError:
                raise  # another listener (or a webhook) reads the messages: two would answer twice
            except TelegramNetworkError as err:
                log.warning("%s Trying again in %.0f seconds.", err, backoff)
                sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_SECONDS)
            except TelegramError as err:
                log.error("%s Trying again in %.0f seconds.", err, backoff)
                sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_SECONDS)
