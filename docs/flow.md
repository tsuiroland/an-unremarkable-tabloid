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
5. Tablet: `tabloid-clock` sees `clock.json` changed (mtime) and redraws the time as soon
   as `busy` is gone. Battery: with `clock.tick_on_battery` (default true, user ruling
   2026-12-09) the daemon keeps ticking and holds the tablet awake; with it off the sleep
   loop puts the tablet back to sleep after the window and the page shows the host-rendered
   snapshot time.

## 3. Clock daemon (`tabloid-clock`, tablet)

```
loop every second
├─ reload clock.json when its mtime changed      ► policy + geometry + atlas
├─ busy fresh (< 5 min)?                         ► skip this tick (a push is drawing)
├─ read /sys/class/power_supply/bq27441-0/status
├─ Charging / Full / Not charging
│  ├─ touch hold (every 30 s)                    ► sleep loop never suspends
│  ├─ minute boundary reached?                   ► blit HH:MM from atlas into rect;
│  │                                               MXCFB_SEND_UPDATE {A2, PARTIAL, rect}
│  └─ 15 min since last clean?                   ► same rect with GC16 (clears ghosting)
├─ Discharging + clock.tick_on_battery (default true, user ruling 2026-12-09)
│  └─ same as above: ticks and holds (~13 %/h; the tablet no longer sleeps)
└─ Discharging + tick_on_battery off, or status unreadable
   └─ rm -f hold; do not touch fb0; sleep 60      (sleep loop owns the tablet)
```

Power button (user ruling 2026-12-09, `tablet.power_button_sleep`, default true): while the
dashboard is up xochitl is stopped and with it the stock power-button handler, so the daemon
watches `gpio-keys` itself. A short press suspends the tablet a second later, removes `hold`
and stops the clock unit — the tablet then behaves like a stock tablet on battery (sleeps
between the :00/:30 windows); press again to wake, and the next push brings the dashboard
and the daemon back. An unreadable or missing button device simply leaves the button inert. The press is also visible on
the panel: before suspending, the daemon draws `sleeping` into the footer slot (`status` in clock.json,
atlas `status-glyphs.png`, right after the power phrase), and the awake marker the suspend script leaves
behind turns it back into `awake` on resume; a page redraw erases the word and the daemon puts it back
on its next reload.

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
With `clock.tick_on_battery` on, the daemon also touches `hold` while on battery, so the
tablet stays awake and the clock keeps ticking; the sleep loop only governs when the policy
is off or no daemon is running (e.g. right after a reboot).

## 5. Mode switch

```
           USB plugged                     USB unplugged, tick_on_battery on (default)
                                              USB unplugged, tick_on_battery off
status: Discharging ───────► Charging/Full ───────► Discharging ───────► Discharging
daemon: idle, no hold      touching hold, ticking  touching hold, ticking  rm hold, idle
tablet: sleeps between win. never sleeps           never sleeps             sleeps after next win.
screen: snapshot (host)    live HH:MM (daemon)     live HH:MM (daemon)      last page + last tick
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
