# v2.0 spec — rm1 wall dashboard, second feature set (PLAN ONLY)

Date: 2026-12-09. Status: planning; nothing here is implemented.
Release: tag `v2.0.0` on `main` when the branch merges (SemVer-on-main, see CHANGELOG.md).
Working branch when kicked off: `rm1-dashboard-v2`.

Item 1 of the 2026-12-09 request (footer sleeping/awake word) shipped in v1.0.0 instead.

## 2) Daily Quotes (replaces the masthead)

- Masthead "The Tsui Times" becomes **Daily Quotes**; under it the quote text and an
  attribution line: `— author, source`.
- Fetch happens on the host at push time (the host has internet; the tablet stays a
  push-only device, so battery + Wi-Fi keeps working by construction).
- Primary source candidate: zenquotes.io (free, no key, author field, attribution required
  by its terms). Fallback chain: last good quote cached in `out/quotes-cache.json`, then a
  static fallback quote in config. Rotation: one quote per day (date-seeded).
- Config: `[quotes] enabled, api, cache, fallback`.
- Tests: fixture parsing, cache fallback on fetch failure, masthead + attribution render.

## 3) Wi-Fi status in the footer

- At push time the host probes the tablet over SSH: `/sys/class/net/wlan0/operstate` plus
  RSSI from `/proc/net/wireless` (no extra tooling on the tablet).
- Footer gains `Wi-Fi OK (-52 dBm)` / `Wi-Fi down` / `Wi-Fi ?`; a down link is also printed
  in the host push log. Always on, no config.

## 4) Switching dashboard ↔ notes on the device

- Remote exits stay: `tabloid tablet restore` (stock UI), `tabloid push` (dashboard back).
- New, opt-in `[tablet] mode_switch` (default false): a resident watcher unit, enabled at
  boot by install. Boot behaviour stays stock-looking (xochitl runs, watcher idle); the
  dashboard only ever starts from a button action. This relaxes the old "reboot = stock"
  guarantee only in the sense that a watcher process exists at boot — USER DECISION needed.
- Gesture: long press ≥ 1.5 s toggles modes. Dashboard running → stop our units, start
  xochitl. xochitl running → start sleep loop + clock, redraw the last `dashboard.png`,
  stop xochitl. Short press keeps sleep/wake (dashboard mode only).

## 5) Daily Laugh: bigger, from the internet

- Layout v3: the comic slot grows (wider and taller; mock + `docs/layout.md` updated first).
- Default source stays curated and reliably licensed: xkcd (CC BY-NC, daily, native width
  fetched at push time and downscaled to the slot). Open meme APIs (reddit etc.) are a
  config-addable source but carry NSFW/licence risk — USER DECISION on whether to add any.
- Image cached in `out/` like the comic today; fetch failure keeps the previous image.

## 6) Middle quadrant: handwritten notes with the EMR pen + erase

- Spike first, on device with xochitl stopped: capture the Wacom digitizer (event0) while
  writing; confirm coordinates, pressure, proximity, and whether anything resembles an
  eraser signal (the rM1 pen has no button and no eraser end).
- Design: a small Go note daemon listens while note mode is active; strokes go to the
  framebuffer with regional DU/A2 updates; the layer is stored under `/home/root/tabloid/`
  and redrawn by the daemon after every page push (a GC16 page redraw must not eat notes).
- Erase input is the open question (USER DECISION): candidates — (a) an on-screen eraser
  chip in the quadrant tapped with the pen (erase last stroke / erase all), (b) a footer
  chip, (c) a hover gesture if the spike shows hover data.
- Note mode is a sub-state of dashboard mode and interacts with item 4's toggle.
- Known risks: i.MX6SL input latency, regional update budget per stroke, pen jitter.

## Open decisions (user)

