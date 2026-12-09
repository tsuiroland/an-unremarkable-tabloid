"""Daily Quotes: network-first with cache and file fallback (2026-12-09)."""
import datetime as dt
import json
from pathlib import Path

from unremarkable.sources import quotes


def cfg(api="https://example.invalid/api"):
    return {"quotes": {"enabled": True, "api": api, "name": "example.org", "file": "quotes.txt"}}


TODAY = dt.date(2026, 12, 9)


def test_network_hit_caches(tmp_path):
    calls = []

    def fake(url):
        calls.append(url)
        return json.dumps([{"q": "Testing one two", "a": "Hero", "h": "h"}]).encode()

    out = quotes.get(cfg(), tmp_path, TODAY, fetch=fake)
    assert out == {"text": "Testing one two", "author": "Hero", "source": "example.org"}
    assert calls == ["https://example.invalid/api"]
    cache = json.loads((tmp_path / "out" / "quotes-cache.json").read_text("utf-8"))
    assert cache["date"] == "2026-12-09" and cache["text"] == "Testing one two"


def test_cache_hit_skips_network(tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "quotes-cache.json").write_text(json.dumps({
        "date": "2026-12-09", "text": "Cached line", "author": "Pro", "source": "example.org"}),
        "utf-8")

    def no_fetch(_url):
        raise AssertionError("network must not be called on a cache hit")

    out = quotes.get(cfg(), tmp_path, TODAY, fetch=no_fetch)
    assert out["text"] == "Cached line" and out["source"] == "example.org"


def test_dead_network_falls_back_to_stale_cache(tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "quotes-cache.json").write_text(json.dumps({
        "date": "2026-12-08", "text": "Yesterday's", "author": "Old Pro", "source": "example.org"}),
        "utf-8")

    def dead(_url):
        raise OSError("no network")

    out = quotes.get(cfg(), tmp_path, TODAY, fetch=dead)
    assert out["text"] == "Yesterday's"
    assert out["source"].endswith("(cached)")


def test_dead_network_falls_back_to_quotes_txt(tmp_path):
    (tmp_path / "quotes.txt").write_text("Keep going\nBe kind and steady\n", "utf-8")

    def dead(_url):
        raise OSError("no network")

    out = quotes.get(cfg(), tmp_path, TODAY, fetch=dead)
    assert out["text"] in ("Keep going", "Be kind and steady")
    assert out["source"] == "quotes.txt"


def test_disabled_returns_none(tmp_path):
    assert quotes.get({"quotes": {"enabled": False}}, tmp_path, TODAY, fetch=lambda _: b"[]") is None


def test_nothing_anywhere_returns_none(tmp_path):
    def dead(_url):
        raise OSError("no network")

    assert quotes.get(cfg(), tmp_path, TODAY, fetch=dead) is None
