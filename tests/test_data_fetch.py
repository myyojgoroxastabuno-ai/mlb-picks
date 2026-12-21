"""Tests for src/data/fetch.py: pauses, retries and the download cache, with a fake web."""

from __future__ import annotations

import pytest

from src.data.fetch import Fetcher, FetchError, FetchNetworkError, Reply


class FakeWeb:
    """Answers each call with the next reply in the list, and remembers what was asked."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.asked = []

    def __call__(self, url, params, timeout):
        self.asked.append((url, dict(params or {})))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeClock:
    """A clock that only moves when the code sleeps, so tests run instantly."""

    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def make_fetcher(tmp_path, web, clock=None, pause=1.0, retries=2):
    clock = clock or FakeClock()
    return Fetcher(tmp_path, pause_seconds=pause, retries=retries, transport=web, sleep=clock.sleep, clock=clock)


def test_a_saved_copy_is_used_instead_of_the_web(tmp_path):
    web = FakeWeb(Reply(200, b"first"))
    fetcher = make_fetcher(tmp_path, web)
    assert fetcher.get("https://example.org/a.zip", "site/a.zip") == b"first"
    assert fetcher.get("https://example.org/a.zip", "site/a.zip") == b"first"  # no second reply needed
    assert len(web.asked) == 1 and fetcher.calls == 1
    assert (tmp_path / "site" / "a.zip").read_bytes() == b"first"
    assert not list(tmp_path.rglob("*.part"))  # no half-written files left behind


def test_a_saved_copy_older_than_max_age_is_downloaded_again(tmp_path):
    web = FakeWeb(Reply(200, b"old"), Reply(200, b"new"))
    fetcher = make_fetcher(tmp_path, web)
    fetcher.get("https://example.org/today", "site/today.json")
    path = tmp_path / "site" / "today.json"
    import os

    os.utime(path, (path.stat().st_mtime - 7200, path.stat().st_mtime - 7200))  # two hours old
    assert fetcher.get("https://example.org/today", "site/today.json", max_age_hours=1) == b"new"
    assert fetcher.get("https://example.org/today", "site/today.json", max_age_hours=1) == b"new"
    assert len(web.asked) == 2


def test_calls_to_one_site_are_spaced_out(tmp_path):
    clock = FakeClock()
    web = FakeWeb(Reply(200, b"1"), Reply(200, b"2"), Reply(200, b"3"))
    fetcher = make_fetcher(tmp_path, web, clock=clock, pause=1.5)
    for n in range(3):
        fetcher.get(f"https://example.org/{n}")
    assert clock.slept == [1.5, 1.5]  # a pause before every call but the first


def test_busy_server_and_network_hiccups_are_retried(tmp_path):
    clock = FakeClock()
    web = FakeWeb(Reply(503, b""), FetchNetworkError("Couldn't reach example.org"), Reply(200, b"ok"))
    fetcher = make_fetcher(tmp_path, web, clock=clock, retries=2)
    assert fetcher.get("https://example.org/x") == b"ok"
    assert len(web.asked) == 3
    assert max(clock.slept) >= 2  # waits longer after each failure


def test_gives_up_after_the_last_retry_with_a_plain_message(tmp_path):
    web = FakeWeb(Reply(500, b""), Reply(502, b""), Reply(503, b""))
    fetcher = make_fetcher(tmp_path, web, retries=2)
    with pytest.raises(FetchError, match=r"example.org kept failing \(HTTP 503\) after 3 tries"):
        fetcher.get("https://example.org/x", "site/x")
    assert not (tmp_path / "site" / "x").exists()


def test_missing_file_is_not_retried(tmp_path):
    web = FakeWeb(Reply(404, b"not here"))
    fetcher = make_fetcher(tmp_path, web)
    with pytest.raises(FetchError, match="wasn't found"):
        fetcher.get("https://example.org/2031/2031csvs.zip")
    assert len(web.asked) == 1


def test_a_refused_site_says_it_may_need_allowing(tmp_path):
    fetcher = make_fetcher(tmp_path, FakeWeb(Reply(403, b"")))
    with pytest.raises(FetchError, match="refused the download"):
        fetcher.get("https://example.org/x")


def test_json_replies_are_read_and_broken_ones_are_not_kept(tmp_path):
    web = FakeWeb(Reply(200, b'{"dates": []}'), Reply(200, b"<html>oops</html>"))
    fetcher = make_fetcher(tmp_path, web)
    assert fetcher.get_json("https://example.org/a", "site/a.json") == {"dates": []}
    with pytest.raises(FetchError, match="isn't JSON"):
        fetcher.get_json("https://example.org/b", "site/b.json")
    assert not (tmp_path / "site" / "b.json").exists()


def test_query_parameters_reach_the_site(tmp_path):
    web = FakeWeb(Reply(200, b"{}"))
    make_fetcher(tmp_path, web).get_json("https://example.org/schedule", params={"sportId": "1"})
    assert web.asked == [("https://example.org/schedule", {"sportId": "1"})]


@pytest.mark.parametrize("name", ["../outside.zip", "/etc/passwd", ""])
def test_cache_names_cannot_escape_the_cache_folder(tmp_path, name):
    with pytest.raises(ValueError):
        make_fetcher(tmp_path, FakeWeb()).cached_path(name)


def test_settings_build_a_fetcher_for_the_project(config):
    fetcher = Fetcher.from_config(config)
    assert fetcher.cache_dir == config.root / "data" / "raw"
    assert fetcher.pause_seconds >= 0.5 and fetcher.retries == 3


def test_the_last_replys_headers_are_kept_with_lower_case_names(tmp_path):
    web = FakeWeb(Reply(200, b"{}", {"X-Requests-Remaining": "480", "X-Requests-Used": "20"}))
    fetcher = make_fetcher(tmp_path, web)
    fetcher.get("https://example.org/odds")
    assert fetcher.last_headers == {"x-requests-remaining": "480", "x-requests-used": "20"}


def test_a_refusal_says_the_reason_the_site_gave(tmp_path):
    web = FakeWeb(Reply(401, b'{"message": "API key is not valid.", "error_code": "INVALID_KEY"}'))
    fetcher = make_fetcher(tmp_path, web)
    with pytest.raises(FetchError, match=r"HTTP 401\): API key is not valid\.$"):
        fetcher.get("https://example.org/odds")
