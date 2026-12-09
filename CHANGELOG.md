# Changelog

Versioning: SemVer (`MAJOR.MINOR.PATCH`) as git tags on `main`. `main` is the released
line; work happens on feature branches and merges into `main` at release.
PATCH = fixes, MINOR = additive features within a line, MAJOR = a new feature set.

## Unreleased (v2.0 line, branch rm1-dashboard)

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