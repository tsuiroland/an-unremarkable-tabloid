"""Task 9: device integration — clock unit lifecycle, extra-file push, stale-hold guard.

FakeTablet overrides run()/put() to record what would go to the tablet, so
these tests never connect (no ssh, no tablet).
"""

from __future__ import annotations

import argparse
import pathlib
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
        self.runs: list[tuple[str, bool]] = []  # (command, check flag), in order
        self.puts: list[tuple[str, bytes, str]] = []  # (remote_name, bytes, mode), in order
        self.events: list[tuple[str, str]] = []  # unified ("run"/"put", label) log
        self.is_active: dict[str, str] = {}    # unit -> "active"/"inactive"/"activating"/"failed"
        self.installed = True                  # what the test -x gate should answer
        self.clock_run_fails = False           # simulate systemd-run refusing to start the unit
        self.clock_sha = "sha-of-running-binary"
        self.clock_version_mark = "sha-of-running-binary"  # marker written at last start

    def run(self, command: str, check: bool = True, stdin: bytes | None = None) -> str:
        self.commands.append(command)
        self.runs.append((command, check))
        self.events.append(("run", command))
        if "echo model=" in command:  # the info() probe script (checked first: it
            return ("model=reMarkable 1\narch=armv7l\ninstalled=yes\nsleep_loop=inactive\n"
                    "clock=active\n")  # also mentions soc0/machine and test -x)
        if command.startswith("uname -m"):
            return "armv7l\n"
        if "soc0/machine" in command:
            return "reMarkable 1\n"
        if "test -x" in command and "tabloid-show" in command and "echo yes" in command:
            return "yes\n" if self.installed else "no\n"
        if command.startswith("sha256sum") and "tabloid-clock" in command and "cut" in command:
            return self.clock_sha + "\n"
        if "clock-version" in command and command.startswith("cat"):
            return self.clock_version_mark + "\n"
        if "systemd-run" in command and "tabloid-clock" in command and self.clock_run_fails:
            if check:
                raise device.TabletError("systemd-run failed (simulated)")
            return "simulated: Executable does not exist\n__clock_start_failed__\n"
        m = re.search(r"systemctl is-active (\S+)", command)
        if m:
            return self.is_active.get(m.group(1), "inactive") + "\n"
        return ""

    def put(self, data: bytes, remote: str, mode: str = "644") -> None:
        self.puts.append((remote, data, mode))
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


def test_start_clock_restarts_when_binary_newer(tmp_path):
    """active + marker missing or different from the on-disk hash -> stop and
    re-run, so a swapped binary takes effect on the next push."""
    t = FakeTablet(tmp_path)
    t.is_active["tabloid-clock"] = "active"
    t.clock_version_mark = ""  # legacy install: no marker written
    t.start_clock()
    runs = [c for c in t.commands if "systemd-run" in c and "tabloid-clock" in c]
    assert len(runs) == 1, f"expected a restart, got {t.commands}"
    stop_idx = next(i for i, c in enumerate(t.commands) if "systemctl stop tabloid-clock" in c)
    assert stop_idx < t.commands.index(runs[0]), f"stop must precede the restart: {t.commands}"
    # and the marker is written again for the next push
    assert any("clock-version" in c and ">" in c for c in t.commands), t.commands


def test_start_clock_keeps_current_daemon(tmp_path):
    """active + marker matches the on-disk hash -> left alone."""
    t = FakeTablet(tmp_path)
    t.is_active["tabloid-clock"] = "active"
    t.clock_version_mark = t.clock_sha
    t.start_clock()
    assert not any("systemd-run" in c for c in t.commands), \
        f"current daemon must not be restarted, got {t.commands}"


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
    assert t.puts[:3] == [("/home/root/tabloid/dashboard.png", b"\x89PNGpanel", "644"),
                          ("/home/root/tabloid/clock.json", b'{"x":100}', "644"),
                          ("/home/root/tabloid/clock-glyphs.png", b"\x89PNGglyphs", "644")], \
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

    def fake_build(base, battery=None, at=None, wifi=None):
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
    monkeypatch.setattr(device.Tablet, "start_note", lambda self, enabled: None)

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


