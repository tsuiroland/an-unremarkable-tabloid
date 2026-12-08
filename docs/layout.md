# Layout — rM1 dashboard (landscape)

Part of the design (`docs/specs/2026-12-08-rm1-dashboard-design.md`). This file is the single
place to change *what goes where*; the mock `docs/layout-mock.html` + `docs/layout-mock.png`
show the current state, and `unremarkable/templates/dashboard.html` implements it.
Flow: `docs/flow.md`. Fields: `docs/data-dictionary.md`.

## 1. Canvas and orientation

- Page rendered by Chromium: **1872 × 1404 px (landscape)**, white background, pure black ink,
  greys only for labels and rules (the panel has 16 greys, no colour).
- Rotation to the panel: `dashboard.rotate = 90` → 1404 × 1872 portrait framebuffer. Page-left
  maps to the panel's portrait bottom edge, so the tablet stands in landscape with that edge on
  the left. If you want the cable on the other side use `rotate = 270` and re-run the clock-rect
  test (the daemon reads the rect from `clock.json`, nothing else changes).
- Margins: 48 px on all four sides (`inset: 48px`). Content box: 1776 × 1308.

## 2. Region map

```
┌──────────────────────────────────────────────────────────────────────────────────────┐ 48
│  The Tsui Times (title)                 TUESDAY · December 8                        │
│                                                               17:30  ◄─ #clock         │  header 180
├──────────────────────────────┬──────────────────────────────┬────────────────────────┤ rule 5
│  WEATHER (580)               │  CALENDAR (560)              │  NEWS (592)            │
│  [icon] 21°C                 │  TODAY                       │  CNN · PAST 3 H        │
│  Feels like 20° · Cloudy     │   09:30 Standup              │   headline …           │
│  AQI 45 Moderate             │   11:00 Design review …      │   …×10                 │
│  18  19  20  21  22  23 …    │   14:00 1:1 with Sam         │  RTHK 即時新聞 · 過去 3 小時│
│  21° 20° 20° 19° 19° 18° …   │   19:30 Team sync            │   標題 …               │
│  Wed 9  ☁ ▬▬▬ 23° 17° 10%    │  TOMORROW · WED 9            │   …×10                 │
│  Thu 10 ☀ ▬▬▬ 24° 18°  0%    │   10:00 Dentist              │  NOW 新聞 · 過去 3 小時  │
│  Fri 11 ☂ ▬▬▬ 22° 16° 20%    │   15:00 Budget call …        │   標題 …               │
│  Sat 12 ☁ ▬▬▬ 20° 14°  5%    │  THURSDAY 10                 │   …×10                 │
│  Sun 13 ☀ ▬▬▬ 21° 15°  0%    │   09:00 Board prep           │                        │
│  ──────────────────────      │  FRIDAY 11                   │                        │
│  TODAY AT A GLANCE           │   13:00 Flight CX 251        │                        │
│  Next: Team sync 19:30       │  Nothing else through Sunday │                        │
│  2 meetings left · 0 due     │                              │                        │
│  ▬▬▬▬▬▬▬▬▬▬▬░░░░ day 72 %     │                              │                        │
├──────────────────────────────┴──────────────────────────────┴────────────────────────┤ rule 5
│  Updated 17:30 · USB power · clock ticking           Tablet 100 % · reMarkable 1      │  footer 56
└──────────────────────────────────────────────────────────────────────────────────────┘ 48
```

## 3. Geometry (page pixels; x, y from the top-left of the 1872 × 1404 page)

| Region | x | y | w | h | Notes |
|---|---|---|---|---|---|
| Header | 48 | 48 | 1776 | 180 | flex row: title left, date + clock right; 5 px rule below |
| Title | 48 | ~108 | ≤ 1000 | 84 | Fraunces italic, weight 420 |
| Date line | right-aligned | 48 | auto | 32 | "TUESDAY · December 8": weekday 24 px caps, day 28 px Fraunces bold |
| **`#clock`** | **1224** | **87** | **600** | **150** | fixed box; HH:MM Fraunces 700, 150 px, tabular figures, right-aligned. Host draws the snapshot time; the daemon blits into the same box (rect from `clock.json`) |
| Main | 48 | 257 | 1776 | 945 | grid `580 / 560 / 592`, gap 22, 1.5 px rules between columns |
| Weather column | 48 | 257 | 580 | 945 | sections top-down: now, feels, AQI, hourly, 5-day; glance block pinned to the bottom |
| Calendar column | 650 | 257 | 560 | 945 | Today, Tomorrow, following days; note pinned to the bottom |
| News column | 1232 | 257 | 592 | 945 | three feed sections in `headlines.feeds` order |
| Footer | 48 | 1350 | 1776 | 56 | "Updated HH:MM · power · clock" left; tablet battery + model right; 5 px rule above |

