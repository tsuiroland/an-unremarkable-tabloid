"""Final whole-branch review: fixes with the tests that pin them.

Covers: a tablet-side watchdog against a frozen screen when the SSH session dies
after xochitl was stopped; short CJK headlines never dropped by the word-overlap
dedup; `--at HH:MM` means HH:MM:00.000; the sleep loop's hold semantics, by
running the real script under stubs.
"""

from __future__ import annotations

import datetime as dt
import os
import subprocess
from pathlib import Path

import pytest

from unremarkable import data
from unremarkable.sources import extras
from tests.test_device_clock import FakeTablet

REPO = Path(__file__).resolve().parents[1]
SLEEP_LOOP = REPO / "unremarkable" / "bin" / "sleep-loop.sh"
HKT = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime(2026, 12, 8, 17, 30, tzinfo=HKT)


def test_frozen_screen_watchdog(tmp_path):
    """show() stops xochitl and then draws. If the SSH session dies in between
    (Wi-Fi drop, the host process killed), the remote shell cannot restart it —
    so a detached watchdog on the tablet must bring xochitl back when neither
    the stock UI nor one of our units is running 180 s later."""
    t = FakeTablet(tmp_path)
    t.is_active["tabloid-clock"] = "inactive"
    t.show(b"\x89PNGpanel", {})
    watchdogs = [c for c in t.commands
                 if "nohup" in c and "sleep 180" in c and "systemctl start xochitl" in c]
    assert watchdogs, f"no tablet-side watchdog among: {t.commands}"
    wd = watchdogs[0]
    # It must not fire after a successful push: a running unit counts as "screen is ours".
    for unit in ("tabloid-sleep", "tabloid-clock"):
        assert f"is-active --quiet {unit} ||" in wd, wd
    draw = next(c for c in t.commands
                if "tabloid-show" in c and "dashboard.png" in c and "test -x" not in c)
    assert t.commands.index(wd) < t.commands.index(draw), "watchdog must be armed before xochitl is stopped"


LONG = "美國指控一名中國商人與Megaspeed合作轉運伺服器到中國"
RSS = f"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
<title>RTHK 即時新聞</title>
<item><title>{LONG}</title><pubDate>Tue, 08 Dec 2026 17:25:00 +0800</pubDate></item>
<item><title>港股</title><pubDate>Tue, 08 Dec 2026 17:20:00 +0800</pubDate></item>
<item><title>港股收市</title><pubDate>Tue, 08 Dec 2026 17:10:00 +0800</pubDate></item>
<item><title>港股</title><pubDate>Tue, 08 Dec 2026 17:00:00 +0800</pubDate></item>
</channel></rss>"""


def test_short_cjk_titles_are_not_deduped(monkeypatch):
    """A title with no run of 4+ word characters (typical for short Chinese
    headlines) has an empty word set; the overlap rule then read 0 >= 0 and
    dropped it as a duplicate of any earlier story."""
    monkeypatch.setattr(extras, "_get", lambda url, tries=2: RSS.encode("utf-8"))
    out = extras.headlines([{"name": "RTHK 即時新聞", "url": "https://example.com/rthk.xml"}],
                           per_feed=10, max_age_hours=3, now=NOW)
    titles = [it["title"] for it in out[0]["items"]]
    assert titles == [LONG, "港股", "港股收市"], titles  # the exact repeat is still dropped


def test_at_time_zeroes_seconds():
    """`--at 23:59` is 23:59:00.000: screen picks and time windows must not
    depend on the second at which the preview happened to run."""
    real = dt.datetime(2026, 12, 9, 3, 4, 58, 999000, tzinfo=dt.timezone.utc)
    assert data.at_time(real, dt.time(23, 59)) == dt.datetime(2026, 12, 9, 23, 59, 0, 0,
                                                             tzinfo=dt.timezone.utc)
    assert data.at_time(real, None) is real


def test_sleep_loop_hold_semantics(tmp_path):
    """The real sleep-loop.sh, run for two seconds under stub `date`/`sleep`
    (and with the RTC and suspend targets pointed at tmp files): a fresh hold
    keeps the loop awake; a hold 700 s old, or none, lets it request a suspend.
    This is the safety valve against a daemon or host that stops touching it."""
    trace = tmp_path / "trace"
    power = tmp_path / "power-state"
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "date").write_text("#!/bin/sh\necho 10000\n")  # a fixed clock: 10000 % 1800 = 1000
    (stubs / "sleep").write_text(f'#!/bin/sh\necho "sleep $@" >> {trace}\nexec /bin/sleep "$@"\n')
    for f in stubs.iterdir():
        f.chmod(0o755)
    script = tmp_path / "loop.sh"
    script.write_text(SLEEP_LOOP.read_text("utf-8")
                      .replace("DIR=/home/root/tabloid", f"DIR={tmp_path}")
                      .replace("RTC=/sys/class/rtc/rtc0/wakealarm", f"RTC={tmp_path}/wakealarm")
                      .replace("/sys/power/state", str(power)))
    env = {**os.environ, "PATH": f"{stubs}:{os.environ.get('PATH', '')}"}

    def run(hold_age: int | None) -> list[str]:
        trace.write_text("")
        power.unlink(missing_ok=True)
        hold = tmp_path / "hold"
        hold.unlink(missing_ok=True)
        if hold_age is not None:
            hold.write_text("")
            os.utime(hold, (10000 - hold_age, 10000 - hold_age))
        with pytest.raises(subprocess.TimeoutExpired):
            subprocess.run(["sh", str(script), "1800", "180"], env=env, timeout=2,
                           stderr=subprocess.DEVNULL)
        return trace.read_text().splitlines()

    held = run(100)
    assert held and set(held) == {"sleep 10"}, held  # a fresh hold: awake, never suspends
    assert not power.exists(), "a fresh hold must not let the loop request a suspend"
    for name, age in (("stale", 700), ("none", None)):
        lines = run(age)
        assert power.exists() and power.read_text().strip() == "mem", f"hold {name}: no suspend requested ({lines})"
        assert "sleep 300" in lines, f"hold {name}: unexpected trace {lines}"
