"""Talks to the tablet over SSH (paramiko, so it works the same on macOS,
Windows and Linux without relying on a system ssh/scp/sftp).

Safety rules this module follows:
  * Everything we add lives in one folder (default /home/root/tabloid).
  * The only system change is stopping xochitl (the normal reMarkable UI) while
    the dashboard is shown. `restore` starts it again, and so does a reboot.
"""

from __future__ import annotations

import datetime as dt
import io
import os
import posixpath
import re
import hashlib
import shlex
import sys
import time
from importlib import resources
from pathlib import Path
from typing import Any

import paramiko

DEFAULT_KEY = Path.home() / ".ssh" / "remarkable_dashboard"


class TabletError(RuntimeError):
    pass


def make_key(path: Path) -> None:
    """Create a dedicated key pair: ssh-keygen (ed25519) if present, else paramiko RSA."""
    import shutil
    import subprocess

    path.parent.mkdir(parents=True, exist_ok=True)
    if shutil.which("ssh-keygen"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "tabloid",
                        "-f", str(path)], check=True)
        return
    key = paramiko.RSAKey.generate(3072)
    key.write_private_key_file(str(path))
    Path(str(path) + ".pub").write_text(f"{key.get_name()} {key.get_base64()} tabloid\n")


def load_env(base: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    f = base / ".env"
    if f.exists():
        for ln in f.read_text("utf-8").splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#") and "=" in ln:
                k, _, v = ln.partition("=")
                v = v.strip()
                if v[:1] in "'\"" and v[:1] and v.count(v[0]) >= 2:
                    v = v[1:v.index(v[0], 1)]          # quoted: keep everything inside
                else:
                    v = re.split(r"\s+#", v, maxsplit=1)[0]  # unquoted: drop " # comment"
                env[k.strip()] = v
    env.update({k: v for k, v in os.environ.items() if k.startswith(("RM_", "WAQI_", "TICKTICK_"))})
    return env


SLEEP_UNIT = "tabloid-sleep"
CLOCK_UNIT = "tabloid-clock"
MODE_UNIT = "tabloid-mode"
NOTES_UNIT = "tabloid-notes"


def local_offset() -> int:
    """This computer's UTC offset in seconds (DST-aware), so wake windows follow local time."""
    return int(dt.datetime.now().astimezone().utcoffset().total_seconds())  # type: ignore[union-attr]


def window(every: int, awake: int, now: float | None = None) -> tuple[bool, float]:
    """(inside an awake window?, seconds until it ends / until the next one starts)."""
    now = time.time() if now is None else now
    into = (now + local_offset()) % every
    return (True, awake - into) if into < awake else (False, every - into)


def is_rm2(model: str) -> bool:
    return "reMarkable 2" in model


def show_binary(model: str) -> str:
    """The bundled display program for this tablet. The reMarkable 2 has no hardware display
    controller, so it needs its own (device/rm2); everything else gets the reMarkable 1 one."""
    return "tabloid-show-rm2-armv7" if is_rm2(model) else "tabloid-show-armv7"


def unsupported(model: str, arch: str) -> str | None:
    """Why tabloid can't drive this tablet's screen yet, or None if it can (reMarkable 1 and 2)."""
    known = "reMarkable 1" in model or is_rm2(model)
    if not arch.startswith("armv7") or ("reMarkable" in model and not known):
        return (f"This tablet ({model or 'unknown model'}, {arch}) isn't supported yet; only the reMarkable 1 "
                "and 2 are. Nothing was changed. See README 'Which reMarkable?'.")
    return None


class Tablet:
    def __init__(self, cfg: dict[str, Any], base: Path):
        env = load_env(base)
        t = cfg.get("tablet", {})
        self.every = int(cfg.get("schedule", {}).get("minutes", 30)) * 60
        self.sleep = bool(t.get("sleep", True))
        self.awake = int(t.get("awake_seconds", 180))
        self.host = env.get("RM_HOST") or t.get("host", "10.11.99.1")
        self.user = env.get("RM_USER") or t.get("user", "root")
        self.password = env.get("RM_PASSWORD")
        self.key_path = Path(os.path.expanduser(t.get("key", str(DEFAULT_KEY))))
        self.remote_dir = t.get("remote_dir", "/home/root/tabloid")
        self.client: paramiko.SSHClient | None = None

    # -- connection -------------------------------------------------------
    def __enter__(self) -> "Tablet":
        if not self.client:
            self.connect()
        return self

    def __exit__(self, *exc: object) -> None:
        if self.client:
            self.client.close()

    def connect(self, timeout: float = 8) -> None:
        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        kwargs: dict[str, Any] = dict(hostname=self.host, username=self.user, timeout=timeout,
                                      banner_timeout=timeout, auth_timeout=timeout,
                                      allow_agent=False, look_for_keys=False)
        try:
            if self.key_path.exists():
                try:
                    c.connect(key_filename=str(self.key_path), **kwargs)
                    self.client = c
                    return
                except paramiko.AuthenticationException:
                    if not self.password:
                        raise
            if not self.password:
                raise TabletError("No SSH key installed yet and no RM_PASSWORD in .env")
            c.connect(password=self.password, **kwargs)
            self.client = c
        except (OSError, paramiko.SSHException) as e:
            raise TabletError(f"Cannot reach the tablet at {self.host}: {e}") from e

    def connect_when_awake(self, max_wait: float, say: Any = None) -> None:
        """Keep trying until the tablet answers (it may be asleep until its next window)."""
        deadline = time.time() + max_wait
        told = False
        while True:
            try:
                self.connect()
                return
            except TabletError:
                if time.time() >= deadline:
                    raise
                if say and not told and self.sleep:
                    inside, secs = window(self.every, self.awake)
                    wait = 0 if inside else secs
                    when = (dt.datetime.now() + dt.timedelta(seconds=wait)).strftime("%H:%M")
                    say(f"The tablet is asleep. It wakes by itself at {when}, or press its power button "
                        "to wake it now (it then stays awake 5 minutes). Waiting... (Ctrl+C to stop)")
                    told = True
                time.sleep(5)

    def run(self, command: str, check: bool = True, stdin: bytes | None = None) -> str:
        assert self.client, "not connected"
        chan = self.client.get_transport().open_session()  # type: ignore[union-attr]
        chan.exec_command(command)
        if stdin is not None:
            chan.sendall(stdin)
            chan.shutdown_write()
        out = io.BytesIO()
        err = io.BytesIO()
        while True:
            if chan.recv_ready():
                out.write(chan.recv(65536))
            if chan.recv_stderr_ready():
                err.write(chan.recv_stderr(65536))
            if chan.exit_status_ready() and not chan.recv_ready() and not chan.recv_stderr_ready():
                break
        code = chan.recv_exit_status()
        text = out.getvalue().decode("utf-8", "replace")
        if check and code != 0:
            raise TabletError(f"`{command}` failed ({code}): {err.getvalue().decode(errors='replace').strip()}")
        return text

    def put(self, data: bytes, remote: str, mode: str = "644") -> None:
        """Upload via `cat`, atomically (write to .tmp, then rename)."""
        tmp = remote + ".tmp"
        self.run(f"cat > {shlex.quote(tmp)} && chmod {mode} {shlex.quote(tmp)} && "
                 f"mv {shlex.quote(tmp)} {shlex.quote(remote)}", stdin=data)

    # -- operations -------------------------------------------------------
    def info(self) -> dict[str, str]:
        script = (
            "echo model=$(cat /sys/devices/soc0/machine 2>/dev/null);"
            "echo arch=$(uname -m);"
            "echo firmware=$( (grep -h '^IMG_VERSION' /etc/os-release; grep -h REMARKABLE_RELEASE_VERSION "
            "/usr/share/remarkable/update.conf) 2>/dev/null | head -n 1 | cut -d= -f2 | tr -d '\"');"
            "echo build=$(cat /etc/version 2>/dev/null);"
            "echo xochitl=$(systemctl is-active xochitl);"
            "for d in /sys/class/power_supply/*; do [ -f $d/capacity ] && "
            "echo battery=$(cat $d/capacity)% && echo charging=$(cat $d/status) && break; done;"
            "echo wifi_ip=$(ip -4 -o addr show wlan0 2>/dev/null | awk '{print $4}');"
            "echo free_home=$(df -h /home | awk 'NR==2{print $4}');"
            f"echo installed=$(test -x {self.remote_dir}/tabloid-show && "
            f"test -x {self.remote_dir}/tabloid-clock && echo yes || echo no);"
            f"echo sleep_loop=$(systemctl is-active {SLEEP_UNIT});"
            f"echo clock=$(systemctl is-active {CLOCK_UNIT})"
        )
        out = self.run(script, check=False)
        return dict(ln.split("=", 1) for ln in out.splitlines() if "=" in ln)

    def wifi(self) -> dict | None:
        """Tablet Wi-Fi link: {"state": operstate, "rssi": dBm or None}, None if unreadable."""
        script = ("echo o=$(cat /sys/class/net/wlan0/operstate 2>/dev/null); "
                  "echo r=$(awk '/wlan0/{print}' /proc/net/wireless 2>/dev/null "
                  "| grep -o '-[0-9]* dBm' | head -n 1 | grep -o '-[0-9]*')")
        try:
            out = self.run(script, check=False)
        except Exception:  # noqa: BLE001 - link state is a nicety, never fatal
            return None
        state, rssi = "", None
        import re as _re
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("o="):
                state = line[2:].strip()
            elif line.startswith("r="):
                m = _re.match(r"r=(-?[0-9]+)$", line)
                if m:
                    rssi = int(m.group(1))
        if not state and rssi is None:
            return None
        return {"state": state, "rssi": rssi}

    def battery(self) -> dict[str, Any] | None:
        """{'level': 0-100, 'charging': bool}, read from the fuel gauge in /sys (read-only)."""
        out = self.run("for d in /sys/class/power_supply/*; do [ -f $d/capacity ] && "
                       "echo $(cat $d/capacity) $(cat $d/status) && break; done", check=False).split()
        if not out or not out[0].isdigit():
            return None
        return {"level": int(out[0]), "charging": len(out) > 1 and out[1] in ("Charging", "Full")}

    def install_key(self) -> None:
        pub = Path(str(self.key_path) + ".pub")
        if not self.key_path.exists():
            make_key(self.key_path)
        line = pub.read_text().strip()
        self.run("mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys && "
                 f"(grep -qxF {shlex.quote(line)} ~/.ssh/authorized_keys || "
                 f"echo {shlex.quote(line)} >> ~/.ssh/authorized_keys) && chmod 600 ~/.ssh/authorized_keys")

    def model(self) -> str:
        return self.run("cat /sys/devices/soc0/machine 2>/dev/null", check=False).strip()

    def install(self) -> str:
        arch = self.run("uname -m").strip()
        model = self.model()
        why = unsupported(model, arch)
        if why:
            raise TabletError(why)
        binary = resources.files("unremarkable").joinpath(f"bin/{show_binary(model)}").read_bytes()
        self.run(f"mkdir -p {shlex.quote(self.remote_dir)}")
        self.put(binary, posixpath.join(self.remote_dir, "tabloid-show"), mode="755")
        clock = resources.files("unremarkable").joinpath("bin/tabloid-clock-armv7").read_bytes()
        self.put(clock, posixpath.join(self.remote_dir, "tabloid-clock"), mode="755")
        mode = resources.files("unremarkable").joinpath("bin/tabloid-mode-armv7").read_bytes()
        self.put(mode, posixpath.join(self.remote_dir, "tabloid-mode"), mode="755")
        return self.run(f"{shlex.quote(self.remote_dir)}/tabloid-show -info").strip()

    def busy(self, on: bool) -> None:
        """While a push is in progress the sleep loop stays awake."""
        f = shlex.quote(posixpath.join(self.remote_dir, "busy"))
        self.run(f"mkdir -p {shlex.quote(self.remote_dir)} && touch {f}" if on else f"rm -f {f}", check=False)

    def user_writing(self) -> bool:
        """True while the user is writing in the dashboard's notes strip.

        The notes daemon keeps $DIR/writing fresh during note mode; a push
        would repaint the screen and restart the units mid-stroke, so the
        scheduled refresh defers instead. A marker older than 10 minutes is
        treated as stale (a crashed daemon must not block pushes forever).
        Not connected = no knowledge = do not defer.
        """
        if not self.client:
            return False
        f = shlex.quote(posixpath.join(self.remote_dir, "writing"))
        out = self.run(
            f"test -e {f} && test $(( $(date +%s) - $(stat -c %Y {f}) )) -lt 600 && echo yes || true",
            check=False).strip()
        return out == "yes"

    def show(self, png: bytes, extra: dict[str, bytes] | None = None) -> str:
        d = shlex.quote(self.remote_dir)
        # Both binaries must be present: an install made before the clock existed
        # would otherwise never receive tabloid-clock, and start_clock() would fail.
        if self.run(f"test -x {d}/tabloid-show && test -x {d}/tabloid-clock && echo yes",
                    check=False).strip() != "yes":
            self.install()
        self.put(png, posixpath.join(self.remote_dir, "dashboard.png"))
        for name, data in (extra or {}).items():  # clock.json, the glyph atlas, ...
            self.put(data, posixpath.join(self.remote_dir, name))
        # Stop the normal UI so it doesn't paint over the dashboard, then draw.
        draw = f"{d}/tabloid-show {d}/dashboard.png"
        if is_rm2(self.model()):
            # The rM2 display program takes the screen over from xochitl. If it fails right after
            # we stopped xochitl, start xochitl again rather than leave a frozen screen.
            out = self.run(
                "was=0; if systemctl is-active --quiet xochitl; then was=1; systemctl stop xochitl; sleep 2; fi; "
                f"{draw}; rc=$?; "
                "if [ $rc -ne 0 ] && [ $was = 1 ]; then systemctl start xochitl; fi; exit $rc"
            ).strip()
        else:
            # A tablet-side watchdog makes the stop/draw sequence safe even if this
            # SSH session dies in between (Wi-Fi drop, the host process killed):
            # 180 s later, if neither the stock UI nor one of our units is running,
            # xochitl comes back instead of a frozen screen.
            self.run(
                "nohup sh -c 'sleep 180; systemctl is-active --quiet xochitl || "
                f"systemctl is-active --quiet {SLEEP_UNIT} || "
                f"systemctl is-active --quiet {CLOCK_UNIT} || "
                "systemctl start xochitl' >/dev/null 2>&1 &",
                check=False)
            # Same guard as the rM2 path: a failed draw must not leave a frozen
            # screen with xochitl stopped.
            out = self.run(
                "was=0; if systemctl is-active --quiet xochitl; then was=1; systemctl stop xochitl; sleep 2; fi; "
                f"{draw}; rc=$?; "
                "if [ $rc -ne 0 ] && [ $was = 1 ]; then systemctl start xochitl; fi; exit $rc"
            ).strip()
        if self.sleep:
            self.start_sleeping()
        else:
            self.stop_sleeping()
        # Last, and never fatal: the sleep loop must be managed even if the clock
        # unit cannot start (e.g. systemd 259 pre-checks the executable).
        self.start_clock()  # the daemon decides by power state whether to tick
        return out

    def start_clock(self) -> None:
        """(Re)start the clock daemon as a transient unit: it disappears on reboot.
        A failed start is logged, not raised — it must never abort a push.
        A running daemon is kept while the binary on disk hashes to the marker
        written at the last start; a swapped binary (different hash, or no
        marker) gets a restart so the new code takes effect."""
        binary = shlex.quote(posixpath.join(self.remote_dir, "tabloid-clock"))
        if self.run(f"systemctl is-active {CLOCK_UNIT}", check=False).strip() == "active":
            cur = self.run(f"sha256sum {binary} 2>/dev/null | cut -d' ' -f1", check=False).strip()
            mark = self.run(f"cat {shlex.quote(posixpath.join(self.remote_dir, 'clock-version'))} 2>/dev/null",
                            check=False).strip()
            if cur and cur == mark:
                return  # the running daemon is current
        self.stop_clock()
        d = shlex.quote(self.remote_dir)
        out = self.run(f"systemd-run --unit={CLOCK_UNIT} --collect {d}/tabloid-clock -dir {d} "
                       f"2>&1 || echo __clock_start_failed__", check=False)
        if "__clock_start_failed__" in out:
            print(f"warning: clock not started: {out.strip()}", file=sys.stderr)
            return
        # Marker for the next push: which binary this process was started from.
        self.run(f"sha256sum {binary} 2>/dev/null | cut -d' ' -f1 > "
                 f"{d}/clock-version", check=False)

    def stop_clock(self) -> None:
        self.run(f"systemctl stop {CLOCK_UNIT} 2>/dev/null; systemctl reset-failed {CLOCK_UNIT} 2>/dev/null; true",
                 check=False)

    def mode(self) -> str:
        """The on-device mode marker the watcher writes: "notes", "dashboard" or ""."""
        d = shlex.quote(posixpath.join(self.remote_dir, "mode"))
        return self.run(f"cat {d} 2>/dev/null", check=False).strip()

    def mode_watcher_active(self) -> bool:
        """True while the finger-gesture watcher unit is running on the tablet.
        A notes marker is only honoured while this is true: the marker survives a
        reboot but the watcher does not, so after a reboot pushes must resume."""
        return self.run(f"systemctl is-active {MODE_UNIT}", check=False).strip() == "active"

    def start_mode(self, enabled: bool) -> None:
        """Start the mode watcher (finger long-touch toggles dashboard/notes) as a
        transient unit, mirroring start_clock: a running watcher is kept while the
        binary on disk hashes to the marker written at the last start. Never fatal.
        It dies on reboot, so a reboot still returns the tablet to the stock UI."""
        if not enabled:
            return
        d = shlex.quote(self.remote_dir)
        blob = resources.files("unremarkable").joinpath("bin/tabloid-mode-armv7").read_bytes()
        local_sha = hashlib.sha256(blob).hexdigest()
        # Reference the LOCAL binary's hash, not the remote one: the remote file
        # only changes when we upload, so comparing it would never detect a newer
        # build (this silently kept outdated watchers in place).
        active = self.run(f"systemctl is-active {MODE_UNIT}", check=False).strip() == "active"
        mark = self.run(f"cat {d}/mode-version 2>/dev/null", check=False).strip()
        if active and mark == local_sha:
            return  # the running watcher is current
        binary = shlex.quote(posixpath.join(self.remote_dir, "tabloid-mode"))
        self.put(blob, posixpath.join(self.remote_dir, "tabloid-mode"), mode="755")
        self.stop_mode()
        out = self.run(f"systemd-run --unit={MODE_UNIT} --collect {d}/tabloid-mode -dir {self.remote_dir} "
                       f"2>&1 || echo __mode_start_failed__", check=False)
        if "__mode_start_failed__" in out:
            print(f"warning: mode watcher not started: {out.strip()}", file=sys.stderr)
            return
        self.run(f"printf %s {local_sha} > {d}/mode-version", check=False)

    def stop_mode(self) -> None:
        self.run(f"systemctl stop {MODE_UNIT} 2>/dev/null; systemctl reset-failed {MODE_UNIT} 2>/dev/null; true",
                 check=False)

    def start_note(self, enabled: bool) -> None:
        """Start the pen-notes daemon as a transient unit, mirroring start_mode:
        upload-on-demand, hash-vs-marker restart, never fatal. The daemon itself
        resets note mode when a new page is pushed (it watches dashboard.png)."""
        if not enabled:
            return
        d = shlex.quote(self.remote_dir)
        blob = resources.files("unremarkable").joinpath("bin/tabloid-notes-armv7").read_bytes()
        local_sha = hashlib.sha256(blob).hexdigest()
        binary = shlex.quote(posixpath.join(self.remote_dir, "tabloid-notes"))
        active = self.run(f"systemctl is-active {NOTES_UNIT}", check=False).strip() == "active"
        mark = self.run(f"cat {d}/notes-version 2>/dev/null", check=False).strip()
        if active and mark == local_sha:
            return  # the running daemon is current
        self.put(blob, posixpath.join(self.remote_dir, "tabloid-notes"), mode="755")
        self.stop_note()
        out = self.run(f"systemd-run --unit={NOTES_UNIT} --collect {binary} -dir {self.remote_dir} "
                       f"2>&1 || echo __notes_start_failed__", check=False)
        if "__notes_start_failed__" in out:
            print(f"warning: notes daemon not started: {out.strip()}", file=sys.stderr)
            return
        self.run(f"printf %s {local_sha} > {d}/notes-version", check=False)

    def stop_note(self) -> None:
        self.run(f"systemctl stop {NOTES_UNIT} 2>/dev/null; systemctl reset-failed {NOTES_UNIT} 2>/dev/null; true",
                 check=False)

    def start_sleeping(self) -> None:
        """(Re)start the sleep loop as a transient unit: it disappears on reboot."""
        # A Windows checkout with autocrlf has CRLF here, which the tablet's shell can't run.
        script = resources.files("unremarkable").joinpath("bin/sleep-loop.sh").read_bytes().replace(b"\r\n", b"\n")
        path = posixpath.join(self.remote_dir, "sleep-loop.sh")
        self.put(str(local_offset()).encode(), posixpath.join(self.remote_dir, "offset"))
        current = self.run(f"cat {shlex.quote(path)} 2>/dev/null", check=False).encode()
        active = self.run(f"systemctl is-active {SLEEP_UNIT}", check=False).strip() == "active"
        args = f"{self.every} {self.awake}"
        running_args = self.run(f"systemctl show -p ExecStart --value {SLEEP_UNIT} 2>/dev/null", check=False)
        if active and current == script and f"sleep-loop.sh {args} " in running_args + " ":
            return
        self.stop_sleeping()
        self.put(script, path, mode="755")
        self.run(f"systemd-run --unit={SLEEP_UNIT} --collect /bin/sh {shlex.quote(path)} {args}")

    def stop_sleeping(self) -> None:
        self.run(f"systemctl stop {SLEEP_UNIT} 2>/dev/null; systemctl reset-failed {SLEEP_UNIT} 2>/dev/null; true",
                 check=False)

    def restore(self) -> None:
        self.stop_note()
        self.stop_mode()
        self.stop_clock()
        self.stop_sleeping()
        self.run("systemctl start xochitl")

    def backup(self, dest: Path) -> int:
        """Copy the tablet's documents folder to `dest` as a tar file."""
        assert self.client
        dest.parent.mkdir(parents=True, exist_ok=True)
        chan = self.client.get_transport().open_session()  # type: ignore[union-attr]
        chan.exec_command("tar -C /home/root/.local/share/remarkable -cf - xochitl")
        size = 0
        with open(dest, "wb") as f:
            while True:
                chunk = chan.recv(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                size += len(chunk)
        if chan.recv_exit_status() != 0:
            raise TabletError("backup failed")
        return size

    def uninstall(self) -> None:
        self.restore()
        self.run(f"rm -rf {shlex.quote(self.remote_dir)}")