# --- review fix pass: install gate, non-fatal clock start, hold before sleep ----

def test_install_gate_requires_both_binaries(tmp_path):
    """show()'s gate tests tabloid-show AND tabloid-clock; a stale install gets both."""
    t = FakeTablet(tmp_path)
    t.installed = False  # the test -x gate answers "no"
    t.show(b"\x89PNGpanel")
    gate = next(c for c in t.commands if "test -x" in c and "echo yes" in c)
    assert "tabloid-show" in gate and "tabloid-clock" in gate, \
        f"gate must test both binaries: {gate}"
    names = [r for r, _, _ in t.puts]
    assert "/home/root/tabloid/tabloid-show" in names, names
    assert "/home/root/tabloid/tabloid-clock" in names, names


def test_install_uploads_clock_binary_executable(tmp_path):
    """install() uploads tabloid-clock with mode 755, next to tabloid-show."""
    t = FakeTablet(tmp_path)
    t.install()
    modes = {r: m for r, _, m in t.puts}
    assert modes.get("/home/root/tabloid/tabloid-show") == "755"
    assert modes.get("/home/root/tabloid/tabloid-clock") == "755"


def test_info_reports_clock_and_both_binaries(tmp_path):
    """info() has a clock= field, and installed= is yes only when both binaries exist."""
    t = FakeTablet(tmp_path)
    info = t.info()
    assert info.get("clock") == "active", info
    script = next(c for c in t.commands if "echo model=" in c)
    installed_part = script.split("echo installed=", 1)[1].split("echo sleep_loop=", 1)[0]
    assert "tabloid-show" in installed_part and "tabloid-clock" in installed_part, \
        f"installed= must test both binaries: {installed_part}"


def test_start_clock_activating_and_failed_are_restarted(tmp_path):
    """'activating' and 'failed' both go through stop + reset-failed + systemd-run."""
    for state in ("activating", "failed"):
        t = FakeTablet(tmp_path)
        t.is_active["tabloid-clock"] = state
        t.start_clock()
        assert any("systemctl stop tabloid-clock" in c for c in t.commands), state
        assert any("reset-failed tabloid-clock" in c for c in t.commands), state
        assert any("systemd-run" in c and "tabloid-clock" in c for c in t.commands), state


def test_start_clock_failure_does_not_abort_show(tmp_path, capsys):
    """A failing systemd-run is a warning, not an exception; the sleep loop still starts."""
    t = FakeTablet(tmp_path)
    t.clock_run_fails = True
    t.is_active["tabloid-clock"] = "inactive"
    t.show(b"\x89PNGpanel")  # must not raise
    assert any("systemd-run" in c and "tabloid-sleep" in c for c in t.commands), \
        f"sleep loop must start even when the clock fails: {t.commands}"
    assert "clock not started" in capsys.readouterr().err


def test_push_survives_clock_start_failure(tmp_path, monkeypatch, capsys):
    """cmd_push with a failing clock start: no exit, sleep loop started, busy removed."""
    (tmp_path / "config.toml").write_text(
        '[location]\nlatitude = 22.3\nlongitude = 114.2\ntimezone = "Asia/Hong_Kong"\n', "utf-8")

    def fake_build(base, battery=None, at=None, wifi=None):
        out = base / "out"
        out.mkdir(exist_ok=True)
        panel = out / "dashboard.png"
        panel.write_bytes(b"\x89PNGpanel")
        return panel, out / "preview.png"

    t = FakeTablet(tmp_path)
    t.clock_run_fails = True
    t.is_active["tabloid-clock"] = "inactive"
    monkeypatch.setattr(cli, "build", fake_build)
    monkeypatch.setattr(device.Tablet, "connect_when_awake",
                        lambda self, max_wait, say=None: None)
    monkeypatch.setattr(device, "Tablet", lambda cfg, base: t)

    cli.cmd_push(argparse.Namespace(dir=tmp_path))  # must not raise or sys.exit
    assert any("systemd-run" in c and "tabloid-sleep" in c for c in t.commands), \
        f"sleep loop must start: {t.commands}"
    assert any("rm -f" in c and "busy" in c for c in t.commands), \
        f"busy must be removed: {t.commands}"
    assert "clock not started" in capsys.readouterr().err


