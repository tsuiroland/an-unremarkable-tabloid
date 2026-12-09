"""Task 4: daily comic — ordered sources, deterministic pick, 16-grey fit."""
import datetime as dt
import io
import json
import urllib.error
from pathlib import Path
from urllib.parse import urlparse

import pytest
from PIL import Image

from unremarkable.sources import comic

FIX = Path(__file__).parent / "fixtures"
HKT = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime(2026, 12, 8, 17, 30, tzinfo=HKT)  # == 09:30 UTC

CFG = {"comic": {"sources": ["warandpeas", "pdl", "theycantalk", "xkcd"], "max_age_hours": 24}}

WAP_URL = comic.SOURCES["warandpeas"]["url"]
PDL_URL = comic.SOURCES["pdl"]["url"]
TCT_URL = comic.SOURCES["theycantalk"]["url"]
XKCD_URL = comic.SOURCES["xkcd"]["url"]


def _png_bytes(size=(20, 10), color=(200, 50, 50)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _fetch(url):
    """Fixture-backed fetch: feeds by URL, small PNGs for image URLs, OSError otherwise."""
    if url == WAP_URL:
        return (FIX / "comic_warandpeas.xml").read_bytes()
    if url == PDL_URL:
        return (FIX / "comic_pdl.xml").read_bytes()
    if url == XKCD_URL:
        return (FIX / "comic_xkcd.json").read_bytes()
    if url.startswith("https://example.invalid/"):
        return _png_bytes()
    raise urllib.error.URLError(f"no fixture for {url}")


def test_fresh_item_wins():
    """Only warandpeas and pdl reachable: pdl's 2 h-old item is the only fresh one."""
    def fetch(url):
        if url in (WAP_URL, PDL_URL):
            return _fetch(url)
        raise urllib.error.URLError(url)

    p = comic.pick(CFG, NOW, None, fetch)
    assert p is not None
    assert p["source"] == "pdl"
    assert p["url"] == "https://example.invalid/pdl/i0.png"
    assert p["published"] == dt.datetime(2026, 12, 8, 15, 30, tzinfo=HKT)


def test_cycle_is_deterministic_and_skips_last():
    """Only warandpeas reachable (nothing fresh): date-driven cycle, skipping last_url."""
    def fetch(url):
        if url == WAP_URL:
            return _fetch(url)
        raise urllib.error.URLError(url)

    p1 = comic.pick(CFG, NOW, None, fetch)
    p2 = comic.pick(CFG, NOW + dt.timedelta(days=1), None, fetch)
    assert p1["source"] == "warandpeas"
    assert p1["url"] != p2["url"]
    idx = NOW.date().toordinal() % 10
    assert p1["url"] == f"https://example.invalid/wap/i{idx}.png"
    p3 = comic.pick(CFG, NOW, p1["url"], fetch)
    assert p3["url"] == f"https://example.invalid/wap/i{(idx + 1) % 10}.png"


def test_xkcd_fallback_and_date():
    """Only xkcd reachable: one item, published from year/month/day fields."""
    def fetch(url):
        if url == XKCD_URL:
            return _fetch(url)
        raise urllib.error.URLError(url)

    p = comic.pick(CFG, NOW, None, fetch)
    assert p is not None
    assert p["source"] == "xkcd"
    assert p["title"] == "Metacleaner"
    assert p["url"] == "https://example.invalid/xkcd/3334.png"
    assert p["published"] == dt.datetime(2026, 12, 7, tzinfo=dt.timezone.utc)
    assert p["link"] == "https://xkcd.com/3334/"


def test_all_fail_is_none():
    def fetch(url):
        raise urllib.error.URLError(url)

    assert comic.pick(CFG, NOW, None, fetch) is None


def test_prepare_gif_first_frame_and_levels(tmp_path):
    """Animated GIF -> first frame only; every pixel snapped to a multiple of 17."""
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "black").save(
        buf, format="GIF", save_all=True,
        append_images=[Image.new("RGB", (40, 30), "white")], duration=100, loop=0)
    out = comic.prepare(buf.getvalue(), box=(557, 380), out=tmp_path / "comic.png")
    img = Image.open(out)
    assert img.size <= (557, 380)
    levels = {v for _, v in img.getcolors(maxcolors=1 << 16)}
    assert levels <= {k * 17 for k in range(16)}
    assert img.n_frames == 1
    # Frame 1 is black, frame 2 white: the centred content must be black.
    assert img.convert("L").getpixel((278, 190)) == 0


