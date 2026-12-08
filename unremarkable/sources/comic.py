"""Task 4: the daily comic — ordered sources, deterministic per-day pick, 16-grey fit.

Sources in configured order; per source parse RSS (title, pubDate, first image URL from
`enclosure` / `media:content` / `<img>` in the content) or XKCD's JSON. The first source
with an item published within `max_age_hours` wins (its newest fresh item); otherwise the
first source with any items cycles by `now.date().toordinal() % len(items)`, skipping the
URL recorded in `out/comic-last.json`. The image is downloaded, capped at 10 MB, GIF ->
first frame, converted to 16 greys, contain-fitted inside 557x300 on a white canvas.
"""

from __future__ import annotations

import datetime as dt
import html
import io
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from unremarkable.sources.extras import _get, _parse_date, _text

SOURCES: dict[str, dict[str, str]] = {
    "warandpeas": {"url": "https://warandpeas.com/feed/", "kind": "rss"},
    "pdl": {"url": "https://poorlydrawnlines.com/feed/", "kind": "rss"},
    "theycantalk": {"url": "https://theycantalk.com/rss", "kind": "rss"},
    "xkcd": {"url": "https://xkcd.com/info.0.json", "kind": "xkcd"},
}

_MRSS = "{http://search.yahoo.com/mrss/}"
_CONTENT_ENCODED = "{http://purl.org/rss/1.0/modules/content/}encoded"
_IMG_SRC = re.compile(r"<img[^>]+src=[\"']([^\"']+)[\"']", re.I)

MAX_BYTES = 10_000_000
LEVELS = [min(255, round(v / 17) * 17) for v in range(256)]  # 16 grey levels: 0, 17, ... 255


def _image_url(item: ET.Element) -> str | None:
    """First image URL of an RSS item: image enclosure, then media:content, then <img src>."""
    for enc in item.findall("enclosure"):
        if (enc.get("type") or "").lower().startswith("image") and enc.get("url"):
            return enc.get("url")
    media = item.find(f"{_MRSS}content")
    if media is not None and media.get("url"):
        return media.get("url")
    for tag in (_CONTENT_ENCODED, "description"):
        el = item.find(tag)
        if el is not None and el.text:
            m = _IMG_SRC.search(el.text)
            if m:
                return html.unescape(m.group(1))
    return None


def items(source: str, fetch: Callable[[str], bytes] = _get) -> list[dict[str, Any]]:
    """[{title, url, link, published}] for one source, in feed order; `url` is the image URL."""
    spec = SOURCES[source]
    raw = fetch(spec["url"])
    if spec["kind"] == "xkcd":
        c = json.loads(raw)
        published = dt.datetime(int(c["year"]), int(c["month"]), int(c["day"]),
                                tzinfo=dt.timezone.utc)
        return [{"title": c.get("safe_title") or c.get("title", ""), "url": c["img"],
                 "link": f"https://xkcd.com/{c['num']}/", "published": published}]
    root = ET.fromstring(raw)
    out = []
    for it in root.findall(".//item"):
        out.append({"title": _text(it.find("title")),
                    "url": _image_url(it) or "",
                    "link": _text(it.find("link")),
                    "published": _parse_date(it, None)})
    return out


def pick(cfg: dict, now: dt.datetime, last_url: str | None,
         fetch: Callable[[str], bytes] = _get) -> dict | None:
    """Today's comic: first source with a fresh item (newest wins), else a deterministic cycle."""
    comic_cfg = cfg.get("comic", {})
    window = now - dt.timedelta(hours=comic_cfg.get("max_age_hours", 24))
    fallback: tuple[str, list[dict]] | None = None
    for source in comic_cfg.get("sources", []):
        try:
            its = [it for it in items(source, fetch) if it["url"]]
        except Exception:  # noqa: BLE001 - a dead source must not kill the page
            continue
        if not its:
            continue
        fresh = [it for it in its if it["published"] is not None and it["published"] >= window]
        if fresh:
            best = max(fresh, key=lambda it: it["published"])
            return {"source": source, **best}
        if fallback is None:
            fallback = (source, its)
    if fallback is None:
        return None
    source, its = fallback
    idx = now.date().toordinal() % len(its)
    if its[idx]["url"] == last_url:  # same comic as yesterday -> move on (wrapping)
        idx = (idx + 1) % len(its)
    return {"source": source, **its[idx]}


def prepare(data: bytes, box: tuple[int, int] = (557, 300), out: Path = Path("out/comic.png")) -> Path:
    """Bytes -> PNG fitted inside `box`: first frame, 16 greys, contain, centred on white."""
    if len(data) > MAX_BYTES:
        raise ValueError(f"comic image is {len(data)} bytes, over the {MAX_BYTES} byte cap")
    img = Image.open(io.BytesIO(data))  # animated GIF: this is already frame 0
    img = img.convert("L").point(LEVELS)
    w, h = box
    scale = min(w / img.width, h / img.height)
    nw, nh = max(1, int(img.width * scale)), max(1, int(img.height * scale))
    img = img.resize((nw, nh), Image.NEAREST)  # NEAREST keeps the snapped levels exact
    canvas = Image.new("L", box, 255)
    canvas.paste(img, ((w - nw) // 2, (h - nh) // 2))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, format="PNG")
    return out


def for_page(cfg: dict, now: dt.datetime, base: Path,
             fetch: Callable[[str], bytes] = _get) -> dict | None:
    """Pick, download and fit today's comic under `base/out`; never raises."""
    try:
        base = Path(base).resolve()  # as_uri() needs an absolute path
        out_dir = base / "out"
        out_dir.mkdir(parents=True, exist_ok=True)
        last_path = out_dir / "comic-last.json"
        last_url = None
        if last_path.exists():
            last_url = json.loads(last_path.read_text("utf-8")).get("url")
        chosen = pick(cfg, now, last_url, fetch)
        if chosen is None:
            return None
        data = fetch(chosen["url"])
        img_path = prepare(data, out=out_dir / "comic.png")
        last_path.write_text(json.dumps({"url": chosen["url"]}), "utf-8")
        return {**chosen, "image": img_path.as_uri()}
    except Exception:  # noqa: BLE001 - any failure means "no comic today"
        return None