def test_cmd_push_single_file_extra(tmp_path, monkeypatch):
    """With only ONE of the two clock files present, extra carries just that one."""
    (tmp_path / "config.toml").write_text(
        '[location]\nlatitude = 22.3\nlongitude = 114.2\ntimezone = "Asia/Hong_Kong"\n', "utf-8")

    def fake_build(base, battery=None, at=None, wifi=None):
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
    monkeypatch.setattr(device.Tablet, "show",
                        lambda self, png, extra=None: captured.update(extra=extra) or "ok")
    monkeypatch.setattr(device.Tablet, "start_note", lambda self, enabled: None)

    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    (out / "clock.json").write_bytes(b'{"x":1}')  # glyphs deliberately absent
    cli.cmd_push(argparse.Namespace(dir=tmp_path))
    assert captured["extra"] == {"clock.json": b'{"x":1}'}, \
        f"expected one-key extra, got {captured.get('extra')}"


def test_hold_guard_before_deep_sleep():
    """The re-check right before sleeping honours a hold re-touched by the daemon."""
    text = SLEEP_LOOP.read_text("utf-8")
    i = text.index("deep_sleep ||")
    pre = text[:i]
    assert re.search(r'held \|\| fresh "\$DIR/busy" && continue', pre), \
        "the check before deep_sleep must be 'held || fresh busy'"

def test_draw_failure_restarts_xochitl():
    """The rM1 draw command stops xochitl itself, so it must also start it again
    when the draw fails: otherwise a failed push leaves a frozen screen."""
    t = FakeTablet(pathlib.Path("/tmp"))
    t.is_active["tabloid-clock"] = "inactive"
    t.show(b"\x89PNGpanel", {})
    draw = next(c for c in t.commands if "tabloid-show" in c and "dashboard.png" in c and "test -x" not in c)
    assert "systemctl stop xochitl" in draw, draw
    assert "systemctl start xochitl" in draw, draw
    assert "rc -ne 0" in draw and "was=1" in draw, draw
    assert draw.index("systemctl stop xochitl") < draw.index("tabloid-show") < draw.index("systemctl start xochitl"), draw


# --- mode watcher (item 4): start gating, staleness restart, restore, push skip

def _fake_run_responds(t: "FakeTablet") -> None:
    """Teach the fake's run() about the mode binary/marker probes."""
    orig = t.run

    def run(command, check=True, stdin=None):  # noqa: ANN001
        if command.startswith("sha256sum") and "tabloid-mode" in command and "cut" in command:
            # Intercept (and record) only the sha probe; the marker write command
            # looks identical but must reach orig for recording.
            t.commands.append(command)
            t.runs.append((command, check))
            t.events.append(("run", command))
            return t.mode_sha + "\n"
        if "mode-version" in command and command.startswith("cat"):
            return t.mode_version_mark + "\n"
        return orig(command, check=check, stdin=stdin)
    t.run = run  # type: ignore[assignment]


def test_start_mode_disabled_is_noop(tmp_path):
    t = FakeTablet(tmp_path)
    t.start_mode(False)
    assert not [c for c in t.commands if "tabloid-mode" in c]


