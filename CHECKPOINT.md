# CHECKPOINT — notes-ink debugging (2026-12-16, branch rm1-dashboard)

## Current state
- **Pen→screen mapping: SOLVED & verified.** Dashboard-tap calibration:
  `panelX = (rawY + 34) × 0.08925`, `panelY = (20977 − rawX) × (−0.08925)`
  — swapped frame, fbY mirrored, scales = ioctl geometry (1404/15725),
  NO crop. Chip taps land dead-center; 5-point LSQ residuals ≤ 18px.
- **Stroke capture: SOLVED & verified.** Recorded point streams are smooth
  (median delta 2–4 px at ~120 Hz). Ink points emit only on SYN reports
  (per-axis events paired stale coordinates → staircase garbage).
- **Mode switch: WORKING.** Middle button (KEY_HOME 102) held 5 s toggles
  dashboard ↔ stock notes, both directions. Touch finger-hold 1.5 s also
  works in dashboard mode (xochitl stopped → no event competition).
- **OPEN PROBLEM: ink display.** User: "laggy, not showing properly, the S
  was missing." The *recorded* data is good, so this is purely the display
  path. Tried: A2 waveform (drops thin compact strokes — the missing "s"),
  DU (still "not showing properly"), dedicated flusher goroutine (removes
  loop-blocking delay). Next diagnostic: PHOTO of the tablet screen compared
  against the plotted recorded strokes — determines faded vs misplaced vs
  dropped ink (three different bugs).

## Hard-won debugging rules
1. NEVER run `tabloid-notes -probe` while the daemon listens: two readers on
   /dev/input/event0 split the event stream randomly (corrupt strokes, stuck
   pen guards).
2. Transient systemd units (systemd-run) are FORGOTTEN on stop: `systemctl
   start tabloid-notes` fails after a stop. Recreate via systemd-run or push.
3. `uv run tabloid push` SKIPS reinstalling binaries that already exist on
   the tablet (`test -x` guard). Manual scp + unit restart needed for
   redeploys; stop the unit first (ETXTBSY blocks overwriting a running
   binary).
4. Framebuffer dumps: real row stride = 2816 bytes (xres_virtual = 1408),
   NOT 1404×2 = 2808. Decoding at 2808 shears the image — earlier "zigzag"
   observations were this artifact.
5. cyttsp5 touch (event2) NEVER emits BTN_TOUCH — it is type-B MT:
   ABS_MT_TRACKING_ID (57) ≥ 0 = down, −1 = lift.
6. xochitl pinch-zoom pans the panel (yoffset) — verify with
   `tabloid-show -info`; epdc.Open now resets the pan to 0 on open.
7. Tablet sleeps deep after ~3 min idle (sleep-loop.sh: awake 180 s around
   :00/:30 boundaries, or 300 s after a power-button wake). First button
   press only wakes it; e-ink keeps showing the last frame so you can't
   tell. Dashboard clock frozen = asleep. Pen on glass also wakes it.
8. Tablet BusyBox: no pkill; use systemctl. Power button = KEY_POWER 116,
   middle = KEY_HOME 102, both on event1 (gpio-keys).

## Architecture (device/notes/main.go)
- Event loop goroutine: pen events → penState.step → handle → painter paints
  into buf (mutex-guarded).
- Flusher goroutine (20 ms): flush(20ms) → pops pending bbox under mutex →
  WriteRect + EPDC DU partial update with per-update completion-marker wait
  (paces to panel, never blocks pen).
- Dedicate follow-ups: waveform choice (DU vs A2), flush gate interval,
  repaint (GC16) on enter/undo/clear.

## Deploy / verify commands
    cd device && GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 \
      go build -trimpath -ldflags='-s -w' -o ../unremarkable/bin/tabloid-notes-armv7 ./notes/
    uv run tabloid push            # restores dashboard + restarts units
    # mode binary same pattern with ./mode/ → tabloid-mode-armv7
    ssh root@192.168.50.177 'journalctl -u tabloid-notes --no-pager -n 3'

## Probe protocol with user
Fixed-length capture windows + "done" replies. Tablet sleeps fast: fetch
logs immediately after wake. Wi-Fi 192.168.50.177; USB 10.11.99.1 = power/
maintenance only. Commits through fa47c7b + this checkpoint are on GitHub.
