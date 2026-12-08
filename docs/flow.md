# System flow — rM1 dashboard

Companion to `docs/specs/2026-12-08-rm1-dashboard-design.md`. Names of files, units and
commands are the ones the implementation must use; the data dictionary is `docs/data-dictionary.md`.

## 1. Components

```
omarchyl (host, HKT)                                    reMarkable 1 (tablet, stock 3.30)
───────────────────────────────                         ──────────────────────────────────────────
systemd user timer  tabloid-refresh.timer               /home/root/tabloid/
  every :00 and :30                                       dashboard.png        last pushed page
        │                                                 clock.json          clock rect in panel px
        ▼                                                 clock-glyphs.png    digit atlas (0-9, :)
uv run tabloid push   (unremarkable)                      tabloid-show        draws a PNG, GC16 full
  data.py  ── sources (Open-Meteo, iCal, RSS/JSON news)   tabloid-clock       minute ticks, A2 partials
  render.py ── HTML → Chromium → 16-grey PNG              sleep-loop.sh       deep sleep between windows
  device.py ── paramiko SSH ──────────────────────────►   offset, busy, hold control files
                                                          transient units: tabloid-sleep, tabloid-clock
```

Nothing on the tablet survives a reboot: every program and unit lives under `/home/root/tabloid`
or is a transient `systemd-run` unit. xochitl (stock UI) is only stopped, never disabled.

## 2. Refresh cycle (every 30 minutes, host-driven)

1. `tabloid-refresh.timer` fires at :00 / :30 and starts `tabloid-refresh.service`
   (`uv run tabloid push`, quiet exit if the tablet is offline).
2. `data.py` fetches, each source failing on its own: Open-Meteo (current, hourly, daily),
   every iCal URL, the headline feeds (items older than `max_age_hours` dropped, capped at
   `per_feed`), the daily comic (ordered sources, one deterministic pick per date, image →
   `out/comic.png`; new at the 08:30 tick), optional tasks / sports / On-this-day / quotes.
   The calendar is also reduced to the month grid (`month`) plus today's (or tomorrow's on the
   night screen) events.
3. `render.py` renders `templates/dashboard.html` with Jinja, screenshots it in headless
   Chromium at 1872×1404 (landscape), rotates by `dashboard.rotate` (90) and snaps to the
   panel's 16 greys → `out/dashboard.png` 1404×1872. It also measures `#clock` with Playwright,
   maps the box through the rotation and writes `out/clock.json`; `clock-glyphs.png` is
   regenerated whenever the slot size or font changes.
4. `device.py` connects with retries until the tablet's awake window (first 180 s after the
   boundary, or while a `hold` younger than 10 minutes exists), then: `touch busy` → stop xochitl → upload
   `dashboard.png`, `clock.json`, `offset` (and the atlas when its hash changed) →
   `tabloid-show dashboard.png` (one GC16 update, ~2.5 s) → make sure the transient units
   sleep-loop and tabloid-clock are running → remove `busy`.
   Before xochitl is stopped, a detached watchdog is armed on the tablet itself: 180 s
   later it starts xochitl again if neither the stock UI nor one of our units is running,
   so a push whose SSH session dies mid-way cannot leave a frozen screen.
5. Tablet, USB power: `tabloid-clock` sees `clock.json` changed (mtime) and redraws the time
   as soon as `busy` is gone. Battery: the sleep loop puts the tablet back to sleep after the
   window; the page shows the snapshot time rendered by the host.

## 3. Clock daemon (`tabloid-clock`, tablet, USB power)

```
loop every second
├─ read /sys/class/power_supply/bq27441-0/status
├─ Discharging ──► rm -f hold; do not touch fb0; sleep 60; continue   (sleep loop owns the tablet)
└─ Charging / Full
   ├─ touch hold (every 30 s)                 ► sleep loop never suspends
   ├─ busy fresh (< 5 min)?                   ► skip this tick (a push is drawing)
   ├─ clock.json mtime changed since last draw ► redraw now
   ├─ minute boundary reached?                ► blit HH:MM from atlas into rect;
   │                                            MXCFB_SEND_UPDATE {A2, PARTIAL, rect}
   └─ 15 min since last clean?                ► same rect with GC16 (clears ghosting)
```

Local time = tablet clock + `offset` (host UTC offset in seconds; HKT = 28800, no DST).
Exit on SIGTERM (transient unit stop). Never writes outside `/dev/fb0` and `/home/root/tabloid`.

## 4. Sleep loop (battery, unchanged tabloid behaviour)

Awake window = first `awake_seconds` (180) after every `schedule.minutes` (1800) boundary of
local time. Inside a window or while `hold`/fresh `busy` exists: stay awake. A `hold` is
ignored once it is 10 minutes old (`held()` in `sleep-loop.sh` checks mtime < 600 s), so a
daemon that stops touching it — or a host that crashed mid-maintenance — cannot keep the
tablet awake forever. Otherwise arm the
RTC (`/sys/class/rtc/rtc0/wakealarm`) for the next window and `echo mem > /sys/power/state`.
A power-button wake keeps it awake 300 s. Wi-Fi is off in suspend; the framebuffer is kept.

## 5. Mode switch

```
           USB plugged                           USB unplugged
status: Discharging ───────────────► Charging/Full ───────────────► Discharging
daemon: idle, no hold               touching hold, ticking          rm hold, idle
tablet: sleeps between windows      never sleeps                    sleeps after next window
screen: snapshot time (host)        live HH:MM (daemon)             last page + last ticked time
```

## 6. Recovery paths

| Situation | What brings what back |
|---|---|
| Reboot the tablet | Stock UI (xochitl) — nothing of ours survives; re-run `tabloid push` to resume |
| Remove everything | `tabloid tablet restore` (restores sleep image, stops units) |
| Firmware update | Root partition replaced, our files under `/home/root` stay; re-run `tablet setup` |
| Host asleep / off | No pushes; last page stays; clock keeps ticking on USB power |
| Daemon crash | Transient unit exits; page stays; next push restarts it |

## 7. Failure matrix

| Failure | Behaviour |
|---|---|
| One news feed down or empty in the window | That feed's section is skipped; others render |
| All headline feeds down | News column omitted; layout reflows |
| Tablet offline at the window | Push exits quietly; next window catches up |
| Push overlaps a tick | `busy` rule: daemon skips ticks until the push finishes, then redraws |
| Glyph atlas missing | Daemon draws nothing; the host-rendered snapshot time remains visible |
| `clock.json` missing | Daemon stays idle until the first push writes it |
