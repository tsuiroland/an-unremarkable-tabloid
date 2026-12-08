# Layout — rM1 dashboard (landscape), v2

Part of the design (`docs/specs/2026-12-08-rm1-dashboard-design.md`). This file is the single
place to change *what goes where*; the mock `docs/layout-mock.html` + `docs/layout-mock.png`
show the current state, and `unremarkable/templates/dashboard.html` implements it.
Flow: `docs/flow.md`. Fields: `docs/data-dictionary.md`.

v2 (8 Dec 2026): the calendar column became a **month view** with today's events below it; a
**daily comic** ("Daily laugh", changes at 08:30) took the bottom of the weather column, and
the 5-day forecast became a row of cards to make room. v1 (list-style calendar, glance block)
is kept in git history — see §9.

## 1. Canvas and orientation

- Page rendered by Chromium: **1872 × 1404 px (landscape)**, white background, pure black ink,
  greys only for labels and rules (16 greys, no colour).
- Rotation to the panel: `dashboard.rotate = 90` → 1404 × 1872 portrait framebuffer. Page-left
  maps to the panel's portrait bottom edge, so the tablet stands in landscape with that edge on
  the left. Cable on the other side: `rotate = 270`, re-run the clock-rect test.
- Margins: 48 px on all four sides. Content box: 1776 × 1308.

## 2. Region map

```
┌──────────────────────────────────────────────────────────────────────────────────────┐
│  The Tsui Times                 TUESDAY · December 8                                │
│                                                               17:30  ◄─ #clock      │  header 180
├──────────────────────────────┬──────────────────────────────┬────────────────────────┤
│  WEATHER (580)               │  December 2026          W50  │  NEWS (592)            │
│  ☁  21°C                     │  SUN MON TUE WED THU FRI SAT │  CNN · PAST 3 H        │
│  Feels like 20° · Cloudy     │  29  30   1   2   3   4   5 │   headline …           │
│  AQI 45 Moderate             │   6   7 [8]  9  10  11  12 │   … ×10                │
│  18  19  20  21  22  23 …    │             ●●●● ●●  ●   ● │  RTHK 即時新聞 · 過去 3 小時│
│  21° 20° 20° 19° 19° 18° …   │  13  14  15  16  17  18  19 │   標題 …               │
│ ┌────┐┌────┐┌────┐┌────┐┌────┐│  20  21  22  23  24  25  26 │   … ×10                │
│ │WED ││THU ││FRI ││SAT ││SUN ││  27  28  29  30  31   1   2 │  NOW 新聞 · 過去 3 小時   │
│ │23/17││24/18││22/16││20/14││21/15│ TODAY · TUE 8            │   標題 …               │
│ └────┘└────┘└────┘└────┘└────┘│  09:30 Standup             │   … ×10                │
│  DAILY LAUGH · 08:30         │  11:00 Design review …      │                        │
│ ┌──────────────────────────┐ │  14:00 1:1 with Sam         │                        │
│ │      comic image         │ │  19:30 Team sync            │                        │
│ │  War and Peas · "title"  │ │  Tomorrow: 10:00 Dentist …  │                        │
│ └──────────────────────────┘ │                              │                        │
├──────────────────────────────┴──────────────────────────────┴────────────────────────┤
│  Updated 17:30 · USB power · clock ticking              Tablet 100 % · reMarkable 1   │  footer 56
└──────────────────────────────────────────────────────────────────────────────────────┘
```

## 3. Geometry (page pixels; x, y from the top-left of the 1872 × 1404 page)

