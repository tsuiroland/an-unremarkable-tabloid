"""HTML -> PNG at the panel's exact size, converted to the panel's 16 greys."""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
from importlib import resources
from pathlib import Path
from typing import Any

import jinja2
from PIL import Image

PANEL_W, PANEL_H = 1404, 1872  # reMarkable 1 and 2, portrait, 226 dpi
CLOCK_CHARS = 5  # "HH:MM" is five glyph cells: four digits and the colon
CLOCK_GLYPHS = "0123456789:"  # atlas cells for the clock, in atlas order
STATUS_GLYPHS = "aslepwkenubtry·% 0123456789"  # cells for the daemon's sleeping/awake word


def _round_half_up(v: float) -> int:
    """Round to nearest int, halves up (toward +inf): 0.5 -> 1, 1.5 -> 2."""
    return int(math.floor(v + 0.5))


def to_panel_rect(rect: tuple[float, float, float, float], rotate: int,
                  page_w: int, page_h: int) -> tuple[int, int, int, int]:
    """Map a page rect (x, y, w, h) to panel coordinates after PIL rotate(rotate, expand=True).

    PIL's rotate is counter-clockwise, so:
    - 90:  (y, page_w - x - w, h, w)
    - 270: (page_h - y - h, x, h, w)
    - 180: (page_w - x - w, page_h - y - h, w, h)
    - 0:   identity

    Returns (x, y, w, h) as ints, rounding half up.
    """
    x, y, w, h = rect
    rotate = int(rotate) % 360
    if rotate == 90:
        return (_round_half_up(y), _round_half_up(page_w - x - w),
                _round_half_up(h), _round_half_up(w))
    elif rotate == 270:
        return (_round_half_up(page_h - y - h), _round_half_up(x),
                _round_half_up(h), _round_half_up(w))
    elif rotate == 180:
        return (_round_half_up(page_w - x - w), _round_half_up(page_h - y - h),
                _round_half_up(w), _round_half_up(h))
    else:  # 0 or any multiple of 360
        return (_round_half_up(x), _round_half_up(y),
                _round_half_up(w), _round_half_up(h))


def html(ctx: dict[str, Any]) -> tuple[str, int, int]:
    cfg = ctx["cfg"]
    landscape = cfg["dashboard"]["orientation"] == "landscape"
    w, h = (PANEL_H, PANEL_W) if landscape else (PANEL_W, PANEL_H)
    pkg = resources.files("unremarkable")
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(pkg / "templates")),
                             autoescape=jinja2.select_autoescape(["html"]))
    tpl = env.get_template(cfg["dashboard"].get("template", "dashboard.html"))
    fonts = Path(str(pkg / "fonts")).resolve().as_uri()
    return tpl.render(**ctx, width=w, height=h, fonts=fonts,
                      orientation="landscape" if landscape else "portrait"), w, h


def screenshot(page_html: str, w: int, h: int, on_page=None) -> Image.Image:
    """Render `page_html` at (w, h) and return the 8-bit grey shot. `on_page(page)`
    runs after the page is ready (fonts + body[data-ready]) and before the shot —
    measure() uses it to probe geometry in the same browser session."""
    from playwright.sync_api import Error, sync_playwright

    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "dashboard.html"
        src.write_text(page_html, "utf-8")
        png = Path(tmp) / "shot.png"
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Error as e:
                if "Executable doesn't exist" not in str(e):
                    raise
                print("First run: downloading the headless browser (one time)...", file=sys.stderr)
                subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
                browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
            page.goto(src.as_uri())
            page.evaluate("document.fonts.ready")
            page.wait_for_selector("body[data-ready]", timeout=10_000)
            if on_page:
                on_page(page)
            page.screenshot(path=str(png))
            browser.close()
        return Image.open(png).convert("L")


