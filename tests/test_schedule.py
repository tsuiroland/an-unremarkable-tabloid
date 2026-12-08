"""Task 13: host timer — systemd user units on Linux.

subprocess.run is monkeypatched throughout, so these tests never touch the
real systemd user session (no daemon-reload, no enable, no timer firing).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from unremarkable import schedule


class FakeRun:
    """Records every command; answers canned (returncode, stdout) by substring."""

    def __init__(self, **answers: tuple[int, str]):
        self.calls: list[list[str]] = []
        self.answers = answers

    def __call__(self, cmd, **kw):
        self.calls.append([str(c) for c in cmd])
        joined = " ".join(str(c) for c in cmd)
        for key, (rc, out) in self.answers.items():
            if key in joined:
                return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    def flat(self) -> list[str]:
        return [" ".join(c) for c in self.calls]


def _linux(monkeypatch, tmp_path, fake: FakeRun) -> None:
    """Point schedule at a fake world: linux, tmp home, recorded subprocess."""
    monkeypatch.setattr(schedule.subprocess, "run", fake)
    monkeypatch.setattr(schedule.sys, "platform", "linux")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))


def test_unit_texts_30(tmp_path):
    base = tmp_path / "base"
    service, timer = schedule.unit_texts(base, "/usr/bin/python3", 30)
    assert "Description=tabloid refresh" in service
    assert f"WorkingDirectory={base}" in service
    assert f"ExecStart=/usr/bin/python3 -m unremarkable --dir {base} run" in service
    assert "Environment=PATH=" in service
    assert f"StandardOutput=append:{base}/logs/tabloid.log" in service
    assert "StandardError=inherit" in service
    assert "OnCalendar=*-*-* *:00/30:00" in timer
    assert "AccuracySec=10s" in timer
    assert "Persistent=false" in timer
    assert "WantedBy=timers.target" in timer


def test_unit_texts_45(tmp_path):
    """60 % 45 != 0 -> one OnCalendar line per minute mark: :00 and :45."""
    _, timer = schedule.unit_texts(tmp_path / "base", "py", 45)
    lines = [l for l in timer.splitlines() if l.startswith("OnCalendar=")]
    assert lines == ["OnCalendar=*-*-* *:00:00", "OnCalendar=*-*-* *:45:00"]
    assert "AccuracySec=10s" in timer
    assert "Persistent=false" in timer
    assert "WantedBy=timers.target" in timer


def test_unit_texts_7(tmp_path):
    """7-minute marks: 0, 7, 14, ..., 56 — nine OnCalendar lines."""
    _, timer = schedule.unit_texts(tmp_path / "base", "py", 7)
    lines = [l for l in timer.splitlines() if l.startswith("OnCalendar=")]
    assert lines == [f"OnCalendar=*-*-* *:{m:02d}:00" for m in range(0, 60, 7)]
    assert len(lines) == 9


def test_install_writes_units_and_enables(tmp_path, monkeypatch):
    fake = FakeRun()
    _linux(monkeypatch, tmp_path, fake)
    msg = schedule.install(tmp_path / "base", 30)

    unitdir = tmp_path / ".config" / "systemd" / "user"
    service = unitdir / "tabloid-refresh.service"
    timer = unitdir / "tabloid-refresh.timer"
    assert service.exists(), f"service unit missing in {unitdir}"
    assert timer.exists(), f"timer unit missing in {unitdir}"
    assert "Description=tabloid refresh" in service.read_text("utf-8")
    assert "OnCalendar=*-*-* *:00/30:00" in timer.read_text("utf-8")
    # `StandardOutput=append:BASE/logs/tabloid.log` fails the whole service with
    # 209/STDOUT when the directory does not exist (seen on the real host), so
    # install() must create it.
    assert (tmp_path / "base" / "logs").is_dir(), "install() must create BASE/logs for the appended log"

    flat = fake.flat()
    assert "systemctl --user daemon-reload" in flat, flat
    assert "systemctl --user enable --now tabloid-refresh.timer" in flat, flat
    assert "tabloid-refresh.timer" in msg, msg


def test_install_without_systemd_falls_back(tmp_path, monkeypatch):
    """show-environment fails (no user systemd) -> the old crontab line, nothing written."""
    fake = FakeRun(**{"show-environment": (1, "")})
    _linux(monkeypatch, tmp_path, fake)
    msg = schedule.install(tmp_path / "base", 30)

    assert "crontab" in msg, msg
    unitdir = tmp_path / ".config" / "systemd" / "user"
    assert not unitdir.exists(), "fallback must not write unit files"
    flat = fake.flat()
    assert not any("daemon-reload" in f or "enable" in f for f in flat), flat


def test_verify_units(tmp_path, monkeypatch):
    """The written units pass `systemd-analyze --user verify` (skipped if absent)."""
    if not shutil.which("systemd-analyze"):
        pytest.skip("systemd-analyze not installed")
    fake = FakeRun()
    _linux(monkeypatch, tmp_path, fake)
    schedule.install(tmp_path / "base", 30)
    unitdir = tmp_path / ".config" / "systemd" / "user"
    r = subprocess.run(
        ["systemd-analyze", "--user", "verify",
         str(unitdir / "tabloid-refresh.service"), str(unitdir / "tabloid-refresh.timer")],
        capture_output=True, text=True)
    assert r.returncode == 0, f"verify failed:\n{r.stdout}\n{r.stderr}"


def test_remove_and_status(tmp_path, monkeypatch):
    fake = FakeRun(**{
        "is-enabled": (0, "enabled\n"),
        "list-timers": (0, "NEXT LEFT LAST UNIT ACTIVATES\n"
                           "Tue 2026-12-09 00:00:00 HKT 12min left n/a "
                           "tabloid-refresh.timer tabloid-refresh.service\n"),
    })
    _linux(monkeypatch, tmp_path, fake)

    schedule.install(tmp_path / "base", 30)  # create the unit files first
    fake.calls.clear()
    schedule.remove()
    flat = fake.flat()
    assert any("systemctl --user disable" in f and "tabloid-refresh.timer" in f
               for f in flat), flat
    assert any("daemon-reload" in f for f in flat), flat
    unitdir = tmp_path / ".config" / "systemd" / "user"
    assert not (unitdir / "tabloid-refresh.service").exists()
    assert not (unitdir / "tabloid-refresh.timer").exists()

    fake.calls.clear()
    st = schedule.status()
    assert any("is-enabled" in f and "tabloid-refresh.timer" in f for f in fake.flat()), \
        fake.flat()
    assert "enabled" in st, st
    assert "tabloid-refresh" in st, st