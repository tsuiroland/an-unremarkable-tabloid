"""Task 7: the template renders the layout v2 page on every screen.

Integration tests: run the real CLI (`uv run tabloid --dir TMP preview --demo
--no-open --at HH:MM`) in a subprocess, then check the written HTML and PNGs.
Demo mode fetches live weather/comic/headlines; soft() guarantees the page
still renders when a live fetch fails, so these tests never depend on the
network being up.
"""

from __future__ import annotations

import datetime as dt
import subprocess
import sys
from pathlib import Path

from PIL import Image

from unremarkable import render

REPO = Path(__file__).resolve().parents[1]
LEVELS = {min(255, round(v / 17) * 17) for v in range(256)}  # 0, 17, ... 255


def run_preview(tmp_path: Path, at: str) -> Path:
    """`tabloid --dir TMP preview --demo --no-open --at HH:MM`; returns TMP/out/demo."""
    r = subprocess.run(
        ["uv", "run", "tabloid", "--dir", str(tmp_path),
         "preview", "--demo", "--no-open", "--at", at],
        cwd=REPO, capture_output=True, text=True, timeout=600)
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
    # every column fits its box exactly — no scroll, no overflow
    assert m["cols"], "no .col elements found"
    for scroll, client in m["cols"]:
        assert scroll == client, f"column overflows: {scroll} > {client}"
    x, y, w, h = m["clock"]
    assert abs(x - 1224) <= 1 and abs(y - 87) <= 1
    assert abs(w - 600) <= 1 and abs(h - 150) <= 1


def test_sections_present(tmp_path):
    out = run_preview(tmp_path, "17:30")
    page = (out / "dashboard.html").read_text("utf-8")
    for el in ("month", "comic", "news", "clock"):
        assert f'id="{el}"' in page, f"missing #{el}"
    # the month head shows the current month and year, e.g. "December 2026"
    now = dt.datetime.now()
    assert now.strftime("%B %Y") in page


def test_every_screen_same_layout(tmp_path):
    # A11: morning/day/night are the same three-column page — only the
    # masthead greeting and the Today/Tomorrow list head change.
    import re

    pages = {}
    for at in ("09:00", "13:00", "23:00"):
        out = run_preview(tmp_path / at, at)
        pages[at] = (out / "dashboard.html").read_text("utf-8")
    for at, page in pages.items():
        for el in ("month", "news", "comic"):
            assert f'id="{el}"' in page, f"{at}: missing #{el}"
    # the list head under the month grid: Tomorrow on the night screen, Today otherwise
    heads = {at: re.search(r'id="list-head"[^>]*>\s*(\w+)', page).group(1)
             for at, page in pages.items()}
    assert heads["23:00"] == "Tomorrow"
    assert heads["13:00"] == "Today"
    assert heads["09:00"] == "Today"