| Region | x | y | w | h | Notes |
|---|---|---|---|---|---|
| Header | 48 | 48 | 1776 | 180 | flex row: title left, date + clock right; 5 px rule below |
| Title | 48 | ~108 | ≤ 1000 | 84 | Fraunces italic, weight 420 |
| Date line | right-aligned | 48 | auto | 32 | "TUESDAY · December 8": weekday 24 px caps, day 28 px Fraunces bold |
| **`#clock`** | **1224** | **87** | **600** | **150** | fixed box; HH:MM Fraunces 700, 150 px, each character centred in a 1ch cell (105 px), the five cells starting 38 px into the box. Host draws the snapshot time; the daemon blits the same cells (rect from `clock.json`) |
| Main | 48 | 257 | 1776 | 1032 | grid `580 / 560 / 592`, gap 22, 1.5 px rules between columns |
| Weather column | 48 | 257 | 580 | 1032 | top-down: now, feels, AQI, hourly, 5-day cards; comic block pinned to the bottom |
| "now" row | 48 | 257 | 558 | 190 | icon 140 px + temperature 190 px (unit superscript 76) |
| Feels / AQI lines | 48 | ~460 | 558 | 2 × 38 | 25 px, grey |
| Hourly strip | 48 | ~540 | 558 | ~125 | 10 cells (label 19, icon 32, temp 23) |
| 5-day cards | 48 | ~680 | 558 | ~115 | 5 cards, 1.5 px border, radius 10: weekday 19 caps, icon 30, "23° / 17°" |
| Comic block | 48 | bottom | 558 | ~390 | kicker "DAILY LAUGH · CHANGES 08:30" (20 px), image box 557 × 300 (1.5 px border, radius 10), caption 20 px grey |
| Calendar column | 650 | 257 | 560 | 1032 | month grid, then "Today" events, "Tomorrow" line pinned to the bottom |
| Month head | 650 | 257 | 560 | 48 | "December 2026" Fraunces 700 40 px left; ISO week "WEEK 50" 24 px grey right |
| Weekday row | 650 | ~313 | 560 | 30 | SUN…SAT 18 px caps, 1.5 px rule below |
| Month grid | 650 | ~343 | 560 | rows × 90 | 7 columns × 80 px, 5 or 6 rows; cells: day number 22 px top-right, event dots (● per event, max 4) bottom-left; today = black cell, white text; days outside the month grey `#b0b0b0`; public holidays italic |
| "Today" head + events | 650 | after grid | 516 | 36 + 4 × 48 | h2 22 px caps; event rows: time 21 px grey (88 px) + title 26 px, one line, ellipsis; max 4 events |
| "Tomorrow" line | 650 | bottom | 516 | 36 | 22 px grey: "Tomorrow: 10:00 Dentist · 15:00 Budget call…" |
| News column | 1232 | 257 | 592 | 1032 | three feed sections in `headlines.feeds` order |
| Footer | 48 | 1350 | 1776 | 56 | "Updated HH:MM · power · clock" left; tablet battery + model right; 5 px rule above |

Rotation mapping for the daemon (PIL `rotate(90, expand=True)`, counter-clockwise):
page rect `(x, y, w, h)` → panel rect `(y, 1872 − x − w, h, w)`. For `#clock`:
`(1224, 87, 600, 150)` → `(87, 48, 150, 600)` in the 1404 × 1872 framebuffer. `rotate = 270`:
`(1404 − y − h, x, h, w)`. The plan contains a test that puts a black box in the slot and
checks the rotated PNG. The rect the daemon receives is not the whole box but the box of the
five glyph cells, trimmed to the digits' ink band plus 3 px, so a minute tick never
repaints the header rule that crosses the lower part of the clock box:
`(103, 85, 119, 525)` on the panel for the default font (`test_page_clock_equals_daemon_blit`
proves the page clock and the blit coincide pixel for pixel).

## 4. Typography (px; fonts bundled in `unremarkable/fonts/`)

| Element | Font | Size | Other |
|---|---|---|---|
| Title | Fraunces italic 420 | 84 | letter-spacing −1 |
| Clock | Fraunces 700 | 150 | line-height 150, letter-spacing 0, default figures, one 1ch cell per character (no tabular-nums: the atlas and the tick must match) |
| Temperature | Fraunces 640 | 190 | line-height .82; unit superscript 76 |
| Month name | Fraunces 700 | 40 | |
| Section heads (`h2`, kickers) | Inter 700 | 22 / 20 | uppercase, letter-spacing 3, 1.5 px rule below |
| Body (feels, AQI, events) | Inter | 25–26 | line-height 1.2–1.25 |
| Event time, "Tomorrow" line, footer | Inter 500–600 | 21–22 | grey `#3a3a3a` |
| Hourly labels, comic caption, week label | Inter 600 | 19–24 | grey `#6e6e6e`; hourly labels are 24-hour two-digit strings ("06", "22") so no cell wraps |
| Day numbers (month grid) | Inter 600 | 22 | today bold white |
| Headlines | Inter (+ Noto Sans CJK HK) | 23 | line-height 27, one line, ellipsis |

## 5. Content rules per region