def test_start_mode_starts_once_and_keeps_current(tmp_path):
    t = FakeTablet(tmp_path)
    _fake_run_responds(t)
    t.is_active["tabloid-mode"] = "inactive"
    t.mode_sha = "mode-sha-1"
    t.mode_version_mark = ""
    t.start_mode(True)
    runs = [c for c in t.commands if "systemd-run" in c and "tabloid-mode" in c]
    assert len(runs) == 1 and "--unit=tabloid-mode" in runs[0]
    # marker written at start, like the clock's clock-version
    assert any("mode-version" in c for c in t.commands)
    # second call with the watcher already active and the marker matching: no restart
    t2cmds_before = len(t.commands)
    t.is_active["tabloid-mode"] = "active"
    t.mode_version_mark = "mode-sha-1"
    t.start_mode(True)
    assert len([c for c in t.commands if "systemd-run" in c and "tabloid-mode" in c]) == 1
    assert len(t.commands) > t2cmds_before  # probes ran, but no second systemd-run


def test_start_mode_restarts_when_binary_newer(tmp_path):
    t = FakeTablet(tmp_path)
    _fake_run_responds(t)
    t.is_active["tabloid-mode"] = "active"
    t.mode_sha = "mode-sha-2"          # on-disk binary
    t.mode_version_mark = "mode-sha-1" # marker from the last start: stale
    t.start_mode(True)
    stops = [c for c in t.commands if "systemctl stop tabloid-mode" in c]
    runs = [c for c in t.commands if "systemd-run" in c and "tabloid-mode" in c]
    assert stops and runs, f"stale watcher must be restarted: {t.commands}"


def test_restore_stops_the_mode_watcher(tmp_path):
    t = FakeTablet(tmp_path)
    t.restore()
    assert any("systemctl stop tabloid-mode" in c for c in t.commands)
    assert any("systemctl start xochitl" in c for c in t.commands)


def _push_env(tmp_path, monkeypatch, shown, t):
    """Common scaffolding for cmd_push tests: config.toml, no SSH, stub build/show."""
    (tmp_path / "config.toml").write_text(
        '[location]\nlatitude = 22.3\nlongitude = 114.2\ntimezone = "Asia/Hong_Kong"\n', "utf-8")
    monkeypatch.setattr(device.Tablet, "connect_when_awake", lambda self, max_wait, say=None: None)
    monkeypatch.setattr(device.Tablet, "busy", lambda self, on: None)
    monkeypatch.setattr(device.Tablet, "battery", lambda self: {"level": 90, "charging": True})
    monkeypatch.setattr(device.Tablet, "wifi", lambda self: {"state": "up", "rssi": None})
    monkeypatch.setattr(device.Tablet, "show", lambda self, png, extra=None: shown.setdefault("shown", png))
    monkeypatch.setattr(device.Tablet, "start_mode", lambda self, enabled: shown.setdefault("mode", enabled))
    monkeypatch.setattr(device.Tablet, "start_note", lambda self, enabled: shown.setdefault("notes", enabled))

    def fake_build(base, battery=None, at=None, wifi=None):
        out = base / "out"
        out.mkdir(exist_ok=True)
        panel = out / "dashboard.png"
        panel.write_bytes(b"\x89PNGpanel")
        return panel, out / "preview.png"
    monkeypatch.setattr(cli, "build", fake_build)


def test_scheduled_push_skips_notes_mode(tmp_path, monkeypatch):
    """quiet_offline (the timer) + notes marker + live watcher -> no takeover."""
    shown: dict = {}
    _push_env(tmp_path, monkeypatch, shown, None)
    t = FakeTablet(tmp_path)
    monkeypatch.setattr(device.Tablet, "mode", lambda self: "notes")
    monkeypatch.setattr(device.Tablet, "mode_watcher_active", lambda self: True)
    a = argparse.Namespace(dir=tmp_path, demo=False, battery_pct=None, at=None)
    cli.cmd_push(a, quiet_offline=True)
    assert "shown" not in shown, "a notes-mode tablet must not be pushed over"


def test_manual_push_ignores_notes_mode(tmp_path, monkeypatch):
    shown: dict = {}
    _push_env(tmp_path, monkeypatch, shown, None)
    monkeypatch.setattr(device.Tablet, "mode", lambda self: "notes")
    monkeypatch.setattr(device.Tablet, "mode_watcher_active", lambda self: True)
    a = argparse.Namespace(dir=tmp_path, demo=False, battery_pct=None, at=None)
    cli.cmd_push(a, quiet_offline=False)
    assert "shown" in shown, "a manual push must take the screen back"


