"""Task 8: clock geometry — panel rect mapping, glyph atlas, clock.json."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from unremarkable import render


def test_to_panel_rect_rotations():
    """(100,200,50,40) on 1872x1404: 90 -> (200,1722,40,50); 270 -> (1164,100,40,50);
    180 -> (1722,1164,50,40); 0 -> identity."""
    rect = (100, 200, 50, 40)
    page_w, page_h = 1872, 1404

    # 90: (y, page_w - x - w, h, w) = (200, 1872-100-50, 40, 50) = (200, 1722, 40, 50)
    assert render.to_panel_rect(rect, 90, page_w, page_h) == (200, 1722, 40, 50)
    # 270: (page_h - y - h, x, h, w) = (1404-200-40, 100, 40, 50) = (1164, 100, 40, 50)
    assert render.to_panel_rect(rect, 270, page_w, page_h) == (1164, 100, 40, 50)
    # 180: (page_w - x - w, page_h - y - h, w, h) = (1872-100-50, 1404-200-40, 50, 40)
    assert render.to_panel_rect(rect, 180, page_w, page_h) == (1722, 1164, 50, 40)
    # 0: identity
    assert render.to_panel_rect(rect, 0, page_w, page_h) == rect


def test_black_box_lands_in_rect(tmp_path):
    """Synthetic 1872x1404 HTML page with a solid black div#clock at left 100 top 200
    width 50 height 40 (inline CSS, position absolute) plus body[data-ready] set inline:
    screenshot() it, rotate(90, expand=True), and assert exactly 2000 black pixels and
    all of them inside to_panel_rect(..., 90, 1872, 1404)."""
    html = """<!doctype html>
