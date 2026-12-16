"""Task 7: the template renders the layout v2 page on every screen.

Integration tests: run the real CLI (`uv run tabloid --dir TMP preview --demo
--no-open --at HH:MM`) in a subprocess, then check the written HTML and PNGs.
In demo mode only weather and air quality are fetched live; the comic, the
headlines and the calendar are sample data (the calendar through the real
collect() path). soft() guarantees the page still renders when a live fetch
fails, so these tests never depend on the network being up. Template-level
tests below render unremarkable.render.html() with a crafted ctx (no browser).
"""

from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
from pathlib import Path

from PIL import Image

from unremarkable import config, data, render

REPO = Path(__file__).resolve().parents[1]
LEVELS = {min(255, round(v / 17) * 17) for v in range(256)}  # 0, 17, ... 255


def make_ctx(**over) -> dict:
    """A minimal render context for template-level tests (no browser, no network).
    Only the keys the template reads; everything else defaults to empty/None."""
    ctx = {
        "cfg": config.merge(config.DEFAULTS, {}),
        "screen": "day", "masthead": "The Tsui Times", "sad": False,
        "now": dt.datetime(2026, 12, 8, 17, 30), "updated": "5:30 PM", "problems": [],
        "weather": None, "aqi": None, "comic": None, "calendar": {},
        "quote": {"text": "Test quote", "author": "Test Author", "source": "test.org"},
        "wifi": {"state": "up", "rssi": None},
        "month": {"name": "December", "year": 2026, "week": 50, "weeks": []},
        "list_day": "today", "list_events": [], "other_line": [],
        "headlines": None, "battery": None,
    }
    ctx.update(over)
    return ctx


def run_preview(tmp_path: Path, at: str, extra: list[str] | None = None) -> Path:
    """`tabloid --dir TMP preview --demo --no-open [--extra] --at HH:MM`; returns TMP/out/demo."""
    cmd = ["uv", "run", "tabloid", "--dir", str(tmp_path), "preview", "--demo", "--no-open"]
    if extra:
        cmd += extra
    cmd += ["--at", at]
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-2000:]
    out = tmp_path / "out" / "demo"
    assert (out / "preview.png").exists(), r.stdout[-2000:]
    return out


def test_preview_geometry(tmp_path):
    out = run_preview(tmp_path, "17:30")
    assert Image.open(out / "preview.png").size == (1872, 1404)
    panel = Image.open(out / "dashboard.png")
    assert panel.size == (1404, 1872)  # rotated for the portrait framebuffer
    assert set(panel.convert("L").tobytes()) <= LEVELS


def test_no_overflow(tmp_path):
    out = run_preview(tmp_path, "17:30")
    page = (out / "dashboard.html").read_text("utf-8")
    m = render.measure(page, 1872, 1404)
    # every column fits its box exactly — no vertical scroll, no overflow
    assert m["cols"], "no .col elements found"
    for scroll, client in m["cols"]:
        assert scroll == client, f"column overflows vertically: {scroll} > {client}"
    # ... and no horizontal overflow either (the 5-day cards must shrink, not
    # push the column wider). .hl headline rows are exempt by design (ellipsis).
    for scroll, client in m["colsw"]:
        assert scroll == client, f"column overflows horizontally: {scroll} > {client}"
    assert m["days"], "no .days grid found (demo weather should be live)"
    dscroll, dclient = m["days"]
    assert dscroll == dclient, f".days grid overflows horizontally: {dscroll} > {dclient}"
    x, y, w, h = m["clock"]
    assert abs(x - 1224) <= 1 and abs(y - 87) <= 1
    assert abs(w - 600) <= 1 and abs(h - 150) <= 1


def test_sections_present(tmp_path):
    out = run_preview(tmp_path, "17:30")
    page = (out / "dashboard.html").read_text("utf-8")
    for el in ("month", "quote", "news", "clock"):
        assert f'id="{el}"' in page, f"missing #{el}"
    # the month head shows the current month and year, e.g. "December 2026"
    now = dt.datetime.now()
    assert now.strftime("%B %Y") in page


def test_every_screen_same_layout(tmp_path):
    # A11: morning/day/night are the same three-column page with the same
    # structural slots — only the masthead greeting changes.
    import re

    pages = {}
    for at in ("09:00", "13:00", "23:00"):
        out = run_preview(tmp_path / at, at)
        pages[at] = (out / "dashboard.html").read_text("utf-8")
    for at, page in pages.items():
        for el in ("month", "news", "quote"):
            assert f'id="{el}"' in page, f"{at}: missing #{el}"
        # the empty-list line is gone entirely; the other-day line is the only one
        assert 'id="list-head"' not in page
        assert "Nothing scheduled" not in page


# --- template-level tests (render.html with a crafted ctx; no browser) -------