def test_stale_notes_marker_after_reboot_does_not_skip(tmp_path, monkeypatch):
    """Marker survives a reboot but the watcher does not -> pushes resume."""
    shown: dict = {}
    _push_env(tmp_path, monkeypatch, shown, None)
    monkeypatch.setattr(device.Tablet, "mode", lambda self: "notes")
    monkeypatch.setattr(device.Tablet, "mode_watcher_active", lambda self: False)
    a = argparse.Namespace(dir=tmp_path, demo=False, battery_pct=None, at=None)
    cli.cmd_push(a, quiet_offline=True)
    assert "shown" in shown, "a stale notes marker without the watcher must not skip"


def test_start_mode_uploads_missing_binary(tmp_path):
    """A tablet installed before the watcher existed gets the binary on demand."""
    t = FakeTablet(tmp_path)
    _fake_run_responds(t)
    t.is_active["tabloid-mode"] = "inactive"
    t.mode_sha = "mode-sha-1"
    t.mode_version_mark = ""
    orig_run = t.run

    def run(command, check=True, stdin=None):  # noqa: ANN001
        if "test -x" in command and "tabloid-mode" in command:
            t.commands.append(command)
            return "no\n"  # binary missing
        return orig_run(command, check=check, stdin=stdin)
    t.run = run  # type: ignore[assignment]
    t.start_mode(True)
    assert any(name.endswith("tabloid-mode") for name, _, mode in t.puts if mode == "755"), \
        f"binary not uploaded: {t.puts}"
    assert any("systemd-run" in c and "tabloid-mode" in c for c in t.commands)


# --- pen-notes daemon (item 6): same lifecycle rules as the mode watcher

def test_start_note_disabled_is_noop(tmp_path):
    t = FakeTablet(tmp_path)
    t.start_note(False)
    assert not [c for c in t.commands if "tabloid-notes" in c]


def test_start_note_uploads_and_starts_when_missing(tmp_path):
    t = FakeTablet(tmp_path)
    orig = t.run

    def run(command, check=True, stdin=None):  # noqa: ANN001
        if "test -x" in command and "tabloid-notes" in command:
            t.commands.append(command)
            return "no\n"
        if command.startswith("sha256sum") and "tabloid-notes" in command and "cut" in command:
            t.commands.append(command)
            return "notes-sha-1\n"
        return orig(command, check=check, stdin=stdin)
    t.run = run  # type: ignore[assignment]
    t.is_active["tabloid-notes"] = "inactive"
    t.start_note(True)
    assert any(name.endswith("/tabloid-notes") for name, _, mode in t.puts if mode == "755"), t.puts
    runs = [c for c in t.commands if "systemd-run" in c and "tabloid-notes" in c]
    assert len(runs) == 1 and "--unit=tabloid-notes" in runs[0]


def test_start_note_keeps_current_daemon(tmp_path):
    t = FakeTablet(tmp_path)
    orig = t.run

    def run(command, check=True, stdin=None):  # noqa: ANN001
        if command.startswith("sha256sum") and "tabloid-notes" in command and "cut" in command:
            t.commands.append(command)
            return "notes-sha-1\n"
        if command.startswith("cat") and "notes-version" in command:
            t.commands.append(command)
            return "notes-sha-1\n"
        return orig(command, check=check, stdin=stdin)
    t.run = run  # type: ignore[assignment]
    t.is_active["tabloid-notes"] = "active"
    t.start_note(True)
    assert not [c for c in t.commands if "systemd-run" in c and "tabloid-notes" in c]


def test_restore_stops_the_notes_daemon(tmp_path):
    t = FakeTablet(tmp_path)
    t.restore()
    assert any("systemctl stop tabloid-notes" in c for c in t.commands)