1. Quote source and rotation (zenquotes daily vs per-push vs other).
2. Meme/comic sources: curated comics only, or add open meme endpoints.
3. Erase input mechanism for notes.
4. Accept the boot-enabled watcher for on-device mode switching (item 4).
5. Note-mode entry gesture (double short press? long press reserved for mode toggle?).
## Deferred from 1.0: proportional status word

The footer word uses uniform 1ch cells in the footer's own face/colour (the daemon's
verified blit path). Per-letter natural advances were built (atlas advances + a
proportional blit) but the blit's panel geometry never matched hand-derived
expectations in tests, and on-device it would render as a solid block; deferred
until it can be validated against a real panel with a witness test.

Lesson recorded the hard way: `color.Gray.Y` is **uint8** (Gray16 is the uint16 one).
Any arithmetic on it — the 17-level grey snap included — must run at int width or
`g+8` overflows (255+8 -> 7) and silently zeroes the image. That single byte width
caused a full debug cycle on 2026-12-09; the snap now runs in int width and is
covered by a unit test.

## Progress — 2026-12-09

Implemented on rm1-dashboard (in flight, not yet released as v2.0.0):

- Item 3 (Wi-Fi in the footer): `Tablet.wifi()` reads wlan0 operstate + the first dBm
  reading from /proc/net/wireless; the push probes it and the footer right span shows
  "Tablet N % · Wi-Fi OK (-NN dBm) · reMarkable 1" (down / ? when unreadable).
  No config, always on.
- Item 2 (Daily Quotes): heading is now **Daily Quotes** everywhere (the time-of-day
  greetings no longer override the title — explicit user ruling, 2026-12-09); under the
  masthead, the quote text and an attribution line with the source of record. Fetch is
  network-first (zenquotes.io by default) with a day-keyed cache in out/ and the local
  quotes.txt as offline fallback — cache is used with "(cached)" suffix.
  Works host-side, so battery + Wi-Fi keeps working by construction.
  NOTE: the existing v1.0 quotes.txt source is retained as the offline fallback.
- Item 5 (bigger comic): the comic slot is now 557x380 (was 557x300); contain-fit and
  16-grey pipeline unchanged. Default sources stay the curated internet set
  (warandpeas / pdl / theycantalk / xkcd) — open meme APIs remain a user decision.
- Deferred from 1.0: proportional letter-spacing of the footer word (see section above).

Still pending (need user decisions or the deferred work):

- Item 6 (pen notes + erase): spike first (Wacom digitizer while the dashboard is up),
  then the erase mechanism needs a user ruling.

## Item 4 — implemented (2026-12-09 evening)

Deviations from the plan above, both deliberate:

- The gesture is a FINGER held still ≥1.5 s on the touchscreen, not the power
  button: the button is taken (short = sleep, long = hardware reset below the
  OS), the rM1 pen has no button, and xochitl ignores finger input entirely —
  so one gesture works in both modes and collides with nothing. The watcher
  cancels on movement, a second finger, early release, or pen proximity.
- The watcher is a TRANSIENT unit started by each push (like tabloid-clock),
  not a boot-enabled /etc unit: it survives the dashboard↔notes switch in both
  directions, dies on reboot, and nothing is written outside /home/root. The
  old "reboot = stock" guarantee is therefore intact; the gesture returns with
  the next push. This is the accepted trade-off vs. the planned boot-enabled
  unit (which would have written /etc/systemd/system).
- Scheduled pushes skip the tablet while the user is in notes mode (marker
  file `mode` + live watcher check); a manual `tabloid push` always takes the
  screen back. Notes mode entry from item 6 will share this toggle (spec §6).
- Config: `[tablet] mode_switch` (default false); the user's config.toml sets
  it true (user accepted, 2026-12-09 evening). `-toggle=notes|dashboard` on the
  binary gives the host a scripted switch for tests.
- Item 6 (pen notes + erase): spike first (Wacom digitizer while the dashboard is up),
  then the erase mechanism needs a user ruling.
