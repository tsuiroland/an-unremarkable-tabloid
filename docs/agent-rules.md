# Agent rules for this fork (rm1-dashboard)

The environment protects agent-instruction files (`CLAUDE.md`, `AGENTS.md`) from
being written by an agent, so the project rules live here. Paste this section into
`CLAUDE.md` yourself if you want agents to load it automatically.

## Layout

- `docs/layout.md` is the single source of truth for what goes where: regions, exact
  pixel geometry, typography, trim order and the change procedure. The design doc only
  points at it.
- To change the layout: edit `docs/layout.md` and `docs/layout-mock.html`, re-render the
  mock, mirror the change in `unremarkable/templates/dashboard.html`, run
  `uv run tabloid preview`, and keep the geometry tests green (clock rect, no overflow in
  either axis, same layout on every screen).

## The clock must coincide with the page

- The page draws `HH:MM` as five cells of `1ch` (each character centred in its cell,
  starting 38 px into the 600 px `#clock` box). Never add `font-variant-numeric:
  tabular-nums` or `letter-spacing` to `#clock`, and never change the glyph template
  alone: the tablet daemon blits the atlas cells on top of the page clock every minute,
  so the two must stay pixel-identical. `tests/test_clock_geometry.py::
  test_page_clock_equals_daemon_blit` proves it — it goes red when either side drifts.
- The rect in `clock.json` is the box of the five glyph cells, trimmed to the digits' ink
  band — not the whole `#clock` box (which contains a header rule a tick would erase).
- The waveform for ticks was measured on the device, never assumed: see `docs/clock.md`.

## Tablet safety (always)

- Never `disable` or `mask` xochitl. It is stopped only for the seconds a page is drawn,
  and restarted if the draw fails.
- Only `/home/root/tabloid` is written. Nothing persistent is installed: the clock daemon
  and the sleep loop are transient systemd units, so a reboot always returns to the stock
  UI.
- Back up the notebooks before any change on the tablet
  (`uv run tabloid tablet backup`, or a tar of
  `/home/root/.local/share/remarkable/xochitl`).
- Do not install Toltec on firmware 3.30 (soft-brick risk; it also repartitions `/home`).
- USB (`10.11.99.1`) is for setup and maintenance; pushes go over Wi-Fi only.
- Before a device step, arm a watchdog on the tablet that restarts xochitl if the step
  dies halfway (`nohup sh -c 'sleep 240; systemctl start xochitl' &`).
- You cannot overwrite a running binary over scp ("text file busy"): stop the unit first.

## Secrets

- `config.toml` and `.env` are git-ignored and never committed. Never echo an iCal secret
  address or a password; the placeholder token in the docs stays a placeholder.

## Working method

- Push after every task — design, layout, flow, data dictionary, plan, ledger, code,
  battery log: everything goes to the fork as it is written.
- Plan: `docs/plans/2026-12-08-rm1-dashboard.md`. Execution ledger:
  `.superpowers/plans/2026-12-08-rm1-dashboard/progress.md` (resume from the ledger and
  `git log`, never from memory).
- Tests: `uv run pytest -q` (host side) and `cd device && go vet ./... && go test ./...`
  (tablet side). Device binaries are cross-compiled with the command in `docs/build.md`
  and their sha256 recorded there.
- Look at the first real render yourself: tests cannot see clipping, a wrong figure
  style, or a wrapped label. Read the tablet's framebuffer back over SSH when you need
  to see what the panel holds (`dd if=/dev/fb0`, RGB565, line length 2816).
- Record on-device results in `docs/acceptance.md`; measurements and their method in
  `docs/clock.md` and `docs/battery.md`.