Worked example of the rotation mapping for the daemon (PIL `rotate(90, expand=True)`,
counter-clockwise): page rect `(x, y, w, h)` → panel rect `(y, 1872 − x − w, h, w)`.
For `#clock`: `(1224, 87, 600, 150)` → `(87, 48, 150, 600)` in the 1404 × 1872 framebuffer.
The plan contains a test that puts a black box in the slot and checks the rotated PNG.

## 4. Typography (px; fonts bundled in `unremarkable/fonts/`)

| Element | Font | Size | Other |
|---|---|---|---|
| Title | Fraunces italic 420 | 84 | letter-spacing −1 |
| Clock | Fraunces 700 | 150 | line-height 150, letter-spacing −6, tabular figures |
| Temperature | Fraunces 640 | 200 | line-height .82; unit superscript 80 |
| Section heads (`h2`, day heads, kickers) | Inter 700 | 24 / 20 | uppercase, letter-spacing 3, 1.5 px rule below |
| Body (feels, AQI, events, next) | Inter | 26–27 | line-height 1.25 |
| Event time, stats | Inter 600 | 22 | grey `#3a3a3a` |
| Hourly labels / rain % | Inter 600 | 19 | grey `#6e6e6e` |
| Headlines | Inter (+ Noto Sans CJK HK) | 23 | line-height 27, one line, ellipsis |
| Footer | Inter 500 | 22 | grey `#3a3a3a` |

## 5. Content rules per region

- **Clock**: host renders `HH:MM` of the render time (24 h, HKT). On USB power the daemon
  overwrites it every minute with the same glyphs (atlas from the same font), so both modes
  look identical. The date line above it is host-rendered only (refreshed every 30 min).
- **Weather**: now (icon + temperature), feels-like + today's text + rain %, AQI, next 10 hours
  (label, icon, temp), 5 days (name, icon, high/low bar, rain %). Today's row first.
- **Today at a glance** (bottom of the weather column): next event + "in", meetings left, due
  today, day-progress bar. First block to drop if the column overflows.
- **Calendar**: Today (max 6 events), Tomorrow (max 4), each following day up to 2 events, through
  `calendar.days_ahead` (3). Event = time (92 px column) + title (2-line clamp). With no events
  the day shows a one-line note. With no calendar configured, a single "No calendar configured"
  note and the column stays otherwise empty.
- **News**: one section per feed in `headlines.feeds` order (CNN, RTHK 即時新聞, Now 新聞);
  kicker "<feed> · past 3 h" (localized per feed name); up to `per_feed` (10) items, newest
  first, each one line with ellipsis. A feed with no items inside the window is omitted.
- **Footer**: "Updated HH:MM · USB power, clock ticking | battery, deep sleep" left; "Tablet
  NN % · reMarkable 1" right.

## 6. Overflow and trim priority

The page never scrolls (`overflow: hidden`), so when content exceeds a region it is trimmed in
this order, never shrunk below the sizes in §4:

1. Weather column: drop the glance block, then the AQI line.
2. Calendar column: drop following days from the end, then Tomorrow's last events, then Today's.
3. News column: drop items from the bottom of the **last** feed first, then the previous feed
   (reverse `feeds` order) — CNN keeps its ten longest.
4. Headlines never wrap to two lines in this layout (see variant B).

Fit check (30 headlines present, the worst case) is measured by the mock's title line:
`chromium --headless=new --dump-dom docs/layout-mock.html | grep -o '<title>[^<]*'` must show
`cols(scroll/client)=945/945 945/945 945/945` — equal pairs mean no overflow.

## 7. Variants considered for later

- **B — CNN two-line clamp, 6 items**: English headlines read whole; costs four CNN items and
  ~100 px, so RTHK/Now drop to 9 each. Change: `.hl` two-line clamp, per-feed `per_feed`.
- **C — News on the left, weather on the right**: for a desk where the reader sits closer to the
  right. Change: reorder the grid columns.
- **D — Portrait (1404 × 1872 page, `orientation = portrait`, `rotate = 0`)**: not designed;
  would stack weather over a two-column calendar | news body.
- **E — Hourly as 12 cells**: fits if the weather icons shrink to 30 px.

## 8. How to change the layout

1. Edit this file (§3–§6) and `docs/layout-mock.html`; re-render the mock (command in the mock's
   header comment) and check the title line for overflow.
2. Mirror the change in `unremarkable/templates/dashboard.html` (same CSS values, Jinja markup).
3. `uv run tabloid preview --demo` → `out/preview.png` must match the mock; the clock-rect test
   must still pass (the rect is measured, so moving `#clock` is safe).
4. Commit mock, PNG, this file and the template together.
