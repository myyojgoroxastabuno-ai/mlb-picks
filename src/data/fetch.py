"""Polite downloads for every data source: a pause between calls, a few retries and a disk cache.

Every web call in src/data goes through a Fetcher, so we never rush a site and never
download the same thing twice: a file saved in data/raw/ is used instead of the web.
Tests hand the Fetcher a fake transport, so they never touch the internet.

    fetcher = Fetcher.from_config(config)
    data = fetcher.get_json("https://statsapi.mlb.com/api/v1/venues", "mlb/venues.json")
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from src.config import Config
from src.data.errors import DataError

# Identifies us honestly to the sites we use, without any personal details
USER_AGENT = "ProjectPS5/1.0 (personal, non-commercial baseball research)"


class FetchError(DataError):
    """A download failed. The message names the site and what to try."""


class FetchNetworkError(FetchError):
    """The site couldn't be reached: no internet, a blocked site, or no answer in time."""


@dataclass(frozen=True)
class Reply:
    """What a site sent back: the HTTP status (200 means OK), the content and the headers."""

    status: int
    body: bytes
    headers: Mapping[str, str] = field(default_factory=dict)  # like The Odds API's credit counters


# A transport makes the actual web call: (url, query parameters, timeout) -> Reply
Transport = Callable[[str, Mapping[str, str] | None, float], Reply]


def requests_transport(url: str, params: Mapping[str, str] | None, timeout: float) -> Reply:
    """The real web call, through the requests package."""
    import requests  # loaded only when a real call is made

    try:
        response = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": USER_AGENT})
    except requests.RequestException as err:
        raise FetchNetworkError(
            f"Couldn't reach {urlsplit(url).netloc} ({type(err).__name__}). "
            "Check the internet connection and try again."
        ) from None
    return Reply(response.status_code, response.content, {k.lower(): v for k, v in response.headers.items()})


def _site_says(body: bytes, limit: int = 300) -> str:
    """The reason a site gave in a JSON error reply, like {"message": "..."}, if it gave one."""
    try:
        data = json.loads(body)
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    reason = data.get("message") or data.get("reason") or data.get("error")
    return str(reason)[:limit].rstrip(".") if isinstance(reason, str) else ""


def _retryable(status: int) -> bool:
    return status == 429 or status >= 500  # "slow down", or a server-side problem


class Fetcher:
    """Downloads for one site, with a pause between calls, retries and a cache folder."""

    def __init__(
        self,
        cache_dir: Path,
        pause_seconds: float = 1.0,
        retries: int = 3,
        timeout: float = 60.0,
        transport: Transport | None = None,
        sleep: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.pause_seconds = pause_seconds
        self.retries = retries
        self.timeout = timeout
        self._transport = transport or requests_transport
        self._sleep = sleep if sleep is not None else time.sleep
        self._clock = clock if clock is not None else time.monotonic
        self._last_call: float | None = None
        self.calls = 0  # real web calls made, for reports and tests
        self.last_headers: dict[str, str] = {}  # the headers of the last real call's reply, names in lower case

    @classmethod
    def from_config(cls, config: Config, transport: Transport | None = None) -> Fetcher:
        settings = config.settings.downloads
        return cls(
            config.path(settings.raw_dir),
            pause_seconds=settings.pause_seconds,
            retries=settings.retries,
            timeout=settings.timeout_seconds,
            transport=transport,
        )

    def cached_path(self, cache_name: str) -> Path:
        """Where a download is kept, like data/raw/mlb/venues.json."""
        parts = PurePosixPath(cache_name).parts
        if not parts or ".." in parts or PurePosixPath(cache_name).is_absolute():
            raise ValueError(f"A cache name must be a plain relative path, not {cache_name!r}")
        return self.cache_dir.joinpath(*parts)

    def is_cached(self, cache_name: str, max_age_hours: float | None = None) -> bool:
        path = self.cached_path(cache_name)
        if not path.exists():
            return False
        if max_age_hours is None:
            return True
        return (time.time() - path.stat().st_mtime) <= max_age_hours * 3600

    def get(
        self,
        url: str,
        cache_name: str | None = None,
        params: Mapping[str, str] | None = None,
        max_age_hours: float | None = None,
    ) -> bytes:
        """The content at url. With a cache_name, a saved copy is used if there is one.

        max_age_hours=None keeps a saved copy forever, which suits finished games and past
        seasons; pass a number for things that change, like today's schedule.
        """
        if cache_name is not None and self.is_cached(cache_name, max_age_hours):
            return self.cached_path(cache_name).read_bytes()
        body = self._fetch(url, params)
        if cache_name is not None:
            self._save(self.cached_path(cache_name), body)
        return body

    def get_json(
        self,
        url: str,
        cache_name: str | None = None,
        params: Mapping[str, str] | None = None,
        max_age_hours: float | None = None,
    ) -> Any:
        body = self.get(url, cache_name, params, max_age_hours)
        try:
            return json.loads(body)
        except ValueError:
            if cache_name is not None:  # never keep a broken copy around
                self.cached_path(cache_name).unlink(missing_ok=True)
            raise FetchError(f"{urlsplit(url).netloc} sent something that isn't JSON for {url}.") from None

    def _wait_turn(self) -> None:
        """Keep at least pause_seconds between two calls to this site."""
        if self._last_call is not None:
            waited = self._clock() - self._last_call
            if waited < self.pause_seconds:
                self._sleep(self.pause_seconds - waited)

    def _fetch(self, url: str, params: Mapping[str, str] | None) -> bytes:
        site = urlsplit(url).netloc
        for attempt in range(self.retries + 1):
            self._wait_turn()
            self.calls += 1
            try:
                reply = self._transport(url, params, self.timeout)
            except FetchNetworkError:
                if attempt == self.retries:
                    raise
                reply = None
            finally:
                self._last_call = self._clock()
            if reply is not None:
                self.last_headers = {k.lower(): v for k, v in reply.headers.items()}
            if reply is not None and reply.status == 200:
                return reply.body
            if reply is not None and not _retryable(reply.status):
                said = _site_says(reply.body)
                if reply.status == 404:
                    raise FetchError(f"{url} wasn't found on {site} (HTTP 404). The site may have moved the file.")
                if reply.status == 403 and not said:
                    raise FetchError(
                        f"{site} refused the download (HTTP 403). If this happens in a cloud session, "
                        "the site may need to be allowed in its network settings."
                    )
                raise FetchError(f"{site} refused {url} (HTTP {reply.status}){': ' + said if said else ''}.")
            if attempt == self.retries:
                status = f"HTTP {reply.status}" if reply is not None else "no connection"
                raise FetchError(f"{site} kept failing ({status}) after {self.retries + 1} tries. Try again later.")
            self._sleep(max(self.pause_seconds, 1.0) * 2**attempt)  # wait longer after each failure
        raise AssertionError("unreachable")  # the loop always returns or raises

    @staticmethod
    def _save(path: Path, body: bytes) -> None:
        """Write the file in one go, so a stopped download never leaves half a file behind."""
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".part")
        partial.write_bytes(body)
        os.replace(partial, path)
