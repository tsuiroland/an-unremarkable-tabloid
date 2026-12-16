# v3.0 Direction 4 — live footer status (PLAN ONLY)

Date: 2026-12-16. Status: planning; nothing here is implemented.
Scope: the left-hand footer only. The page layout, columns, clock blit and the
v2.1 `awake`/`asleep` word are untouched.

## The problem (as found, 2026-12-16)

Today the left footer is baked into the pushed PNG at render time:

```
Updated 17:30 · USB power, clock ticking  awake
```

- **Updated 17:30** — correct at push, but the time is frozen between the pushes
  (every 30 min); "updated" time goes stale silently.
- **USB power / battery** — baked at push time from the host-side probe
  (`device.py::battery()`), so plugging/unplugging USB 10 minutes later leaves the
  footer lying.
- **"clock ticking"** — always true, never changes, adds nothing.
- **awake/asleep** — drawn live by the daemon (v2.1 status at 2026-12-16) — this
  is the right pattern; it stays.

The right footer (`Tablet 100 %` + reMarkable 1 + ⟳ refresh + Wi-Fi icon) is
unaffected in v3.0-Direction-4 except that the static `Tablet NN %` moves left
(below).

## Architecture (what exists today)

```
host render (Chromium, every 30 min)
   └─ page paints footer (left span content, right span content)
   └─ render.py measures #status geometry -> out/clock.json
         {clock, status:{x,y,w,h}, status_cw/ch, status_font_size, ...}
on-tablet (tabloid-clock, A2 partial updates, per-minute tick)
   └─ draws clock digits (HH:MM) in #clock cells
   └─ draws status word ("awake"/"asleep") in #status cells (16-grey, same face)
```

The daemon already owns an empty-in-PNG span and draws live; Direction 4 extends
that to the other span of the left footer.

## Design

### Host (render + template)

Left footer becomes (nothing baked into `#power`):

```html
<span>Updated {{ updated }} · <span id="power"></span><span id="status"></span>{% for p in problems %} · <span class="warn">{{ p }}</span>{% endfor %}</span>
```

- `#updated` — host-baked static marker of when the page was last rendered
  ("Updated 17:30"). Honest, changes every push, no live-tracking pretend.
  (Alternative, explicitly rejected for this scope: daemon-drawn
  "Updated 12 min ago" countdown — needs the render epoch in the daemon and adds
  per-minute blits. Revisit as a later tweak if wanted.)
- `#power` — **blank in the PNG**. One faint baked fallback text is allowed if the
  dead-daemon case reads as empty (see `.power-fallback`, CSS grey).
- Footer CSS: `#power` uses the same 1-char cells as `#status` (same font size,
  same #status-anchored baseline) — geometry travels in `clock.json` like the
  status rect.
- Data-side: `render.py` extends the `status` block into a general `footer` block
  in `clock.json`:
  ```json
  "footer": {"power_rect": [x,y,w,h], "cw": Nw, "ch": Nh, "fallback_color": "#aaa"}
  ```
- Right footer: drop the static `Tablet NN %` (moves live, left). Keep
  `reMarkable 1`, Wi-Fi icon and the `⟳ refresh` chip exactly as is.
- `battery.level`/`battery.charging` remain host-side data (used for the low-battery
  screen and `power_button_sleep`) — they just stop being painted into the footer
  statically.

### Daemon (`device/clock/main.go`)

New `footerLive` half, alongside the existing `status`:

- At startup (and on `SIGUSR`-less re-read per minute like the clock blit):
  1. Read `/sys/class/power_supply/*` — iterate, take the first `capacity`+`status`
     (identical probe to `device.py::battery()`, keep parity so the two sides
     agree).
  2. Compose the power phrase:
     - charging (status `Charging`/`Full`) → `USB · NN%`
     - otherwise → `Battery · NN%`
  3. Redraw on change (compare strings; no per-minute blit if unchanged).
  4. Draw into `#power` via the same 1ch-cell blit path as the status word
     (`statusCellsLayout`-equivalent, same `cw`/`ch`, same A2 partial update).
- The status word (`awake`/`asleep`, v2.1 fix) stays untouched — it keeps drawing
  after the power segment.
- Fast path: `awake/asleep` + power both change in the same minute (wake) —
  both draw on that tick; blits are cheap, no special-casing.

### Failures / dead cases

| Case | Behavior |
|---|---|
| Tablet deep-sleeps on battery (tick off) | Daemon is off; footer = host fallback text only (`Updated 17:30` + nothing). Screen is asleep; no lie. |
| Daemon killed / reboot mid-refresh | Same as above (blank #power). Status word also gone (unchanged from v2.0 default). |
| Host render fails mid-push | Page stays as-is (last successful push); footer honest. |
| Daemon re-reads on wake | Power phrase + status redrawn on the first tick after wake — fresh. |

## Tests

- **Go**: `footerCellsLayout` mirror-tests the status layout tests (anchor, short
  words hang bottom-left, unknown chars → -1 / skip); sysfs probe parser test
  (first-match on grep, `NN%` string).
- **Python/snapshot**: template renders with `#power` blank and **no** `clock ticking`
  string in the output; `clock.json` carries the `footer` block. Existing status
  tests unchanged.
- **Host E2E** (after push): `ssh root@<tablet> journalctl ... -n 5 | grep power`
  sessions show the power phrase drawn; `ssh ... cat /sys/class/power_supply/*/status`
  matches what the footer shows.

## Deploy / ops

1. `uv run pytest -q` (green) + `cd device && go test ./...` (green).
2. Rebuild `tabloid-clock-armv7` (A2 default) — stop `tabloid-clock` unit, scp,
   chmod, restart unit (<10 s).
3. `uv run tabloid push` (template/clock.json change) — daemon picks up the new
   `footer` block on next daemon reload/restart.
4. Verify over SSH: journal tick + live power phrase; toggling USB plug/unplug
   flips the text within a minute.
5. CHANGELOG + CHECKPOINT at close-out; `v3.0.0-dev` tag only when the whole
   v3 feature set is done.

## Risks

- The daemon now reads sysfs every tick — trivial (it already probes every minute).
- The `#power` measurement must match the status-font anchor or the word drifts
  vertically — share the same `make_glyphs` face/metrics (status atlas) rather than
  a new atlas.
- Loading a stale clock.json without a `footer` block must degrade to the status
  behavior alone (daemon tolerates a missing block).
- Right footer `Tablet NN %` disappears — low risk (it's a duplicate of the left).
- Someone bakes a page where sysfs is missing (USB unplug mid-render) — the page
  still renders, `#power` stays blank, the daemon redraws on next tick.

## Not in scope (separate cards)

- `updated 12 min ago` countdown (later polish).
- Right-footer refresh (anything beyond dropping the static battery %).
- First Direction-3/5/6 ideas; Direction 1 screens; Direction 2 briefing.

## Acceptance

- Left footer shows `Updated` + live `USB · NN%` / `Battery · NN%` + `awake`/`asleep` —
  no static "clock ticking", no stale power word.
- Plugging/unplugging USB flips the phrase within a minute of the change.
- A dead daemon leaves `Updated …` as the only text; nothing lies.
- Tests + journal evidence on the tablet.

## Rollout gate

Before any tablet-visible change is pushed: user A/B-tests the blit on the real
panel (mirroring the flush-gate/pencil ladder precedent) and signs off the exact
text form ("USB · 87%" vs "USB power · 87%").
