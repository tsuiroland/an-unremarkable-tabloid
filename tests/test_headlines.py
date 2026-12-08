"""Task 3: headlines — 3-hour window, timestamps, Now News feed kind."""
import datetime as dt
import json
import urllib.error
from pathlib import Path

import pytest

from unremarkable.sources import extras

FIX = Path(__file__).parent / "fixtures"
HKT = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime(2026, 12, 8, 17, 30, tzinfo=HKT)  # == 09:30 UTC

GOOGLE = "https://news.google.com/rss/search?q=site:cnn.com&hl=en-US&gl=US&ceid=US:en"
RTHK = "https://rthk9.rthk.hk/rthk/news/rss/c_expressnews_greaterchina.xml"
ATOM = "https://example.com/feed.atom"
NENEWS = "https://newsapi1.now.com/pccw-news-api/api/getNewsList"


def _fake_get(url, tries=2):
    if url.endswith("ceid=US:en"):
        return (FIX / "google_news_cnn.xml").read_bytes()
    if url.endswith("c_expressnews_greaterchina.xml"):
        return (FIX / "rthk.xml").read_bytes()
    if url.endswith(".atom"):
        return (FIX / "atom.xml").read_bytes()
    raise urllib.error.URLError(f"no fixture for {url}")


def _fake_get_json(url, params=None, headers=None):
    if url == NENEWS:
        return json.loads((FIX / "nownews_119.json").read_text(encoding="utf-8"))
    raise urllib.error.URLError(f"no fixture for {url}")


@pytest.fixture
def net(monkeypatch):
    monkeypatch.setattr(extras, "_get", _fake_get)
    monkeypatch.setattr(extras, "get_json", _fake_get_json)


def test_window_and_suffix_strip(net):
    out = extras.headlines([{"name": "CNN", "url": GOOGLE}], per_feed=4, max_age_hours=3, now=NOW)
    assert len(out) == 1
    items = out[0]["items"]
    assert len(items) == 1
    assert items[0]["title"] == "Senate passes sweeping election bill"  # " - CNN" stripped
    assert items[0]["source"] == "CNN"
    assert items[0]["published"] == dt.datetime(2026, 12, 8, 16, 40, tzinfo=HKT)


def test_undated_dropped_only_when_windowing(net):
    feed = [{"name": "CNN", "url": GOOGLE}]
    out = extras.headlines(feed, now=NOW)  # max_age_hours defaults to None
    assert len(out[0]["items"]) == 3
    assert sum(1 for it in out[0]["items"] if it["published"] is None) == 1
    out = extras.headlines(feed, max_age_hours=3, now=NOW)
    assert len(out[0]["items"]) == 1


def test_nownews_kind(net):
    out = extras.headlines([{"kind": "nownews", "name": "Now 新聞", "category": 119}],
                           max_age_hours=3, now=NOW)
    assert len(out) == 1 and out[0]["name"] == "Now 新聞"
    items = out[0]["items"]
    assert len(items) == 2  # the 20 h-old item is outside the window
    assert items[0]["published"] > items[1]["published"]  # newest first
    assert all(it["published"].tzinfo is not None for it in items)
    assert items[0]["title"] == "機場客運量創單月新高"  # zh intact
    assert items[0]["published"] == NOW - dt.timedelta(hours=1)
    assert all(it["source"] == "Now 新聞" for it in items)


def test_atom_updated(net):
    out = extras.headlines([{"name": "Atom", "url": ATOM}], max_age_hours=3, now=NOW)
    items = out[0]["items"]
    assert len(items) == 1
    assert items[0]["title"] == "Harbour festival opens weekend programme"
    assert items[0]["published"] == dt.datetime(2026, 12, 8, 17, 10, tzinfo=HKT)


def test_dead_feed_skipped(net):
    out = extras.headlines([{"name": "Dead", "url": "https://dead.invalid/x.xml"},
                            {"name": "RTHK 即時新聞", "url": RTHK}],
                           max_age_hours=3, now=NOW)
    assert [f["name"] for f in out] == ["RTHK 即時新聞"]
    assert len(out[0]["items"]) == 2  # 17:00 and 16:30 +0800, both inside the window


def test_all_dead_raises(net):
    with pytest.raises(urllib.error.URLError):
        extras.headlines([{"name": "A", "url": "https://dead.invalid/a.xml"},
                          {"name": "B", "url": "https://dead.invalid/b.xml"}], now=NOW)


def test_empty_feed_kept(net):
    late = dt.datetime(2026, 12, 8, 23, 59, tzinfo=HKT)
    out = extras.headlines([{"name": "RTHK 即時新聞", "url": RTHK}], max_age_hours=3, now=late)
    assert out == [{"name": "RTHK 即時新聞", "items": []}]


def test_per_feed_cap(monkeypatch):
    words = ["amber", "brisk", "cedar", "delta", "ember", "flint",
             "garnet", "hazel", "ivory", "jasper", "khaki", "lemon"]
    items = "".join(
        f"<item><title>Hot {w} now - CNN</title>"
        "<pubDate>Tue, 08 Dec 2026 09:00:00 GMT</pubDate>"
        '<source url="https://www.cnn.com">CNN</source></item>'
        for w in words)
    xml = f'<?xml version="1.0"?><rss version="2.0"><channel><title>Cap</title>{items}</channel></rss>'
    monkeypatch.setattr(extras, "_get", lambda url, tries=2: xml.encode())
    out = extras.headlines([{"name": "CNN", "url": GOOGLE}], per_feed=10, max_age_hours=3, now=NOW)
    assert len(out[0]["items"]) == 10
    assert all(not it["title"].endswith(" - CNN") for it in out[0]["items"])


def test_malformed_date_is_undated(monkeypatch):
    xml = ('<?xml version="1.0"?><rss version="2.0"><channel><title>Odd</title>'
           "<item><title>Mystery item with broken stamp - CNN</title>"
           "<pubDate>not a date</pubDate>"
           '<source url="https://www.cnn.com">CNN</source></item>'
           "</channel></rss>")
    monkeypatch.setattr(extras, "_get", lambda url, tries=2: xml.encode())
    feed = [{"name": "Odd", "url": GOOGLE}]
    out = extras.headlines(feed, max_age_hours=3, now=NOW)
    assert out == [{"name": "Odd", "items": []}]  # undated dropped under the window
    out = extras.headlines(feed, now=NOW)
    assert len(out[0]["items"]) == 1
    assert out[0]["items"][0]["published"] is None