def measure(page_html: str, w: int, h: int) -> dict[str, Any]:
    """Geometry probe (Task 7, extended in Task 8 and the Task 7 fix pass):
    the #clock bounding box, its computed font-size, and each .col's
    scrollHeight/clientHeight (vertical) and scrollWidth/clientWidth
    (horizontal), plus the 5-day .days grid's horizontal fit — all measured in
    the same ready-state as screenshot() (fonts loaded, body[data-ready] set).
    Returns {'clock': [x, y, w, h], 'font_size': int,
    'cols': [[scrollH, clientH], ...], 'colsw': [[scrollW, clientW], ...],
    'days': [scrollW, clientW] | None, 'html': page_html}."""
    result: dict[str, Any] = {}

    def probe(page) -> None:
        box = page.locator("#clock").bounding_box()
        result["clock"] = [box["x"], box["y"], box["width"], box["height"]] if box else None
        result["font_size"] = page.evaluate(
            "() => parseInt(getComputedStyle(document.querySelector('#clock')).fontSize, 10)")
        result["cols"] = page.evaluate(
            "() => [...document.querySelectorAll('.col')].map(c => [c.scrollHeight, c.clientHeight])")
        result["colsw"] = page.evaluate(
            "() => [...document.querySelectorAll('.col')].map(c => [c.scrollWidth, c.clientWidth])")
        result["days"] = page.evaluate(
            "() => { const d = document.querySelector('.days');"
            " return d ? [d.scrollWidth, d.clientWidth] : null; }")

    screenshot(page_html, w, h, on_page=probe)
    return {**result, "html": page_html}


def ink_band(img: Image.Image, pad: int = 3) -> tuple[int, int]:
    """Rows [top, bottom) of `img` that hold ink (grey < 128), widened by `pad`
    and clipped to the image. Used to trim the glyph atlas to the digits' ink."""
    g = img.convert("L")
    w, h = g.size
    px = g.load()
    assert px is not None
    top, bottom = h, 0
    for y in range(h):
        for x in range(w):
            v = px[x, y]
            if isinstance(v, tuple):
                v = v[0]
            if v < 128:
                top, bottom = min(top, y), max(bottom, y + 1)
                break
    if bottom <= top:
        return 0, h
    return max(0, top - pad), min(h, bottom + pad)


def make_glyphs(size: int, out: Path, chars: str,
                font: tuple[str, int] = ("Fraunces", 700),
                line_h: float | None = None, color: str = "#000",
                span_css: str = "width: 1ch; text-align: center;") -> tuple[Path, int, int, int, int, list[int]]:
    """Render the glyph atlas (Task 8): one row of cells — one per character of
    `chars` — in `font` at font-size `size` px inside a `line_h` px line box
    (default: the font size). `span_css` places the characters: the default
    gives the clock its uniform centred 1ch cells; prose atlases pass an empty
    string and keep each letter's natural advance. The element screenshot of
    #glyphs is trimmed to the ink band (plus 3 px) so the tablet's tick never
    repaints page decoration above or below the digits, and saved as an 8-bit
    greyscale PNG in `color`. Returns (out, cw, ch, band_top, ncells, adv)
    where cw = width // ncells (uniform-cell atlases only), band_top is the
    band's offset inside the `line_h` px line box, and adv[i] is character
    i's advance in px; the advances sum to the image width."""
    pkg = resources.files("unremarkable")
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(pkg / "templates")),
                             autoescape=jinja2.select_autoescape(["html"]))
    tpl = env.get_template("glyphs.html")
    fonts = Path(str(pkg / "fonts")).resolve().as_uri()
    page_html = tpl.render(size=size, fonts=fonts, chars=chars,
                           font_family=font[0], font_weight=font[1],
                           line_h=line_h if line_h is not None else size,
                           glyph_color=color, span_css=span_css)
    # One browser session: render the page, then element-shot #glyphs.
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "glyphs.html"
        src.write_text(page_html, "utf-8")
        from playwright.sync_api import Error, sync_playwright

        with sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Error as e:
                if "Executable doesn't exist" not in str(e):
                    raise
                print("First run: downloading the headless browser (one time)...", file=sys.stderr)
                subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
                browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": size * (len(chars) + 2),
                                              "height": int(max(size, line_h or size)) + 20},
                                    device_scale_factor=1)
            page.goto(src.as_uri())
            page.evaluate("document.fonts.ready")
            page.wait_for_selector("body[data-ready]", timeout=10_000)
            out.parent.mkdir(parents=True, exist_ok=True)
            page.locator("#glyphs").screenshot(path=str(out))
            # Per-character advances, cumulative-rounded so they sum to the
            # image width exactly (the daemon blits by these offsets).
            floats = page.evaluate(
                "[...document.querySelectorAll('#glyphs span')]"
                ".map(s => s.getBoundingClientRect().width)")
            browser.close()
    img = Image.open(out).convert("L")
    top, bottom = ink_band(img)
    band_top = top
    img = img.crop((0, top, img.size[0], bottom))
    img.save(out, optimize=True)  # 8-bit greyscale PNG
    w, h = img.size
    cum, adv = 0, []
    for fw in floats:
        nxt = cum + int(round(fw))
        adv.append(nxt - cum)
        cum = nxt
    if cum != w and adv:  # make the advances sum to the image exactly
        adv[-1] += w - cum
    return out, w // len(chars), h, band_top, len(chars), adv


