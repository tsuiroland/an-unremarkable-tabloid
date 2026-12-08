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
    """make_glyphs(size, out) renders the glyphs template, returns (out, cw, ch).
    Width % 11 == 0, height == size, every one of the 11 cells contains at least one
    pixel darker than 128."""
    size = 150
    out = tmp_path / "glyphs.png"
    
    result_path, cw, ch = render.make_glyphs(size, out)
    
    assert result_path == out
    assert cw > 0 and ch > 0
    
    img = Image.open(out)
    w, h = img.size
    
    assert w % 11 == 0, f"Width {w} not divisible by 11"
    assert h == size, f"Height {h} != {size}"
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
    assert clock_data["x"] == 87, f"x={clock_data['x']}, expected 87"
    assert clock_data["y"] == 48, f"y={clock_data['y']}, expected 48"
    assert clock_data["w"] == 150, f"w={clock_data['w']}, expected 150"
    assert clock_data["h"] == 600, f"h={clock_data['h']}, expected 600"
    assert clock_data["size"] == 150, f"size={clock_data['size']}, expected 150"
    assert isinstance(clock_data["cw"], int) and clock_data["cw"] > 0
    assert isinstance(clock_data["ch"], int) and clock_data["ch"] > 0
    assert clock_data["waveform"] == "A2", f"waveform={clock_data['waveform']}, expected 'A2'"
    
    glyphs_path = tmp_path / "clock-glyphs.png"
    assert glyphs_path.exists(), "clock-glyphs.png not written"
    
    glyphs_img = Image.open(glyphs_path)
    assert glyphs_img.size[0] % 11 == 0, f"Glyphs width {glyphs_img.size[0]} not divisible by 11"