- **Clock**: host renders `HH:MM` of the render time (24 h, HKT). On USB power the daemon
  overwrites it every minute with the same glyphs (atlas from the same font), so both modes
  look identical. The date line above it is host-rendered only (refreshed every 30 min).
- **Weather**: now (icon + temperature), feels-like + today's text + rain %, AQI, next 10 hours
  (label, icon, temp), 5 day cards (weekday, icon, "high° / low°"). Today's card first.
- **Daily laugh** (bottom of the weather column): one comic image fitted inside 557 × 300
  preserving aspect ratio (contain, white background, 16 greys), caption "Source · "title"".
  Changes once a day at the 08:30 push; the same image stays for every later push that day.
  Sources in order — War and Peas, Poorly Drawn Lines, They Can Talk, XKCD — first one with a
  fresh item wins, else deterministic cycling (design §5.3). If every source fails the box
  shows a smiley and "No comic today".
- **Month view**: the month containing "now"; weeks start Sunday (`calendar.week_start`).
  Each cell: day number, one dot per event (max 4), today inverted, public holidays in italic,
  days of adjacent months in grey without dots. Below the grid "Today · <weekday n>" with up to
  4 events (time + title, one line, ellipsis). On the night screen the list is "Tomorrow · …"
  with tomorrow's events. The line at the bottom shows the other day's first two events. With
  no calendar configured the grid still renders and the list reads "No calendar configured".
- **News**: one section per feed in `headlines.feeds` order (CNN, RTHK 即時新聞, Now 新聞);
  kicker "<feed> · past 3 h"; up to `per_feed` (10) items, newest first, each one line with
  ellipsis. A feed with no items inside the window shows "Nothing in the past 3 h".
- **Screens** (timed greetings, same three-column layout everywhere — user's choice):
  `[screens] morning = "08:30-12:00"` → "Good morning"; `night = "22:30-08:30"` → "Good night"
  with Tomorrow's events; one refresh of "Good afternoon" / "Good evening" at 12:00 / 18:00;
  otherwise the masthead title.
- **Footer**: "Updated HH:MM · USB power, clock ticking | battery, deep sleep" left; "Tablet
  NN % · reMarkable 1" right.

## 6. Overflow and trim priority

The page never scrolls (`overflow: hidden`), so when content exceeds a region it is trimmed in
this order, never shrunk below the sizes in §4:

1. Weather column: comic caption first, then the AQI line, then the comic image — the box then
   shows the smiley, not an empty box.
2. Calendar column: "Today" list from 4 to 2 events, then the "Tomorrow" line.
3. News column: drop items from the bottom of the **last** feed first, then the previous feed
   (reverse `feeds` order) — CNN keeps its ten longest.
4. Headlines never wrap to two lines in this layout (variant B).

Fit check (worst case: 30 headlines, 6-row month, 4 events, comic present) is measured by the
mock's title line: `chromium --headless=new --dump-dom docs/layout-mock.html | grep -o
'<title>[^<]*'` must show `cols(scroll/client)=1032/1032 1032/1032 1032/1032` — equal pairs mean no
overflow. v2 passes (measured 8 Dec 2026; column height corrected from the stale 945 in the
Task 7 fix pass).

## 7. Variants considered for later

- **B — CNN two-line clamp, 6 items**: English headlines read whole; costs four CNN items and
  ~100 px, so RTHK/Now drop to 9 each.
- **C — Event text inside month cells**: needs cells ≥ 150 px wide, i.e. a month band across the
  full page width; news and comic would have to move. Not chosen for v2.
- **D — Comic across the bottom, full width**: news would be cut to ~6 per feed.
- **E — Portrait (1404 × 1872 page, `orientation = portrait`, `rotate = 0`)**: not designed.

## 8. How to change the layout

1. Edit this file (§3–§6) and `docs/layout-mock.html`; re-render the mock (command in the mock's
   header comment) and check the title line for overflow.
2. Mirror the change in `unremarkable/templates/dashboard.html` (same CSS values, Jinja markup).
3. `uv run tabloid preview --demo` → `out/preview.png` must match the mock; the clock-rect test
   must still pass (the rect is measured, so moving `#clock` is safe).
4. Commit mock, PNG, this file and the template together.

## 9. v1 reference (superseded 8 Dec 2026)

Three columns weather | list calendar (Today / Tomorrow / following days) | news; the weather
column ended with a "Today at a glance" block; the 5-day forecast was rows with high/low range
bars. See `git show 786b6e1:docs/layout.md`.