def test_footer_power_label():
    # charging -> "USB power, clock ticking"; on battery the footer follows the
    # clock policy: tick_on_battery -> "battery, clock ticking", off ->
    # "battery, deep sleep"; no battery reading -> no power phrase at all.
    page, _, _ = render.html(make_ctx(battery={"level": 82, "charging": True}))
    assert "USB power, clock ticking" in page
    assert "battery, deep sleep" not in page

    cfg_on = config.merge(config.DEFAULTS, {"clock": {"tick_on_battery": True}})
    page, _, _ = render.html(make_ctx(cfg=cfg_on, battery={"level": 82, "charging": False}))
    assert "battery, clock ticking" in page
    assert "battery, deep sleep" not in page

    cfg_off = config.merge(config.DEFAULTS, {"clock": {"tick_on_battery": False}})
    page, _, _ = render.html(make_ctx(cfg=cfg_off, battery={"level": 82, "charging": False}))
    assert "battery, deep sleep" in page
    assert "USB power" not in page

    page, _, _ = render.html(make_ctx(battery=None))
    assert "USB power" not in page
    assert "battery, deep sleep" not in page


def test_quote_panel_states():
    # (a) no quote -> the fallback says so and there is no quote-text
    page, _, _ = render.html(make_ctx(quote=None))
    assert "Nothing to say today" in page
    assert "Test quote" not in page
    # with a quote -> the text, attribution and source are shown
    page, _, _ = render.html(make_ctx(
        quote={"text": "Be the wind", "author": "Jane", "source": "zenquotes.io"}))
    assert "Be the wind" in page
    assert "Jane" in page
    # v2.1: the quote sits at the masthead, author only — the source line
    # (and the old box) gave way to the Hong Kong Markets widget
    assert "zenquotes.io" not in page


def test_wifi_icon_states():
    # up -> full icon, down -> dim icon, no state read -> dotted "off" icon
    page, _, _ = render.html(make_ctx(wifi={"state": "up", "rssi": None}))
    assert 'class="wifi-ic"' in page and 'class="wifi-ic dim"' not in page
    page, _, _ = render.html(make_ctx(wifi={"state": "down", "rssi": None}))
    assert 'class="wifi-ic dim"' in page
    page, _, _ = render.html(make_ctx(wifi={"state": "", "rssi": None}))
    assert 'class="wifi-ic off"' in page
    page, _, _ = render.html(make_ctx(wifi=None))
    assert "<svg class=\"wifi-ic" not in page


def test_empty_feed_message():
    # (b) a feed that loaded with zero in-window items says so
    page, _, _ = render.html(make_ctx(headlines=[{"name": "CNN", "items": []}]))
    assert "Nothing in the past 3 h" in page


def test_calendar_states():
    # (c) the calendar section renders even with nothing configured (no
    # "No calendar configured" text, no empty-list line) — the list is just
    # absent until there is something to show.
    page, _, _ = render.html(make_ctx(calendar=None, list_events=[]))
    assert "No calendar configured" not in page
    assert "Nothing scheduled" not in page
    assert 'id="list-head"' not in page
    assert 'id="month"' in page
    page, _, _ = render.html(make_ctx(calendar={}, list_events=[]))
    assert "Nothing scheduled" not in page
    assert 'id="month"' in page
    # with events, the list rows render
    page, _, _ = render.html(make_ctx(calendar={}, list_events=[
        {"time": "09:30", "all_day": False, "title": "Standup"}]))
    assert "Standup" in page


def test_month_cells():
    # (d) dots cap at four, holidays get .hol, out-of-month days get .out
    cell = lambda **kw: {"day": 1, "date": None, "in_month": True, "today": False,
                         "holiday": False, "events": 0, **kw}
    weeks = [[cell(day=1, events=6), cell(day=2, holiday=True), cell(day=3, in_month=False)]]
    page, _, _ = render.html(make_ctx(month={"name": "December", "year": 2026,
                                             "week": 50, "weeks": weeks}))
    dots = re.findall(r'class="dots">(●+)<', page)
    assert dots == ["●●●●"], f"six events must show exactly four dots, got {dots}"
    assert 'class="cell hol"' in page
    assert 'class="cell out"' in page


def test_lowbattery_screen(tmp_path):
    # (e) a low battery renders the charge-me screen instead of the dashboard
    out = run_preview(tmp_path, "17:30", extra=["--battery", "5"])
    page = (out / "dashboard.html").read_text("utf-8")
    assert "I need a charge" in page
    assert 'id="month"' not in page  # the three-column layout is replaced


