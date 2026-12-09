"""Daily Quotes: {text, author, source}, fetched from the network first.

Order (first hit wins):
  1. the network quote, cached in out/quotes-cache.json keyed by date — one
     fetch per day, and a dead network cannot blank the page
  2. the cache (any date, marked "(cached)")
  3. the local quotes.txt file (the offline fallback)
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Callable

from unremarkable.sources.extras import _get

API_DEFAULT = "https://zenquotes.io/api/random"
SOURCE_DEFAULT = "zenquotes.io"
CACHE = "quotes-cache.json"


def _cache_path(base: Path) -> Path:
    return base / "out" / CACHE


def _read_cache(base: Path) -> dict | None:
    try:
        cache = json.loads(_cache_path(base).read_text("utf-8"))
    except Exception:  # noqa: BLE001 - an unreadable cache is just absent
        return None
    return cache if isinstance(cache, dict) and cache.get("text") else None


def _write_cache(base: Path, entry: dict) -> None:
    path = _cache_path(base)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(entry), "utf-8")
    except Exception:  # noqa: BLE001 - the cache is a luxury, never fatal
        pass


def _entry(text: str, author: str, source: str) -> dict[str, str]:
    return {"text": text.strip(), "author": author.strip(), "source": source}


def get(cfg: dict[str, Any], base: Path, today: dt.date,
        fetch: Callable[[str], bytes] = _get) -> dict[str, str] | None:
    """Today's quote, or None if every source is dead."""
    q_cfg = cfg.get("quotes", {})
    if not q_cfg.get("enabled", True):
        return None

    cache = _read_cache(base)
    if cache and cache.get("date") == today.isoformat():
        return _entry(cache["text"], cache.get("author", ""), cache.get("source", SOURCE_DEFAULT))

    try:
        api = q_cfg.get("api", API_DEFAULT)
        data = json.loads(fetch(api))
        item = data[0] if isinstance(data, list) else data
        text = (item.get("q") or "").strip()
        author = (item.get("a") or "").strip()
        if text:
            source = q_cfg.get("name", SOURCE_DEFAULT)
            _write_cache(base, {"date": today.isoformat(), "text": text, "author": author,
                                 "source": source})
            return _entry(text, author, source)
    except Exception:  # noqa: BLE001 - any network/API failure falls through
        pass

    if cache:
        source = cache.get("source", "cache") + " (cached)"
        return _entry(cache["text"], cache.get("author", ""), source)

    # File fallback: the v1.0 offline source, same shape, source named for it.
    file_path = base / q_cfg.get("file", "quotes.txt")
    if file_path.exists():
        entries = []
        for ln in file_path.read_text("utf-8").splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            text, _, author = ln.partition("|")
            entries.append(_entry(text, author, "quotes.txt"))
        if entries:
            import random
            return random.Random(today.toordinal()).choice(entries)
    return None
