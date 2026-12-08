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


def make_glyphs(size: int, out: Path) -> tuple[Path, int, int]:
    """Render the glyph atlas (Task 8): one row of 11 cells — '0'..'9' and ':'
    — each `size` px tall, in Fraunces 700 at font-size `size`. The element
    screenshot of #glyphs is saved as an 8-bit greyscale PNG; each cell is
    `cw = width // 11` px wide and `ch = height` px tall. Returns
    (out, cw, ch)."""
    pkg = resources.files("unremarkable")
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(pkg / "templates")),
                             autoescape=jinja2.select_autoescape(["html"]))
    tpl = env.get_template("glyphs.html")
    fonts = Path(str(pkg / "fonts")).resolve().as_uri()
    page_html = tpl.render(size=size, fonts=fonts)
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
            page = browser.new_page(viewport={"width": size * 12, "height": size + 20},
                                    device_scale_factor=1)
            page.goto(src.as_uri())
            page.evaluate("document.fonts.ready")
            page.wait_for_selector("body[data-ready]", timeout=10_000)
            out.parent.mkdir(parents=True, exist_ok=True)
            page.locator("#glyphs").screenshot(path=str(out))
            browser.close()
        img = Image.open(out)
        w, h = img.size
    img.convert("L").save(out, optimize=True)  # 8-bit greyscale PNG
    img = Image.open(out)
    w, h = img.size
    return out, w // 11, h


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

    shot = screenshot(page_html, w, h, on_page=probe)
    preview = out_dir / "preview.png"  # as you'd see it on the wall
    shot.point(lambda v: round(v / 17) * 17).save(preview, optimize=True)
    panel = out_dir / "dashboard.png"  # as the framebuffer wants it
    to_panel(shot, ctx["cfg"]).save(panel, optimize=True)
    (out_dir / "dashboard.html").write_text(page_html, "utf-8")

    # Task 8: clock geometry for the tablet daemon — the #clock rect in panel
    # coordinates, the computed font size, and the glyph atlas.
    cfg = ctx["cfg"]
    if geom.get("clock") and geom.get("font_size"):
        landscape = cfg["dashboard"]["orientation"] == "landscape"
        rotate = int(cfg["dashboard"].get("rotate", 90)) if landscape else 0
        x, y, pw, ph = to_panel_rect(tuple(geom["clock"]), rotate, w, h)
        size = int(geom["font_size"])
        _, cw, ch = make_glyphs(size, out_dir / "clock-glyphs.png")
        (out_dir / "clock.json").write_text(
            json.dumps({"x": x, "y": y, "w": pw, "h": ph, "size": size,
                        "cw": cw, "ch": ch, "waveform": cfg["clock"]["waveform"]},
                       indent=2) + "\n", "utf-8")
    return panel, preview
