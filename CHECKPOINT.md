# CHECKPOINT — v2.1.0 shipped (2026-12-16, tag v2.1.0, branch rm1-dashboard)

## v2.1.0
- Daily quote moved under the masthead greeting (full sentence + author on
  one line; it was being cut off in its own box).
- Hong Kong Markets widget in the old quote box: Hang Seng + configurable HK
  basket (`[finance] symbols`, Yahoo chart endpoint, no key), price + ▲/▼
  day change, refreshed by the 30-min scheduled push; offline = last cache
  with age. Source: unremarkable/sources/finance.py.
- unremarkable/http.py RENAMED to webget.py — a module named http.py inside
  the package shadowed the stdlib whenever the package dir hit sys.path
  (uv editable reinstalls trigger it): `import urllib.request` then fails
  with "'http' is not a package".
- Tests updated to the v2.1 contracts (chips include erase+refresh; the
  refresh chip is a footer chip, outside the notes bar; masthead quote shows
  author only). 111 Python + 19+12+23 Go all green.

## State: SHIPPED
All v2.0 items live on the tablet: daily quote, Wi-Fi footer icon, comic
retired, old 3-column layout (canonical), mode switch, pen notes with
undo/clear/erase. The notes-ink debugging saga is SOLVED end to end.

## The notes pipeline (final architecture)
- **Mapping** (verified on the dashboard's own pixels):
  `panelX = (rawY + 34) × 0.08925`, `panelY = (20977 − rawX) × (−0.08925)`
  — swapped frame, fbY mirrored, ioctl scales, no crop. Chip taps land
  dead-center; 5-point LSQ residuals ≤ 18px.
- **Capture**: one ink point per SYN report (per-axis events pair stale
  coordinates → staircases). Spike filter drops >150px/sample (real fast
  strokes reach ~75px). Pencil width: 1px light / 2px hard, pure black
  (1px gray is dithered to invisibility by the panel).
- **Display**: dedicated flusher goroutine (pen loop never blocks); two
  EPDC updates in flight (panel busy back-to-back); flush gate 150ms —
  user-tuned by feel over the 100/120/140/150/160/180 ladder (100-120
  choppy, 180 chunkier; just under the panel's ~165ms update rhythm);
  DU waveform (A2 drops thin strokes; gray edges = slow path).
- **Measured vs stock notes** (frame analysis of user videos): dashboard
  median ink-burst cadence 267ms vs stock 334ms — at parity or better.
  Remaining "smoothness" delta = stock's 2px gray pencil look (parked A/B).
- **Chip/strip state**: active chip = light gray wash from PNG snapshots;
  strip restore = the pushed PNG's quadrant pixels. NO fb-derived saves —
  fb captures raced the push's paint and poisoned chips/strip black twice.
- **Erase**: ⌫ chip toggles stroke-level eraser (14px hit radius); exactly
  one active chip at a time (draw steps back while erasing).

## Ops rules (hard-won)
1. NEVER run `tabloid-notes -probe` while the daemon listens — two readers
   on /dev/input/event0 split the event stream (corrupt strokes, stuck
   pen guards). Same for event2 vs xochitl (touch gesture starves).
2. Transient units (systemd-run) are forgotten on stop — recreate via
   systemd-run or push. Binary overwrites need the unit stopped (ETXTBSY).
3. `uv run tabloid push` skips reinstalling existing binaries (`test -x`):
   scp + unit restart for binary redeploys; the push IS needed for
   template/notes.json changes (it re-renders + restarts units).
4. fb dumps: row stride 2816 bytes (xres_virtual 1408), NOT 2808 — decoding
   at 2808 shears the image (the old "zigzag" observations = this artifact).
5. cyttsp5 touch = type-B MT: ABS_MT_TRACKING_ID only, no BTN_TOUCH.
6. Mode switch: middle button (KEY_HOME 102) hold 5s, both directions;
   finger-hold 1.5s also works in dashboard mode. Power button (KEY_POWER
   116) = the ONLY wake source; the middle button does NOT wake from sleep.
7. Tablet sleeps ~3 min after the last activity (awake windows :00/:30
   ±3min, 5 min after a power-button wake). The dashboard's "awake" footer
   = render-time state, not live. Pen on glass also wakes. BusyBox: no
   pkill.
8. xochitl pinch-zoom pans the panel (yoffset) — verify with
   `tabloid-show -info`; epdc.Open resets the pan to 0 on open.
9. Go shadowing (`x, err :=` inside an if reusing an outer x) bit twice —
   assign, never :=, when reusing an outer variable.

## Architecture (device/notes/main.go)
- Event loop goroutine: pen events → penState.step → handle → painter
  paints into buf (mutex-guarded); snapshots (chips + quad) from the PNG.
- Flusher goroutine (20ms tick, 160ms gate): pops the pending bbox under
  the mutex, copies it, WriteRect + pipelined EPDC DU updates; repaints
  (enter/undo/clear) are routed here too — never on the pen loop.
- epdc.FB: Update calls serialized (mu); Submit/Wait split for pipelining;
  per-update completion markers.

## Deploy / verify commands
    cd device && GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 \
      go build -trimpath -ldflags='-s -w' -o ../unremarkable/bin/tabloid-notes-armv7 ./notes/
    # binary: stop unit, scp, chmod, systemd-run --unit=tabloid-notes ... -dir /home/root/tabloid
    uv run tabloid push            # for template/notes.json changes; restarts units
    ssh root@192.168.50.177 'journalctl -u tabloid-notes --no-pager -n 3'

## v2.0 closed out (2026-12-16)
- `tabloid-refresh.timer` RE-ENABLED (30-min pushes, logs → logs/tabloid.log).
  Guard: the notes daemon keeps $DIR/writing fresh during note mode; the CLI
  checks it before any tablet interaction and defers ("refresh deferred") —
  verified both paths live. Stale marker (>10 min) never blocks pushes.
- Footer ⌧ refresh button (notes.json chip "refresh"): full-screen GC16 from
  the pushed page — clears e-ink ghosting; ends note mode, strokes kept.
- Sleep status truthful: sleep-loop.sh runs `tabloid-clock -status sleeping`
  before suspending; the clock daemon draws "awake" on its next tick after
  wake. (E-ink can't change while asleep — "sleeping" is the last true word.)

## Backlog (post-2.0, optional)
- 2px dark-gray pencil A/B (stock's exact look — wider gray survives dithering).
- Flush gate 160→100ms (first-dot latency, marginal).
- Pixel-level eraser (current: stroke-level, 14px hit radius).
- Strokes file unbounded — consider a cap/auto-trim.

## Probe protocol with user
Fixed-length capture windows + "done" replies. Tablet sleeps fast: fetch
logs immediately after wake. Wi-Fi 192.168.50.177; USB 10.11.99.1 = power/
maintenance only. Everything through this checkpoint is on GitHub.
