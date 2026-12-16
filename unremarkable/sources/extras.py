"""Small daily modules: XKCD, Wikipedia's "On this day", and RSS/Atom headlines.
All free, no keys."""

from __future__ import annotations

import base64
import datetime as dt
import email.utils
import html
import re
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from unremarkable.webget import TIMEOUT, USER_AGENT, get_json


def _get(url: str, tries: int = 2) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read()
        except Exception:  # noqa: BLE001 - one retry for flaky networks
            if i == tries - 1:
                raise
    raise AssertionError


def xkcd() -> dict[str, Any]:
    """Latest comic. The image is embedded as a data: URI so the render needs no network."""
    c = get_json("https://xkcd.com/info.0.json")
    img = None
    for url in (re.sub(r"\.png$", "_2x.png", c["img"]), c["img"]):  # 2x is sharper when it exists
        try:
            img = _get(url)
            break
        except Exception:  # noqa: BLE001
            continue
    if img is None:
        raise RuntimeError("xkcd image unavailable")
    kind = "png" if img[:4] == b"\x89PNG" else "jpeg"
    return {"num": c["num"], "title": c.get("safe_title") or c.get("title", ""), "alt": c.get("alt", ""),
            "src": f"data:image/{kind};base64,{base64.b64encode(img).decode()}"}


def on_this_day(day: dt.date, n: int = 3, lang: str = "en") -> list[dict[str, Any]]:
    d = get_json(f"https://api.wikimedia.org/feed/v1/wikipedia/{lang}/onthisday/selected/{day:%m}/{day:%d}")
    items = sorted(d.get("selected", []), key=lambda x: x.get("year", 0))
    # Spread picks across history rather than taking the n most recent.
    if len(items) > n:
        step = len(items) / n
        items = [items[int(i * step)] for i in range(n)]
    return [{"year": x.get("year"), "text": x.get("text", "")} for x in items]


def _text(el: ET.Element | None) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", (el.text or "") if el is not None else "")).strip()


def _parse_date(el, atom) -> dt.datetime | None:
    """Aware datetime from an RSS <pubDate> or Atom <published>/<updated>; None if missing/unparsable.

    Naive results are treated as UTC so every timestamp is comparable with an aware `now`.
    """
    raw, iso = None, False
    if atom:
        raw = el.findtext(f"{atom}published") or el.findtext(f"{atom}updated")
        iso = True
    if not raw:
        raw = el.findtext("pubDate")
        iso = False
    if not raw:
        return None
    raw = raw.strip()
    try:
        d = dt.datetime.fromisoformat(raw) if iso else email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if d is None:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d


def _nownews(category: int, limit: int) -> list[dict[str, Any]]:
    """Now News JSON API -> [{title, source, published}] with `publishDate` epoch ms (or s) as UTC."""
    data = get_json("https://newsapi1.now.com/pccw-news-api/api/getNewsList",
                    {"category": category, "pageNo": 1, "pageSize": limit})
    items = []
    for n in data or []:
        ts = n.get("publishDate")
        published = None
        if isinstance(ts, (int, float)) and ts > 0:
            seconds = ts / 1000 if ts > 1e11 else ts  # > 1e11 means milliseconds
            try:
                published = dt.datetime.fromtimestamp(seconds, dt.timezone.utc)
            except (OverflowError, OSError, ValueError):  # malformed timestamp -> undated, not fatal
                published = None
        items.append({"title": (n.get("title") or "").strip(), "source": "Now 新聞",
                      "published": published})
    return items


def headlines(feeds: list[dict[str, Any] | str], per_feed: int = 4,
              max_age_hours: int | None = None, now: dt.datetime | None = None) -> list[dict[str, Any]]:
    """[{name, items: [{title, source, published}]}] for each RSS, Atom or Now News feed.

    With `max_age_hours`, items older than the window (or without a parsable timestamp) are
    dropped and the rest sorted newest first; a feed that loads with zero in-window items is
    kept with items == []. A feed that fails to load is skipped; if all fail, the last error
    is raised.
    """
    if now is None:
        now = dt.datetime.now().astimezone()
    window = None if max_age_hours is None else now - dt.timedelta(hours=max_age_hours)
    out, failed = [], None
    for f in feeds:
        f = {"url": f} if isinstance(f, str) else f
        try:
            if f.get("kind") == "nownews":
                name = f.get("name") or "Now 新聞"
                parsed = [(it["title"], it["source"], it["published"])
                          for it in _nownews(int(f.get("category", 119)), max(20, per_feed))]
            else:
                root = ET.fromstring(_get(f["url"]))
                atom = "{http://www.w3.org/2005/Atom}"
                entries = root.findall(".//item") or root.findall(f".//{atom}entry")
                name = f.get("name") or _text(root.find("channel/title")) or _text(root.find(f"{atom}title"))
                parsed = []
                for e in entries:
                    title = _text(e.find("title")) or _text(e.find(f"{atom}title"))
                    source = _text(e.find("source"))
                    if source and title.endswith(" - " + source):  # Google News appends " - Publisher"
                        title = title[: -len(source) - 3]
                    parsed.append((title, source, _parse_date(e, atom)))
        except Exception as e:  # noqa: BLE001 - skip a dead feed, keep the others
            failed = e
            continue
        items: list[dict[str, Any]] = []
        seen: list[set[str]] = []      # word sets of the kept stories (non-empty only)
        titles: set[str] = set()       # exact repeats are always dropped
        for title, source, published in parsed:
            if not title or title in titles:
                continue
            words = set(re.findall(r"\w{4,}", title.lower()))
            # A title without a run of 4+ word characters (short Chinese
            # headlines) has nothing to compare: it is never a duplicate.
            if words and any(len(words & w) >= 0.5 * min(len(words), len(w)) for w in seen):
                continue  # same story from another outlet
            if window is not None and (published is None or published < window):
                continue  # outside the window, or undated: never shown as fresh
            titles.add(title)
            if words:
                seen.append(words)
            items.append({"title": title, "source": source, "published": published})
        if window is not None:
            items.sort(key=lambda it: it["published"], reverse=True)
        out.append({"name": name, "items": items[:per_feed]})
    if failed and not out:
        raise failed
    return out