def test_trim_script_fires(tmp_path):
    # (f) the trim order of layout.md §6: overloading the LAST feed makes the
    # script drop rows from it (and only from it) until the column fits again,
    # the weather column: quote box (attr/AQI line dropped when overflowing).
    import tempfile

    from playwright.sync_api import sync_playwright

    out = run_preview(tmp_path, "17:30")
    page_html = (out / "dashboard.html").read_text("utf-8")
    last_feed_rows = ("() => { const f = [...document.querySelectorAll('#news .feed')];"
                      " return f[f.length - 1].querySelectorAll('.hl:not(.none)').length; }")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "d.html"
        src.write_text(page_html, "utf-8")
        with sync_playwright() as p:
            browser = p.chromium.launch()
            pg = browser.new_page(viewport={"width": 1872, "height": 1404},
                                  device_scale_factor=1)
            pg.goto(src.as_uri())
            pg.evaluate("document.fonts.ready")
            pg.wait_for_selector("body[data-ready]", timeout=10_000)
            # the pinned panel at the bottom of the weather column (v2.1: the
            # finance box, or the fallback quote box without market data)
            assert pg.evaluate("!!document.querySelector('.quote-box')")
            before = pg.evaluate(last_feed_rows)
            # ... 25 extra long rows into the LAST feed ...
            pg.evaluate("""() => {
              const f = [...document.querySelectorAll('#news .feed')];
              const last = f[f.length - 1];
              for (let i = 0; i < 25; i++) {
                const d = document.createElement('div');
                d.className = 'hl';
                d.textContent = 'A very long headline row injected to force the news column to overflow';
                last.appendChild(d);
              }
            }""")
            assert pg.evaluate(last_feed_rows) == before + 25
            # ... then the trim runs: rows go from the bottom of the last feed ...
            pg.evaluate("window.__trim()")
            after = pg.evaluate(last_feed_rows)
            assert after < 25, f"the last feed should be trimmed below the injected 25, got {after}"
            # ... until the weather and news columns fit again
            fits = pg.evaluate("""() => {
              const wx = document.querySelector('.wx'), news = document.querySelector('#news');
              return [wx.scrollHeight, wx.clientHeight, news.scrollHeight, news.clientHeight];
            }""")
            assert fits[0] == fits[1], f"weather column overflows after trim: {fits}"
            assert fits[2] == fits[3], f"news column overflows after trim: {fits}"
            # the pinned panel survives the trim (the weather column fits);
            # v2.1: it holds the Hong Kong Markets widget (or the fallback box)
            assert pg.evaluate("!!document.querySelector('.quote-box')")
            browser.close()

def test_hourly_labels_are_two_digits():
    """Hourly labels are 24-hour two-character strings ("06", "22"): nothing in
    the ten-cell strip can wrap the way "10 AM" did and push icons out of line."""
    assert data.fmt_hour(dt.datetime(2026, 12, 9, 9)) == "09"
    assert data.fmt_hour(dt.datetime(2026, 12, 9, 22)) == "22"
    assert data.fmt_hour(dt.datetime(2026, 12, 9, 0)) == "00"


def test_hourly_strip_labels_do_not_wrap(tmp_path):
    out = run_preview(tmp_path, "09:00")
    page = (out / "dashboard.html").read_text()
    labels = re.findall(r'<div class="t">([^<]*)</div>', page)
    assert labels, f"hourly strip missing although weather is fetched live: {page.count('Weather unavailable')} problems"
    assert all(re.fullmatch(r"\d{2}", lab) for lab in labels), labels


def test_notes_geometry_written(tmp_path):
    """[pen] on -> notes.json carries the quadrant + chips in PANEL coordinates."""
    out = run_preview(tmp_path, "13:00")
    nj = out / "notes.json"
    assert nj.exists(), "pen notes enabled but notes.json missing"
    data = json.loads(nj.read_text("utf-8"))
    q, chips = data["quadrant"], data["chips"]
    # panel coords: portrait 1404x1872, all values inside the panel
    for rect in [q] + list(chips.values()):
        assert 0 <= rect["x"] and rect["x"] + rect["w"] <= 1404, rect
        assert 0 <= rect["y"] and rect["y"] + rect["h"] <= 1872, rect
        assert rect["w"] > 0 and rect["h"] > 0, rect
    assert set(chips) == {"draw", "undo", "clear", "erase", "refresh"}
    bar = data["notes_bar"]
    # v2.1: the refresh chip lives in the footer, outside the notes bar
    bar_chips = {k: c for k, c in chips.items() if k != "refresh"}
    assert bar["x"] <= min(c["x"] for c in bar_chips.values())
    assert bar["x"] + bar["w"] >= max(c["x"] + c["w"] for c in bar_chips.values())
    assert bar["y"] <= min(c["y"] for c in chips.values())
    assert bar["y"] + bar["h"] >= max(c["y"] + c["h"] for c in chips.values())
    # the quadrant is the big writing band (landscape: wide), chips are small
    assert q["w"] > 600, f"quadrant too small: {q}"
    assert all(c["w"] * c["h"] < q["w"] * q["h"] / 2 for c in chips.values()), chips
