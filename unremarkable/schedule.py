"""Runs `tabloid run` every N minutes while the computer is on.

macOS: a LaunchAgent (runs at login and every N minutes; missed runs while the
Mac sleeps happen on wake). Windows: two Task Scheduler tasks (every N minutes,
and at logon). Linux: a systemd user timer (tabloid-refresh.timer, fires on the
clock at :00/:30 to match the tablet's wake windows) when a user systemd
session is available; otherwise a crontab line.
"""

from __future__ import annotations

import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

LABEL = "com.tabloid.refresh"
WIN_TASK = "tabloid-refresh"
UNIT = "tabloid-refresh"  # systemd user units: tabloid-refresh.{service,timer}


def _esc(value: str) -> str:
    """Escape % so systemd does not read it as a unit-file specifier."""
    return value.replace("%", "%%")


def _arg(value: str) -> str:
    """One path or argument of a unit line: specifier-escaped, and double-quoted
    when it contains whitespace (systemd splits an unquoted line at spaces)."""
    v = _esc(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{v}"' if any(ch.isspace() for ch in v) else v


def _unit_dir() -> Path:
    return Path.home() / ".config" / "systemd" / "user"


def _fire_rule(minutes: int) -> str:
    if 0 < minutes < 60 and 60 % minutes == 0:
        return f"every {minutes} min, on the clock (:00, :{minutes:02d}, ...)"
    marks = ", ".join(f":{m:02d}" for m in range(0, 60, minutes))
    return f"at {marks}"


def unit_texts(base: Path, py: str, minutes: int) -> tuple[str, str]:
    """The (service, timer) unit texts for a refresh every `minutes` minutes."""
    b, p = _arg(str(base)), _arg(py)
    path = _esc(os.environ.get("PATH", ""))
    log = _arg(f"append:{base}/logs/tabloid.log")
    service = (
        "[Unit]\n"
        "Description=tabloid refresh\n"
        "\n"
        "[Service]\n"
        f"WorkingDirectory={b}\n"
        f"ExecStart={p} -m unremarkable --dir {b} run\n"
        f'Environment="PATH={path}"\n'
        f"StandardOutput={log}\n"
        "StandardError=inherit\n"
        # A stalled run (an SSH hang) is killed so later fires still happen:
        # systemd will not start a second instance while this one is active.
        "RuntimeMaxSec=600\n"
        "TimeoutStopSec=20\n"
    )
    # On the clock when the interval divides the hour (systemd rejects a step
    # >= 60), else one explicit OnCalendar line per minute mark.
    if 0 < minutes < 60 and 60 % minutes == 0:
        calendars = [f"OnCalendar=*-*-* *:00/{minutes}:00"]
    else:
        calendars = [f"OnCalendar=*-*-* *:{m:02d}:00" for m in range(0, 60, minutes)]
    timer = (
        "[Unit]\n"
        "Description=tabloid refresh timer\n"
        "\n"
        "[Timer]\n"
        + "\n".join(calendars) + "\n"
        "AccuracySec=10s\n"
        "Persistent=false\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )
    return service, timer


def command(base: Path) -> list[str]:
    py = sys.executable
    if os.name == "nt":  # pythonw avoids a console window flashing every 30 min
        w = Path(py).with_name("pythonw.exe")
        py = str(w) if w.exists() else py
    return [py, "-m", "unremarkable", "--dir", str(base), "run"]


def install(base: Path, minutes: int) -> str:
    cmd = command(base)
    if sys.platform == "darwin":
        logs = base / "logs"
        logs.mkdir(exist_ok=True)
        plist = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_bytes(plistlib.dumps({
            "Label": LABEL, "ProgramArguments": cmd, "WorkingDirectory": str(base),
            # On the clock (:00, :30...) to match the tablet's wake windows.
            **({"StartCalendarInterval": [{"Minute": m} for m in range(0, 60, minutes)]}
               if minutes < 60 and 60 % minutes == 0 else {"StartInterval": minutes * 60}),
            "RunAtLoad": True,
            "StandardOutPath": str(logs / "tabloid.log"), "StandardErrorPath": str(logs / "tabloid.log"),
        }))
        uid = os.getuid()
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/{LABEL}"], capture_output=True)
        subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(plist)], check=True)
        msg = f"Installed LaunchAgent {plist} (every {minutes} min, and at login)"
        home = Path.home()
        if any(base.is_relative_to(home / d) for d in ("Documents", "Desktop", "Downloads")):
            msg += ("\nNOTE: this folder is in a macOS-protected location. The first background run will"
                    "\nshow a prompt like 'python would like to access files in your Documents folder'."
                    "\nClick Allow, or the refresh will wait forever.")
        return msg
    if os.name == "nt":
        tr = subprocess.list2cmdline(cmd)
        import datetime as dt
        now = dt.datetime.now()
        start = (now + dt.timedelta(minutes=minutes - now.minute % minutes)).strftime("%H:%M")
        subprocess.run(["schtasks", "/Create", "/F", "/TN", WIN_TASK, "/SC", "MINUTE",
                        "/MO", str(minutes), "/ST", start, "/TR", tr], check=True)
        subprocess.run(["schtasks", "/Create", "/F", "/TN", WIN_TASK + "-logon", "/SC", "ONLOGON",
                        "/TR", tr], check=True)
        return f"Created scheduled tasks {WIN_TASK} (every {minutes} min) and {WIN_TASK}-logon"
    if sys.platform == "linux":
        probe = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True)
        if probe.returncode == 0:
            unitdir = _unit_dir()
            unitdir.mkdir(parents=True, exist_ok=True)
            # The service appends to BASE/logs/tabloid.log; systemd fails the
            # whole unit with 209/STDOUT if that directory is missing.
            (base / "logs").mkdir(parents=True, exist_ok=True)
            service, timer = unit_texts(base, sys.executable, minutes)
            (unitdir / f"{UNIT}.service").write_text(service, "utf-8")
            (unitdir / f"{UNIT}.timer").write_text(timer, "utf-8")
            try:
                subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
                subprocess.run(["systemctl", "--user", "enable", "--now", f"{UNIT}.timer"], check=True)
            except subprocess.CalledProcessError as e:
                return f"systemctl {e.cmd[-1]} failed (exit {e.returncode}) — the units are in {unitdir}"
            # Re-arm: an already-active timer only picks up a changed OnCalendar when restarted.
            subprocess.run(["systemctl", "--user", "restart", f"{UNIT}.timer"], capture_output=True)
            return (f"Installed systemd user timer {UNIT}.timer — next fire: "
                    f"{_fire_rule(minutes)} (see `systemctl --user list-timers {UNIT}.timer`)")
    line = (f"*/{minutes} * * * * cd {shlex.quote(str(base))} && "
            f"{' '.join(shlex.quote(str(a)) for a in cmd)} "
            f">> {shlex.quote(str(base / 'logs' / 'tabloid.log'))} 2>&1")
    return "Add this line with `crontab -e` (plus an @reboot line if you like):\n" + line