def test_prepare_rejects_garbage_and_oversize(tmp_path):
    with pytest.raises((OSError, ValueError)):
        comic.prepare(b"nope", out=tmp_path / "a.png")
    with pytest.raises(ValueError):
        comic.prepare(b"x" * 11_000_000, out=tmp_path / "b.png")


def test_prepare_preserves_aspect(tmp_path):
    """1000x100 contain-fit -> width 557, height 56 +/- 1, canvas exactly 557x380."""
    data = _png_bytes(size=(1000, 100), color=(100, 100, 100))
    out = comic.prepare(data, box=(557, 380), out=tmp_path / "comic.png")
    img = Image.open(out).convert("L")
    assert img.size == (557, 380)
    # Content grey (snapped to 102) on a white (255) canvas: find its bounding box.
    bbox = img.point(lambda v: 255 if v != 255 else 0).getbbox()
    assert abs((bbox[1] + bbox[3]) / 2 - 190) <= 1, f"content not centred: {bbox}"
    w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    assert w == 557
    assert abs(h - 56) <= 1
    # The 16-level snap is pinned here: grey 100 must come out as round(100/17)*17 = 102.
    assert img.getpixel((278, 150)) == 102


def test_pick_skips_items_without_image():
    """An item whose image URL is missing must never win the pick (it would starve the page)."""
    xml = (b'<?xml version="1.0" encoding="UTF-8"?>\n'
           b'<rss version="2.0"><channel><title>T</title><link>https://example.invalid/</link>'
           b'<item><title>Imageless Fresh Item</title><link>https://example.invalid/a/</link>'
           b'<pubDate>Tue, 08 Dec 2026 16:30:00 +0800</pubDate></item>'
           b'<item><title>Imaged Fresh Item</title><link>https://example.invalid/b/</link>'
           b'<pubDate>Tue, 08 Dec 2026 15:30:00 +0800</pubDate>'
           b'<enclosure url="https://example.invalid/b/i.png" type="image/png"/></item>'
           b'</channel></rss>')
    p = comic.pick(CFG, NOW, None, lambda url: xml)
    assert p is not None
    assert p["url"] == "https://example.invalid/b/i.png"


def test_image_url_fallbacks():
    """media:content and a bare <img> in <description> are found when there is no enclosure."""
    its = {it["title"]: it["url"] for it in comic.items("pdl", _fetch)}
    assert its["Martian Carousel Audit"] == "https://example.invalid/pdl/i4.png"  # media:content
    assert its["Underground Umbrella Repair"] == "https://example.invalid/pdl/i5.png"  # <img> in description


def test_for_page_accepts_relative_base(tmp_path, monkeypatch):
    """A relative base must be resolved before as_uri(), or for_page silently returns None."""
    monkeypatch.chdir(tmp_path)
    p = comic.for_page(CFG, NOW, Path("."), _fetch)
    assert p is not None
    assert p["image"].startswith("file://")
    assert Path(urlparse(p["image"]).path) == tmp_path / "out" / "comic.png"
    last = json.loads((tmp_path / "out" / "comic-last.json").read_text("utf-8"))
    assert last["url"] == p["url"]


def test_for_page_writes_last_json(tmp_path):
    p = comic.for_page(CFG, NOW, tmp_path, _fetch)
    assert p is not None
    assert p["source"] == "pdl"
    last = json.loads((tmp_path / "out" / "comic-last.json").read_text("utf-8"))
    assert last["url"] == p["url"]
    assert p["image"].startswith("file://")
    assert Path(urlparse(p["image"]).path).exists()
    assert (tmp_path / "out" / "comic.png").exists()
