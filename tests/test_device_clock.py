"""Task 9: device integration — clock unit lifecycle, extra-file push, stale-hold guard.

FakeTablet overrides run()/put() to record what would go to the tablet, so
these tests never connect (no ssh, no tablet).
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from unremarkable import cli, device

REPO = Path(__file__).resolve().parents[1]
SLEEP_LOOP = REPO / "unremarkable" / "bin" / "sleep-loop.sh"


class FakeTablet(device.Tablet):
    """Tablet that records commands/puts instead of talking to a real device."""

    def __init__(self, tmp_path: Path):
        cfg = {"tablet": {"host": "fake", "user": "root",
                          "remote_dir": "/home/root/tabloid", "sleep": True}}
        super().__init__(cfg, tmp_path)
        self.commands: list[str] = []          # every run() command, in order
        self.puts: list[tuple[str, bytes]] = []  # (remote_name, bytes), in order
        self.events: list[tuple[str, str]] = []  # unified ("run"/"put", label) log
        self.is_active: dict[str, str] = {}    # unit -> "active"/"inactive"

    def run(self, command: str, check: bool = True, stdin: bytes | None = None) -> str:
        self.commands.append(command)
        self.events.append(("run", command))
        if "tabloid-show && echo yes" in command:  # install() check: pretend installed
            return "yes\n"
        m = re.search(r"systemctl is-active (\S+)", command)
        if m:
            return self.is_active.get(m.group(1), "inactive") + "\n"
        return ""

    def put(self, data: bytes, remote: str, mode: str = "644") -> None:
        self.puts.append((remote, data))
        self.events.append(("put", remote))


def test_start_clock_is_idempotent(tmp_path):
    """inactive -> systemd-run issued once; active -> not issued."""
    t = FakeTablet(tmp_path)

    t.is_active["tabloid-clock"] = "inactive"
    t.start_clock()
    runs = [c for c in t.commands if "systemd-run" in c and "tabloid-clock" in c]
    assert len(runs) == 1, f"expected one systemd-run for tabloid-clock, got {t.commands}"
    assert "--unit=tabloid-clock" in runs[0] and "--collect" in runs[0]
    assert "-dir" in runs[0] and "/home/root/tabloid" in runs[0]
    # a stale/failed unit is cleaned first
    stop_idx = next(i for i, c in enumerate(t.commands) if "systemctl stop tabloid-clock" in c)
    assert stop_idx < t.commands.index(runs[0])

    t.commands.clear()
    t.is_active["tabloid-clock"] = "active"
    t.start_clock()
    assert not any("systemd-run" in c for c in t.commands), \
        f"active unit must not be restarted, got {t.commands}"


def test_restore_stops_clock_and_starts_xochitl(tmp_path):
    """Order: stop tabloid-clock, stop tabloid-sleep (+reset-failed), start xochitl."""
    t = FakeTablet(tmp_path)
    t.restore()

    stop_clock = next(i for i, c in enumerate(t.commands) if "systemctl stop tabloid-clock" in c)
    stop_sleep = next(i for i, c in enumerate(t.commands) if "systemctl stop tabloid-sleep" in c)
    start_xochitl = next(i for i, c in enumerate(t.commands) if "systemctl start xochitl" in c)
    assert stop_clock < stop_sleep < start_xochitl, \
        f"wrong order: clock={stop_clock}, sleep={stop_sleep}, xochitl={start_xochitl}: {t.commands}"
    assert any("reset-failed tabloid-clock" in c for c in t.commands)
    assert any("reset-failed tabloid-sleep" in c for c in t.commands)


def test_show_uploads_extra_then_draws(tmp_path):
    """puts: dashboard.png, clock.json, clock-glyphs.png; then draw; then start_clock."""
    t = FakeTablet(tmp_path)
    t.is_active["tabloid-clock"] = "inactive"
    extra = {"clock.json": b'{"x":100}', "clock-glyphs.png": b"\x89PNGglyphs"}

    t.show(b"\x89PNGpanel", extra)

    # the three uploads happen first, in order
    assert t.puts[:3] == [("/home/root/tabloid/dashboard.png", b"\x89PNGpanel"),
                          ("/home/root/tabloid/clock.json", b'{"x":100}'),
                          ("/home/root/tabloid/clock-glyphs.png", b"\x89PNGglyphs")], \
        f"unexpected puts: {t.puts}"
    # then the draw command, then the clock unit's systemd-run
    draw_i = next(i for i, (kind, label) in enumerate(t.events)
                  if kind == "run" and "tabloid-show" in label and "dashboard.png" in label
                  and "test -x" not in label)
    clock_i = next(i for i, (kind, label) in enumerate(t.events)
                   if kind == "run" and "systemd-run" in label and "tabloid-clock" in label)
    assert draw_i < clock_i, f"draw must precede start_clock: {t.events}"
    # the extras were uploaded before the draw (the sleep loop may put more files later)
    glyphs_put_i = next(i for i, (kind, label) in enumerate(t.events)
                        if kind == "put" and label == "/home/root/tabloid/clock-glyphs.png")
    assert glyphs_put_i < draw_i, f"puts must precede the draw: {t.events}"


def test_hold_guard_in_sleep_loop():
    """The shipped script has held() with -lt 600 and no bare hold test in the loop."""
    text = SLEEP_LOOP.read_text("utf-8")
    assert "held()" in text, "sleep-loop.sh must define held()"
    assert "-lt 600" in text, "held() must ignore holds older than 10 minutes"
    # the bare test may only appear inside the held() definition, never in the loop
    assert text.count('[ -e "$DIR/hold" ]') == 1, \
        'bare [ -e "$DIR/hold" ] must exist only inside held()'
    loop = re.search(r"while true; do(.*?)\ndone", text, re.DOTALL)
    assert loop, "could not find the sleep loop"
    assert "held" in loop.group(1), "the loop must use held()"
    assert '[ -e "$DIR/hold" ]' not in loop.group(1)


def test_cmd_push_passes_extra(tmp_path, monkeypatch):
    """cmd_push passes extra={clock.json, clock-glyphs.png} to show(); {} when absent."""
    (tmp_path / "config.toml").write_text(
        '[location]\nlatitude = 22.3\nlongitude = 114.2\ntimezone = "Asia/Hong_Kong"\n', "utf-8")

    def fake_build(base, battery=None, at=None):
        out = base / "out"
        out.mkdir(exist_ok=True)
        panel = out / "dashboard.png"
        panel.write_bytes(b"\x89PNGpanel")
        return panel, out / "preview.png"

    monkeypatch.setattr(cli, "build", fake_build)
    monkeypatch.setattr(device.Tablet, "connect_when_awake",
                        lambda self, max_wait, say=None: None)
    monkeypatch.setattr(device.Tablet, "busy", lambda self, on: None)
    monkeypatch.setattr(device.Tablet, "battery", lambda self: None)

    captured: dict = {}

    def fake_show(self, png, extra=None):
        captured["png"] = png
        captured["extra"] = extra
        return "ok"

    monkeypatch.setattr(device.Tablet, "show", fake_show)

    a = argparse.Namespace(dir=tmp_path)

    # files present: extra carries both, with the exact bytes
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    (out / "clock.json").write_bytes(b'{"x":100}')
    (out / "clock-glyphs.png").write_bytes(b"\x89PNGglyphs")
    cli.cmd_push(a)
    assert captured["extra"] == {"clock.json": b'{"x":100}',
                                 "clock-glyphs.png": b"\x89PNGglyphs"}, \
        f"unexpected extra: {captured.get('extra')}"
    assert captured["png"] == b"\x89PNGpanel"

    # files absent: extra is an empty dict
    captured.clear()
    (out / "clock.json").unlink()
    (out / "clock-glyphs.png").unlink()
    cli.cmd_push(a)
    assert captured["extra"] == {}, f"expected empty extra, got {captured.get('extra')}"