def remove() -> str:
    if sys.platform == "darwin":
        plist = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
        plist.unlink(missing_ok=True)
        return "Removed the LaunchAgent"
    if os.name == "nt":
        for t in (WIN_TASK, WIN_TASK + "-logon"):
            subprocess.run(["schtasks", "/Delete", "/F", "/TN", t], capture_output=True)
        return "Removed the scheduled tasks"
    if sys.platform == "linux":
        unitdir = _unit_dir()
        service, timer = unitdir / f"{UNIT}.service", unitdir / f"{UNIT}.timer"
        if not service.exists() and not timer.exists():
            return f"{UNIT}.timer is not installed"
        subprocess.run(["systemctl", "--user", "disable", "--now", f"{UNIT}.timer"],
                       capture_output=True)
        service.unlink(missing_ok=True)
        timer.unlink(missing_ok=True)
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
        return f"Removed the systemd user timer {UNIT}.timer"
    return "Remove the tabloid line with `crontab -e`"


def status() -> str:
    if sys.platform == "darwin":
        r = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{LABEL}"], capture_output=True, text=True)
        return "Scheduled (LaunchAgent loaded)" if r.returncode == 0 else "Not scheduled"
    if os.name == "nt" and shutil.which("schtasks"):
        r = subprocess.run(["schtasks", "/Query", "/TN", WIN_TASK], capture_output=True, text=True)
        return "Scheduled" if r.returncode == 0 else "Not scheduled"
    if sys.platform == "linux":
        r = subprocess.run(["systemctl", "--user", "is-enabled", f"{UNIT}.timer"],
                           capture_output=True, text=True)
        # is-enabled prints the state ("enabled", "disabled", "masked", ...) and
        # exits non-zero for everything but enabled; "not-found" when silent.
        enabled = r.stdout.strip() or ("enabled" if r.returncode == 0 else "not-found")
        msg = f"{UNIT}.timer: {enabled}"
        t = subprocess.run(["systemctl", "--user", "list-timers", "--no-pager"],
                           capture_output=True, text=True)
        if t.returncode == 0:
            for line in t.stdout.splitlines():
                if UNIT in line:
                    msg += f"\n{line.strip()}"
                    break
        return msg
    return "Check `crontab -l`"
