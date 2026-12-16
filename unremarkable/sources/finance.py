"""Hong Kong market quotes: HSI + a configurable basket of HK stocks.

Fetched from Yahoo Finance's chart endpoint (no API key): one request per
symbol, current price + the previous close -> the day change. Refreshed with
every scheduled push (30 min); a dead network falls back to the last cache,
and an empty result hides the widget (the page never blanks).

Display names come from NAMES below; unknown symbols show their ticker.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path
from typing import Any

from unremarkable.sources.extras import _get

API = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1d&interval=1d"
CACHE = "finance-cache.json"

NAMES = {
    "^HSI": "Hang Seng",
    "0008.HK": "PCCW",
    "6823.HK": "HK Telecom",
    "^HSCE": "HSCEI",
    "^HSTECH": "Hang Seng Tech",
    "0700.HK": "Tencent",
    "9988.HK": "Alibaba",
    "0005.HK": "HSBC",
    "1299.HK": "AIA",
    "0001.HK": "CK Hutchison",
    "0002.HK": "CLP Power",
    "0003.HK": "HK & China Gas",
    "0016.HK": "SHK Pinnacle",
    "2318.HK": "Ping An",
    "3690.HK": "Meituan",
    "1810.HK": "Xiaomi",
    "9618.HK": "JD.com",
    "1024.HK": "Kuaishou",
}

DEFAULT_SYMBOLS = ["^HSI", "0008.HK", "6823.HK", "0005.HK", "0700.HK", "9988.HK"]


def _cache_path(base: Path) -> Path:
    return base / "out" / CACHE


def _fetch(sym: str) -> dict[str, Any] | None:
    data = json.loads(_get(API.format(sym=sym)))
    meta = data.get("chart", {}).get("result", [{}])[0].get("meta", {})
    price = meta.get("regularMarketPrice")
    prev = meta.get("chartPreviousClose") or meta.get("previousClose")
    if price is None or prev is None:
        return None
    change = price - prev
    pct = (change / prev * 100) if prev else 0.0
    dp = 2 if price < 10000 else 0
    return {
        "symbol": sym,
        "name": NAMES.get(sym, sym),
        "price": f"{price:,.{dp}f}",
        "up": change >= 0,
        "pct": f"{abs(pct):.2f}%",
    }


def get(cfg: dict, base: Path) -> tuple[list[dict], str] | tuple[None, str]:
    """Returns (rows, "as of" label). Rows empty -> hide the widget."""
    fcfg = cfg.get("finance", {}) if isinstance(cfg, dict) else {}
    symbols = fcfg.get("symbols") or DEFAULT_SYMBOLS
    rows: list[dict] = []
    for sym in symbols:
        try:
            r = _fetch(sym)
        except Exception:  # noqa: BLE001 - one bad symbol must not sink the page
            r = None
        if r:
            rows.append(r)
    stamp = dt.datetime.now().strftime("%H:%M")
    if rows:
        try:
            _cache_path(base).parent.mkdir(parents=True, exist_ok=True)
            _cache_path(base).write_text(
                json.dumps({"rows": rows, "stamp": stamp, "ts": time.time()}), "utf-8")
        except OSError:
            pass
        return rows, stamp
    # offline: serve the last good cache, marked with its age
    try:
        c = json.loads(_cache_path(base).read_text("utf-8"))
        age = int((time.time() - c.get("ts", 0)) / 60)
        return c["rows"], f"{c['stamp']} ({age}m ago)"
    except Exception:  # noqa: BLE001
        return None, ""