def to_panel(img: Image.Image, cfg: dict[str, Any]) -> Image.Image:
    if cfg["dashboard"]["orientation"] == "landscape":
        img = img.rotate(int(cfg["dashboard"].get("rotate", 90)), expand=True)
    if img.size != (PANEL_W, PANEL_H):
        raise ValueError(f"rendered {img.size}, expected {(PANEL_W, PANEL_H)}")
    # Snap to the 16 levels the panel can show, so what you preview is what you get.
    return img.point(lambda v: round(v / 17) * 17)


def render(ctx: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    page_html, w, h = html(ctx)
    out_dir.mkdir(parents=True, exist_ok=True)
    # One browser session for the shot and the clock geometry probe (Task 8).
    geom: dict[str, Any] = {}

    def probe(page) -> None:
        box = page.locator("#clock").bounding_box()
        geom["clock"] = [box["x"], box["y"], box["width"], box["height"]] if box else None
        geom["font_size"] = page.evaluate(
            "() => parseInt(getComputedStyle(document.querySelector('#clock')).fontSize, 10)")
        # v3.0-D4: the phrase box becomes the #power slot (the daemon draws
        # the power segment into it); the status word sits right after it.
        pbox = page.locator("#power").bounding_box()
        geom["power"] = [pbox["x"], pbox["y"], pbox["width"], pbox["height"]] if pbox else None
        sbox = page.locator("#status").bounding_box()
        geom["status"] = [sbox["x"], sbox["y"], sbox["width"], sbox["height"]] if sbox else None
        geom["status_font_size"] = page.evaluate(
            "() => { const e = document.querySelector('#status');"
            " return e ? parseInt(getComputedStyle(e).fontSize, 10) : 0; }")
        geom["footer_line_h"] = page.evaluate(
            "() => parseFloat(getComputedStyle(document.querySelector('footer')).lineHeight)")
        # Ink metrics of the footer face at the footer size: the daemon aligns the
        # word's ink top with the phrase's ink top through these (see h_css below).
        # Await the webfonts first: a fallback face would report the wrong ascent.
        # Pen-notes geometry (item 6): the calendar quadrant above the chip bar,
        # plus each chip, in PAGE coordinates — mapped to panel coords below.
        # Only on screens that have the calendar column at all (lowbattery does
        # not): checking presence first avoids a 30 s locator timeout there.
        if page.evaluate("!!document.querySelector('.notes-col') && !!document.querySelector('#notesbar')"):
            cal = page.locator(".notes-col").bounding_box()
            bar = page.locator("#notesbar").bounding_box()
            if cal and bar and bar["y"] > cal["y"]:
                geom["notes_quad_page"] = [cal["x"], cal["y"], cal["width"], bar["y"] - cal["y"] - 6]
                geom["notes_bar_page"] = [bar["x"], bar["y"], bar["width"], bar["height"]]
                chips = {}
                for name in ("draw", "undo", "clear", "erase"):
                    b = page.locator(f"#chip-{name}").bounding_box()
                    if b:
                        chips[name] = [b["x"], b["y"], b["width"], b["height"]]
                # the footer refresh button joins the same tap-chip mechanism
                b = page.locator("#btn-refresh").bounding_box()
                if b:
                    chips["refresh"] = [b["x"], b["y"], b["width"], b["height"]]
                geom["notes_chips_page"] = chips
        geom["ink"] = page.evaluate("""() => document.fonts.ready.then(() => {
            const c = document.createElement('canvas').getContext('2d');
            const fs = parseFloat(getComputedStyle(document.querySelector('footer')).fontSize);
            c.font = '500 ' + fs + 'px Inter';
            const m = c.measureText('sleeping');
            return [m.actualBoundingBoxAscent, m.actualBoundingBoxDescent];
        })""")

    shot = screenshot(page_html, w, h, on_page=probe)
    preview = out_dir / "preview.png"  # as you'd see it on the wall
    shot.point(lambda v: round(v / 17) * 17).save(preview, optimize=True)
    panel = out_dir / "dashboard.png"  # as the framebuffer wants it
    to_panel(shot, ctx["cfg"]).save(panel, optimize=True)
    (out_dir / "dashboard.html").write_text(page_html, "utf-8")

    # Task 8: clock geometry for the tablet daemon. The rect pushed is the box
    # of the five glyph cells (ink-tight: the atlas is trimmed to the digits'
    # ink band), not the whole #clock box — so a minute tick never repaints the
    # header rule that crosses the lower part of that box.
    cfg = ctx["cfg"]
    if geom.get("clock") and geom.get("font_size"):
        landscape = cfg["dashboard"]["orientation"] == "landscape"
        rotate = int(cfg["dashboard"].get("rotate", 90)) if landscape else 0
        size = int(geom["font_size"])
        _, cw, ch, band_top, _, _adv = make_glyphs(size, out_dir / "clock-glyphs.png", CLOCK_GLYPHS)
        bx, by, bw, bh = geom["clock"]
        n = CLOCK_CHARS
        # The template starts the cells at (bw - n*cw + 1) // 2 into the box
        # (38 px for a 600 px box and 105 px cells); the line box is `bh` tall.
        x0 = round(bx + (bw - n * cw + 1) // 2)
        y0 = round(by + band_top * bh / size)
        cells = (x0, y0, n * cw, round(ch * bh / size))
        cx, cy, pw, ph = to_panel_rect(cells, rotate, w, h)
        # tick_on_battery: true = every minute, false = off, N = every N
        # minutes on battery (v3.0 battery-refresh: "battery at the clock for
        # every 15mins" -> 15). Kept as bool for back-compat but the daemon
        # reads tick_battery_minutes.
        tab = cfg["clock"].get("tick_on_battery", True)
        if isinstance(tab, bool):
            battery_minutes = 1 if tab else 0
        else:
            battery_minutes = int(tab)
        cj: dict[str, Any] = {"x": cx, "y": cy, "w": pw, "h": ph, "size": size,
                             "cw": cw, "ch": ch, "waveform": cfg["clock"]["waveform"],
                             "tick_on_battery": bool(battery_minutes > 0),
                             "tick_battery_minutes": battery_minutes,
                             "power_button_sleep": bool(cfg["tablet"].get("power_button_sleep", False))}
        # The sleeping/awake word the daemon draws into the footer slot (#status),
        # right after the power phrase. Same ink-tight band trick as the clock.
        sfont = int(geom.get("status_font_size") or 0)
        if geom.get("status") and sfont:
            # The footer's own face, size and line box, in the footer's colour, so
            # the daemon-drawn word reads as part of the sentence. Placed 1:1 (no
            # scaling): the slot box and the atlas share one line box.
            lh = float(geom.get("footer_line_h") or 0) or sfont * 1.25
            # Uniform 1ch cells: the daemon's verified blit path. Proportional
            # advances are a v2.0 follow-up (docs/specs/...-v2.md).
            # 19px cells: at least the widest glyph of the two words ('w'), so
            # letters never collide; 7 cells = 133px, the slot's template width.
            _, scw, sch, sband, ncell, _adv = make_glyphs(sfont, out_dir / "status-glyphs.png",
                                                          STATUS_GLYPHS, font=("Inter", 500),
                                                          line_h=lh, color="#3a3a3a",
                                                          span_css="width: 19px; text-align: center;")
            # Baseline-exact placement: the phrase's content box bottom is the
            # baseline + font descent; the word's ink top is asc above the same
            # baseline. Both from measured boxes and canvas ink metrics, so the
            # word sits on the phrase's line instead of near it.
            asc, desc = (geom.get("ink") or [0, 0])
            pb = geom.get("power")
            if pb:
                baseline = pb[1] + pb[3] - desc
                x0 = pb[0] + pb[2] + 10  # the gap after the power slot
                y0 = baseline - asc
            else:
                sx, sy, sw, sh = geom["status"]
                x0, y0 = sx, sy + sband
            scells = (x0, y0, 7 * scw, sch)
            px, py, pw2, ph2 = to_panel_rect(scells, rotate, w, h)
            cj["status"] = {"x": px, "y": py, "w": pw2, "h": ph2}
            cj["status_cw"], cj["status_ch"] = scw, sch
            # v3.0-D4: the power segment — horizontal cells inside the
            # reserved slot, baseline-exact like the status word. The slot is
            # sized for the longest word ("Battery · NN%", 12 cells).
            pw_box = geom.get("power")
            if pw_box and sfont:
                cx0 = pw_box[0] + 2
                cy0 = (pw_box[1] + pw_box[3] - desc) - asc
                pcells = (cx0, cy0, 14 * scw, sch)
                ppx, ppy, ppw, pph = to_panel_rect(pcells, rotate, w, h)
                cj["footer"] = {
                    "power_rect": [ppx, ppy, ppw, pph],
                    "cw": scw,
                    "ch": sch,
                    "cols": 14,
                }
        (out_dir / "clock.json").write_text(json.dumps(cj, indent=2) + "\n", "utf-8")
    # notes.json (item 6): quadrant + chips in PANEL coordinates for the
    # tabloid-notes daemon. Written when [pen] is enabled and both boxes measured.
    if cfg.get("pen", {}).get("enabled", True) and geom.get("notes_quad_page"):
        q = geom["notes_quad_page"]
        qx, qy, qw, qh = to_panel_rect(tuple(q), rotate, w, h)
        chips = {}
        for name, page_rect in geom.get("notes_chips_page", {}).items():
            cx, cy, cw2, ch2 = to_panel_rect(tuple(page_rect), rotate, w, h)
            chips[name] = {"x": cx, "y": cy, "w": cw2, "h": ch2}
        nj = {"quadrant": {"x": qx, "y": qy, "w": qw, "h": qh}, "chips": chips}
        if geom.get("notes_bar_page"):
            bx, by, bw, bh = to_panel_rect(tuple(geom["notes_bar_page"]), rotate, w, h)
            nj["notes_bar"] = {"x": bx, "y": by, "w": bw, "h": bh}
        (out_dir / "notes.json").write_text(json.dumps(nj, indent=2) + "\n", "utf-8")
    return panel, preview
