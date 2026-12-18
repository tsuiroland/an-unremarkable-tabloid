# Changelog

Versioning: SemVer (`MAJOR.MINOR.PATCH`) as git tags on `main`. `main` is the released
line; work happens on feature branches and merges into `main` at release.
PATCH = fixes, MINOR = additive features within a line, MAJOR = a new feature set.

## v3.0 battery refresh (2026-12-16, branch rm1-dashboard)

- tick_on_battery is now minutes: true = every minute (default), false =
  never (deep sleep), N = every N minutes on battery (user ruling 2026-12-16:
  15). clock.json gains tick_battery_minutes (the daemon reads it; the legacy
  tick_on_battery bool is kept for back-compat and maps to 1/0).
- The daemon, on battery, holds the tablet briefly around every N-minute
  window (0/15/30/45) — a short awake span per window, not a continuous hold.
- Config example + geometry tests extended; tests updated for the conversion.

## v3.0-direction4 (2026-12-16, branch rm1-dashboard)

- Live footer power segment (v3.0-D4, per docs/specs/2026-12-16-rm1-dashboard-v3-direction4-footer.md):
  the baked "USB power, clock ticking"/"battery, deep sleep" phrase and the static
  "Tablet NN %" right-footer text are gone; the daemon now draws "usb · NN%" /
  "battery · NN%" live from sysfs on every tick (redraw on change only).
  #power is a reserved blank slot in the PNG; clock.json grows a footer block
  (power_rect/cw/ch/cols); the status-atlas clips: a middle dot in the atlas
  forced rune-counted (not byte-len) atlas sizing — fixed in the daemon.
- Tests: 27 clock tests (layout, parser, composition, overflow), Python
  111 (template blank #power, footer block in clock.json, no baked power text).

## v2.1.0 — 2026-12-16 (branch rm1-dashboard)

- Daily Quote moves under the masthead greeting (it was being cut off in its
  own box); the quote line shows the full sentence with its attribution.
- Hong Kong Markets widget in the old quote box: Hang Seng + a configurable
  basket of HK stocks (config `[finance] symbols`, Yahoo Finance chart
  endpoint, no key), price + day change with ▲/▼, refreshed with every
  scheduled push (30 min); offline falls back to the last cache with its age.
- Pen notes (item 6) fixed and completed end to end: dashboard-pixel
  calibration, SYN-gated stroke capture with a spike filter, dedicated
  flusher + pipelined EPDC updates at the panel's own pace (measured at
  stock-notes parity or better), 1px black pencil, undo/clear/⌫ erase chip,
  chip/strip state from PNG snapshots (framebuffer-sourced state poisoned
  itself), repaints off the pen loop (clear-then-write dropped strokes).
- Mode switch: middle button (KEY_HOME) held 5 s toggles both ways (the
  touch gesture starves while xochitl runs); power button = the only wake.
- Footer ⌧ refresh button: full-screen GC16 (clears e-ink ghosting).
- `tabloid-refresh.timer` re-enabled with a writing-deferral guard
  ($DIR/writing marker; pushes defer mid-stroke, verified both paths).
- Truthful sleep status: the sleep loop draws "sleeping" before suspending.

## v2.0.0 — 2026-12-16 (branch rm1-dashboard)

- Daily Quotes: the quote (network-first, zenquotes.io; day-keyed cache;
  quotes.txt offline fallback) with author + source attribution replaces the
  comic slot; the masthead returns to time-of-day greetings; the comic
  collector is retired.
- Wi-Fi icon in the footer right (connected / weak / off) instead of text.
- Mode switch (item 4): `tabloid-mode` watcher — a finger held still ≥1.5 s on
  the screen toggles dashboard ↔ stock notes UI. Opt-in via
  `[tablet] mode_switch` (default false). The watcher is a transient unit: it
  dies on reboot, so a reboot still returns the tablet to the stock UI, and
  scheduled pushes skip the tablet while the user is in notes mode.

- Daily Quotes: the quote (network-first, zenquotes.io; day-keyed cache;
  quotes.txt offline fallback) with author + source attribution replaces the
  comic slot; the masthead returns to time-of-day greetings; the comic
  collector is retired.
- Wi-Fi icon in the footer right (connected / weak / off) instead of text.
- Mode switch (item 4): `tabloid-mode` watcher — a finger held still ≥1.5 s on
  the screen toggles dashboard ↔ stock notes UI. Opt-in via
  `[tablet] mode_switch` (default false). The watcher is a transient unit: it
  dies on reboot, so a reboot still returns the tablet to the stock UI, and
  scheduled pushes skip the tablet while the user is in notes mode.

## v1.0.0 — 2026-12-09

First released line of the reMarkable 1 wall dashboard ("The Tsui Times"):

- Landscape dashboard rendered on the host and pushed over Wi-Fi: weather (Hong Kong),
  month-view calendar, headlines (CNN / RTHK / Now News), daily comic, footer status line.
- Minute clock daemon on the tablet: glyph atlas, A2 partial ticks (~230 ms), regional
  GC16 cleaning; ticks on battery by user ruling (~13 %/h) with a config switch.
- Sleep loop with :00/:30 wake windows; watchdog restarts xochitl if a push dies mid-stop;
  reboot always returns the tablet to stock (all our units are transient).
- Power button in dashboard mode: short press sleeps (footer shows `sleeping`), press again
  wakes (`awake`); gpio-keys watcher with RTC-alarm safety net; long press = force-off (hardware).
- Footer status word drawn by the daemon in the footer font (Inter 500 atlas), GC16 on
  transitions so words never ghost or overlap.
- Push restarts the clock daemon when the on-disk binary hash changed (version marker file).
- Exits to the stock UI: `uv run tabloid tablet restore`, reboot, or hold-power.