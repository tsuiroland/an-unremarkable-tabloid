# Acceptance record — on-device checks (plan Tasks 11–12; A1–A11 are defined in the design)

Environment: reMarkable 1.0, firmware 3.30.0.117, kernel 5.4.70-v1.6.4-rm10x, systemd 259;
host `omarchyl`; code on branch `rm1-dashboard-impl` (first push at commit 848bd34);
pushes over Wi-Fi `192.168.50.177`, USB `10.11.99.1` for setup and maintenance only.
All times HKT on 2026-12-09.

## Install and first push (Task 12)

| Step | Result | Evidence |
|------|--------|----------|
| Backups (before anything touched the tablet) | done | `~/Projects/rm1-backup/xochitl-2026-12-09.tar.gz` 517 MB, 8,522 entries, 422 notebooks, gzip ok; a second full tar by `tabloid tablet setup` (898.2 MB) under `backup/` |
| `RM_HOST=10.11.99.1 uv run tabloid tablet setup` (03:35:52) | ok | `Found reMarkable 1.0 (armv7l)`, key present, `Screen: xres=1404 yres=1872 xres_virtual=1408 yoffset=0 bpp=16 line_length=2816` |
| A3 — feeds live | pass | 03:10: CNN 4, RTHK 3, Now News 0 items inside the 3 h window (newest Now News item 4 h old; 10 inside 24 h) — alive, overnight lull |
| First push over Wi-Fi (03:38:30) | ok | `dashboard updated on the tablet`; on the tablet: xochitl inactive, `tabloid-sleep` active, `tabloid-clock` active (pid 1267), `clock.json` = rect 103,85 119×525 cell 105×119 A2, offset 28800 |
| A4 — per-minute clock on USB power | pass | journal: `tick 03:38` at start, `tick 03:39` at 03:39:00, `tick 03:40` at 03:40:00; the framebuffer read back at 03:40:25 shows **03:40** where the page had drawn 03:38, rest of the page intact |
| A5 — USB unplugged | **pending — needs hands** | procedure below |
| A6 — reboot returns to stock | pass | `reboot` at 03:40:57; at 03:42:15: uptime 71 s, xochitl active (pid 192), 0 tabloid units, 422 `*.metadata` files before and after, Wi-Fi back on 192.168.50.177; re-push at 03:42:39 ok, clock ticking again (`tick 03:42`) |

## A5 — for the user to check (two minutes, tablet in hand)

1. Unplug the USB cable. Within 60 s the daemon must stop ticking and drop its hold:
   `ssh root@192.168.50.177 'journalctl -u tabloid-clock -n 3; ls /home/root/tabloid/hold'`
   → the last line is `on battery ("Discharging"): hold removed, idle` and `hold` is gone.
2. By the end of the 3-minute wake window the tablet sleeps: pings stop
   (`ping -c3 192.168.50.177`), and answer again around the next :00 / :30.
3. Plug USB back in: `journalctl -u tabloid-clock -n 3` shows ticks again.

## Not verifiable from here

Ghosting and flash of the A2 ticks need eyes on the panel; if the 15-minute GC16 clean is
not enough, set `waveform = "DU"` in `config.toml` (see `docs/clock.md`).