<html><head><style>
  body { margin: 0; width: 1872px; height: 1404px; background: #fff; }
  #clock { position: absolute; left: 100px; top: 200px; width: 50px; height: 40px; background: #000; }
</style></head>
<body data-ready="1">
<div id="clock"></div>
</body></html>"""
    
    shot = render.screenshot(html, 1872, 1404)
    rotated = shot.rotate(90, expand=True)
    
    # Count black pixels
    px = rotated.load()
    black_coords = []
    for y in range(rotated.size[1]):
        for x in range(rotated.size[0]):
            if px[x, y] == 0:
                black_coords.append((x, y))
    
    assert len(black_coords) == 2000, f"Expected 2000 black pixels, got {len(black_coords)}"
    
    # All black pixels should be inside the panel rect
    panel_rect = render.to_panel_rect((100, 200, 50, 40), 90, 1872, 1404)
    rx, ry, rw, rh = panel_rect
    
    for x, y in black_coords:
        assert rx <= x < rx + rw, f"Black pixel ({x},{y}) outside panel rect x range [{rx},{rx+rw})"
        assert ry <= y < ry + rh, f"Black pixel ({x},{y}) outside panel rect y range [{ry},{ry+rh})"


def test_make_glyphs_grid(tmp_path):
    """make_glyphs(size, out, chars) renders the glyphs template and returns
    (out, cw, ch, band_top, ncells). Width % ncells == 0, height is the ink
    band inside the `size` px line box, every cell contains at least one pixel
    darker than 128."""
    size = 150
    out = tmp_path / "glyphs.png"
    
    result_path, cw, ch, band_top, ncells, adv = render.make_glyphs(size, out, render.CLOCK_GLYPHS)

    assert ncells == 11
    assert sum(adv) == Image.open(out).size[0], "advances must sum to the atlas width"
    assert result_path == out
    assert cw > 0 and ch > 0
    # The atlas is trimmed to the digits' ink band (3 px of margin), which sits
    # inside the `size` px line box, and is saved as 8-bit greyscale.
    assert 0 < band_top < size and 0 < ch < size and band_top + ch <= size
    assert Image.open(out).mode == "L"
    
    img = Image.open(out)
    w, h = img.size
    
    assert w % 11 == 0, f"Width {w} not divisible by 11"
    assert h < size, f"Height {h} should be the trimmed ink band, below the {size} px line box"
    assert cw == w // 11
    assert ch == h
    
    # Every cell should have at least one dark pixel
    px = img.load()
    for cell_idx in range(11):
        cell_x_start = cell_idx * cw
        cell_x_end = (cell_idx + 1) * cw
        has_dark = False
        for y in range(h):
            for x in range(cell_x_start, cell_x_end):
                if px[x, y] < 128:
                    has_dark = True
                    break
            if has_dark:
                break
        assert has_dark, f"Cell {cell_idx} (x {cell_x_start}-{cell_x_end}) has no dark pixels"


def test_render_writes_clock_json(tmp_path):
    """render the demo context through render.render(ctx, tmp_path) with cfg
    dashboard.rotate 90: tmp_path/clock.json has x == 87, y == 48, w == 150, h == 600,
    size == 150, cw and ch positive ints, waveform == 'A2'; and tmp_path/clock-glyphs.png
    exists with width % 11 == 0."""
    from unremarkable import demo
    
    ctx = demo.collect(base=tmp_path, battery=None, at=None)
    
    render.render(ctx, tmp_path)
    
    clock_json_path = tmp_path / "clock.json"
    assert clock_json_path.exists(), "clock.json not written"
    
    clock_data = json.loads(clock_json_path.read_text("utf-8"))
    
    # Check the panel rect for #clock (1224, 87, 600, 150) rotated 90
    # Expected: (87, 1872-1224-600, 150, 600) = (87, 48, 150, 600)
    # The rect is the box of the five glyph cells, not the whole #clock box:
    # 5 cells of cw along the string, ch tall (the trimmed ink band), centred
    # in the 150 x 600 box the (1224, 87, 600, 150) page box maps to.
    assert clock_data["size"] == 150, f"size={clock_data['size']}, expected 150"
    cw, ch = clock_data["cw"], clock_data["ch"]
    assert isinstance(cw, int) and cw > 0 and isinstance(ch, int) and 0 < ch < 150
    assert clock_data["w"] == ch, clock_data
    assert clock_data["h"] == 5 * cw, clock_data
    assert clock_data["y"] == 48 + (600 - 5 * cw) // 2, clock_data  # centred in the box
    assert 87 <= clock_data["x"] and clock_data["x"] + ch <= 237, clock_data  # inside the box
    assert clock_data["waveform"] == "A2", f"waveform={clock_data['waveform']}, expected 'A2'"
    assert clock_data["tick_on_battery"] is True, \
        f"tick_on_battery={clock_data.get('tick_on_battery')}, expected True (the default)"
    # v3.0 battery refresh: the explicit minutes key rides along (1 = every minute)
    assert clock_data["tick_battery_minutes"] == 1, \
        f"tick_battery_minutes={clock_data.get('tick_battery_minutes')}, expected 1 (the default true)"
    assert clock_data["power_button_sleep"] is True, \
        f"power_button_sleep={clock_data.get('power_button_sleep')}, expected True (the default)"
    st = clock_data.get("status")
    assert st and st["w"] > 0 and st["h"] > 0, f"status slot missing or empty: {st}"
    assert clock_data.get("status_cw", 0) > 0 and clock_data.get("status_ch", 0) > 0, \
        "status cell size missing"
    # The longest status word ("asleep" = 6 cells) must fit the slot: 7 cells
    # along the panel.
    assert 7 * clock_data["status_cw"] <= st["h"], \
        f"7 cells of {clock_data['status_cw']}px do not fit the {st['h']}px slot"
    # The cell must be wide enough for the widest glyph ('w') so letters never
    # collide, and the slot must hold exactly 7 cells.
    assert clock_data["status_cw"] >= 19, \
        f"status cell {clock_data['status_cw']}px too narrow for 'w'"
    assert st["h"] == 7 * clock_data["status_cw"], \
        f"slot {st['h']}px != 7 cells of {clock_data['status_cw']}px"
    tpl = Path(__file__).resolve().parents[1] / "unremarkable/templates/dashboard.html"
    assert "width: 133px" in tpl.read_text("utf-8"), "template #status width drifted"
    glyphs = tmp_path / "status-glyphs.png"
    assert glyphs.exists(), "status-glyphs.png not written"
    from PIL import Image
    sw, _ = Image.open(glyphs).size
    assert sw == 27 * clock_data["status_cw"], \
        f"status atlas {sw}px != 27 cells of {clock_data['status_cw']}px"
    # v3.0 footer: the power segment slot rides in the same block
    footer = clock_data.get("footer")
    assert footer, "clock.json has no footer block"
    pr = footer.get("power_rect")
    assert isinstance(pr, list) and len(pr) == 4 and pr[2] > 0 and pr[3] > 0, \
        f"power_rect bad: {pr}"
    assert footer.get("cw", 0) > 0 and footer.get("ch", 0) > 0
    assert footer.get("cols", 0) >= 13, "the slot must hold the longest word (battery · NN%)"
    
    glyphs_path = tmp_path / "clock-glyphs.png"
    assert glyphs_path.exists(), "clock-glyphs.png not written"
    
    glyphs_img = Image.open(glyphs_path)
    assert glyphs_img.size[0] % 11 == 0, f"Glyphs width {glyphs_img.size[0]} not divisible by 11"

REPO = Path(__file__).resolve().parents[1]


def _binary(im: Image.Image) -> Image.Image:
    """1-bit view: grey below 128 is ink, as the tablet's binary waveforms see it."""
    return im.convert("L").point(lambda v: 0 if v < 128 else 255)


def test_page_clock_equals_daemon_blit(tmp_path):
    """The clock the page drew must coincide with what the tablet daemon blits
    (docs/data-dictionary.md §D): five atlas cells of cw x ch, rotated 90° CCW,
    stacked bottom-up inside the clock rect. Guards the font/figure/spacing
    contract between #clock and glyphs.html: a tabular-nums or letter-spacing
    change on one side only moves every minute tick off the page clock."""
    import subprocess

    from PIL import ImageChops

    cmd = ["uv", "run", "tabloid", "--dir", str(tmp_path), "preview", "--demo", "--no-open", "--at", "17:30"]
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-2000:]
    out = tmp_path / "out" / "demo"
    cj = json.loads((out / "clock.json").read_text())
    x, y, w, h, cw, ch = (cj[k] for k in ("x", "y", "w", "h", "cw", "ch"))
    atlas = Image.open(out / "clock-glyphs.png").convert("L")
    assert atlas.size == (11 * cw, ch), f"atlas {atlas.size} != 11 cells of {cw}x{ch}"

    expected = Image.new("L", (w, h), 255)
    y_bottom = (h + 5 * cw) // 2  # rect-relative: cells span [y_bottom - 5*cw, y_bottom)
    for i, c in enumerate("17:30"):
        n = 10 if c == ":" else int(c)
        cell = atlas.crop((n * cw, 0, (n + 1) * cw, ch)).rotate(90, expand=True)
        assert cell.size == (ch, cw), cell.size
        expected.paste(cell, (0, y_bottom - (i + 1) * cw))

    got = Image.open(out / "dashboard.png").convert("L").crop((x, y, x + w, y + h))
    ink = _binary(got).histogram()[0]
    bad = ImageChops.difference(_binary(expected), _binary(got)).histogram()[255]
    assert ink > 5000, f"the page clock has no ink ({ink} px)"
    assert bad <= ink * 0.03, f"page clock and daemon blit differ in {bad} of {ink} ink pixels"
