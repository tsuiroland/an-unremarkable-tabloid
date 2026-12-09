# Acceptance record — A1–A11 (design §7), plan Tasks 12 and 15

Environment: reMarkable 1.0, firmware 3.30.0.117, kernel 5.4.70-v1.6.4-rm10x, systemd 259;
host `omarchyl` (Omarchy, systemd user session, no cron); code on branch `rm1-dashboard`
(built on `rm1-dashboard-impl`, fast-forwarded); pushes over Wi-Fi `192.168.50.177`, USB
`10.11.99.1` for setup and maintenance only. All times HKT on 2026-12-09; host-side checks
ran 04:04–04:07 at commit 9ae5c34, where `uv run pytest -q` → **85 passed**.

| # | Check | Result | Command → output |
|---|-------|--------|------------------|
| A1 | Demo page: three columns, month grid, comic box, clock slot; PNG 1404×1872 with 16 grey levels | pass | `tabloid --dir /tmp/rm1-a1 preview --demo --no-open`; PIL: `preview (1872, 1404) panel (1404, 1872) levels 16 all multiples of 17: True`; ids `month`, `comic`, `news`, `clock` present in the HTML |
| A2 | Unit tests: 3-hour window, Google News suffix strip, Now News mapping, dead feed skipped, clock rect after rotation | pass | `uv run pytest -q tests/test_headlines.py tests/test_clock_geometry.py tests/test_comic.py` → `29 passed` |
| A3 | Feed gate (live): every feed has ≥ 1 item within 24 h | pass | `extras.headlines(feeds, 10, 24)` → `CNN 10`, `RTHK 即時新聞 10`, `Now 新聞 10`, exit 0 (inside 3 h at 03:10: 4 / 3 / 0 — an overnight lull, not a dead feed) |
| A4 | Tablet after setup + push: page visible, clock advances every minute, no full-page flash on a tick | pass | `pidof tabloid-clock` → 655; journal `tick 04:03 … tick 04:06 (A2, ~238 ms)` at each :00; three framebuffer dumps 65 s apart (04:04:49 / 04:05:54 / 04:06:59): clock-box sha256 `28f7f91f…` → `3e252c50…` → `b0826142…` (changes every minute) while the rest-of-page sha256 is `9a41b10b…` in all three (nothing else is repainted); the panel read back over SSH shows the page as rendered |
| A5 | Unplug USB: hold gone within 60 s, asleep by the end of the wake window, ticks resume on replug | **pending — needs hands** | procedure below; the code paths are unit-tested (`powerState("Discharging")` → idle, `held()` in the sleep loop) but were not exercised on the device |
| A6 | Reboot → `pidof xochitl` > 0, notebook count unchanged | pass | `reboot` 03:40:57 → 03:42:15: uptime 71 s, xochitl active (pid 192), 0 tabloid units, 422 `*.metadata` files before and after, Wi-Fi back on 192.168.50.177; re-push 03:42:39 ok |
| A7 | Battery %/h for both modes in `docs/battery.md` | **pending — needs hands** | method and commands are written in `docs/battery.md`; the ≈13 %/h awake figure is a design estimate, labelled as such |
| A8 | `systemctl --user list-timers` shows the next :00/:30; a manual service start pushes | pass | `tabloid-refresh.timer` enabled; `list-timers` → `NEXT Wed 2026-12-09 04:30:00 HKT`, LAST 04:00:07; manual start → `Result=success`, log `dashboard updated on the tablet` 03:52:03; the automatic 04:00:07 fire logged `dashboard updated` at 04:00:17 (10 s into the 180 s wake window) |
| A9 | Comic: different image on consecutive dates, the 08:30 pick is stable all day, dead sources → "No comic today" | pass | `tests/test_comic.py` and `test_comic_none_fallback` (part of the 29 above) |
| A10 | Month view: today inverted, dots = event count (max 4), a 6-row month fits, the night screen lists tomorrow | pass | `tests/test_month.py` + `tests/test_template_render.py` → `21 passed`; on the live page the 9th is inverted under WED |
| A11 | Screens at 09:00 / 13:00 / 23:00: the same three-column layout, only the masthead and the Today/Tomorrow list differ | pass | `test_every_screen_same_layout` |

"No full-page flash" is read as "no pixels outside the clock box change on a tick" (the
framebuffer evidence in A4). Whether the A2 tick itself flashes needs eyes on the panel:
`docs/clock.md` has the one-command witness re-run, and `waveform = "DU"` is the fallback
if the 15-minute GC16 clean is not enough.

## Install and first push (Task 12)

| Step | Result | Evidence |
|------|--------|----------|
| Backups (before anything touched the tablet) | done | `~/Projects/rm1-backup/xochitl-2026-12-09.tar.gz` 517 MB, 8,522 entries, 422 notebooks, gzip ok, sha256 `96d1c583…`; a second full tar by `tabloid tablet setup` (898.2 MB) under `backup/` |
| `RM_HOST=10.11.99.1 uv run tabloid tablet setup` (03:35:52) | ok | `Found reMarkable 1.0 (armv7l)`, key present, `Screen: xres=1404 yres=1872 xres_virtual=1408 yoffset=0 bpp=16 line_length=2816` |
| First push over Wi-Fi (03:38:30) | ok | `dashboard updated on the tablet`; on the tablet xochitl inactive, `tabloid-sleep` active, `tabloid-clock` active (pid 1267), `clock.json` = rect 103,85 119×525 cell 105×119 A2, offset 28800 |
| Hardened binaries (commit 20c8713) deployed 03:45 | ok | sha256 on the tablet == `docs/build.md` (clock `0e2b66e0…`, show `b6af5b1d…`); daemon restarted: `tick 03:46 (A2, 241 ms)` |
| Final binaries (commit df25e79) deployed 04:35 | ok | sha256 on the tablet == `docs/build.md` (clock `811f58b0…`, show `4f9d5010…`); pushed from the main checkout: `tick 04:35 (A2, 226 ms)`; the push armed the tablet-side watchdog, which exited at 04:38:06 without touching xochitl (our units were active) |

## Battery policy change (2026-12-09, user request, after A5 was run)

`clock.tick_on_battery = true` is now the default: the clock keeps ticking on battery and the
tablet stays awake while the daemon runs (~13 %/h). A7b (deep-sleep drain) and the
"tablet sleeps between windows" half of A5 therefore describe the `tick_on_battery = false`
mode, or the state right after a reboot. Verified on the tablet with a fake power file:
`tabloid-clock -dir /tmp/tb -power /tmp/tb/pstatus -once` with `Discharging` ticks; with
`tick_on_battery: false` it stays idle and drops `hold`.

## A5 — for the user to check (two minutes, tablet in hand)

1. Unplug the USB cable. Within 60 s the daemon must stop ticking and drop its hold:
   `ssh root@192.168.50.177 'journalctl -u tabloid-clock -n 3; ls /home/root/tabloid/hold'`
   → the last line is `on battery ("Discharging"): hold removed, idle` and `hold` is gone.
2. By the end of the 3-minute wake window the tablet sleeps: pings stop
   (`ping -c3 192.168.50.177`) and answer again around the next :00 / :30.
3. Plug USB back in: `journalctl -u tabloid-clock -n 3` shows ticks again.

## How to see the panel from the host

`dd if=/dev/fb0 bs=2816 count=1872` over SSH is the visible framebuffer (RGB565, line
length 2816); rotating it 90° clockwise gives the landscape page. It shows what the EPDC
was asked to draw — ghosting is physical and needs eyes.
