# rM1 dashboard — weather, calendar, per-minute clock, news

Status: draft for approval · 2026-12-08
Repo: `~/Projects/an-unremarkable-tabloid` (clone of R-C101/an-unremarkable-tabloid), branch `rm1-dashboard`
Device: reMarkable Paper Tablet 1 ("rM1"), stock firmware 3.30.0.117, kernel 5.4.70-v1.6.4-rm10x

## 1. Intent and why

The rM1 sits unused. Turn it into an at-a-glance e-ink display for the desk: weather, calendar,
a clock that actually ticks every minute, and the last three hours of headlines from CNN, RTHK
and Now News. The tablet must stay a stock tablet: a reboot brings the normal UI back, nothing
lives outside `/home/root/tabloid`, and the notebooks are untouched.

## 2. Goals, non-goals, anti-goals

Goals

- G1 Weather for Hong Kong, °C, Open-Meteo (no key): now, feels-like, hourly, 5-day.
- G2 Calendar: a **month view** — the current month as a grid (today inverted, one dot per
  event, holidays italic) with today's events listed below; any iCal link.
- G3 Clock: on USB power a resident daemon redraws HH:MM every minute with A2 partial updates
  (no full-page flash). On battery the page carries a snapshot time and the tablet deep-sleeps
  between 30-minute refreshes. The switch is automatic, from the battery gauge.
- G4 News: up to 10 headlines per feed published within the past 3 hours, from CNN, RTHK and
  Now News. A feed with nothing in the window is simply not shown that refresh.
- G5 The host (omarchyl) renders and pushes the page every 30 minutes at :00 and :30.
- G6 Reversible: reboot → stock UI; `tabloid tablet restore` removes everything; notebooks are
  backed up before any device change.
- G7 Measured: battery drain per mode is recorded in `docs/battery.md`.
- G8 Daily laugh: one comic, changing every day at the 08:30 push, from an ordered list of
  sources (War and Peas → Poorly Drawn Lines → They Can Talk → XKCD); deterministic per day
  and never the same image two days running; shown at the bottom of the weather column.

Non-goals: touch interaction, seconds on the clock, colour, TRMNL, Toltec, replacing the OS,
pulling pages when the host is off (the last page stays; the clock keeps ticking on-device).

Anti-goals: never `disable`/`mask` xochitl; never write outside `/home/root/tabloid` (apart
from the kernel runtime switches tabloid's sleep loop already uses); no secrets in git; never
run the prebuilt armv7 binary unreviewed — build `tabloid-show` from source.

## 3. Constraints (verified 2026-12-08)

Tablet

- rM1, i.MX6SLL, `/dev/fb0` 1404×1872 RGB565, EPDC through `MXCFB_SEND_UPDATE` — the path
  tabloid-show uses, tested by its author on 3.29.1.0 with the same kernel.
- BusyBox 1.37 (`head -n 1`, no `ps -o`, use `pidof`), Dropbear 2025.89, `/home` 6.5 GB with
  5.3 GB free. Battery gauge: 3438 mAh; power state at
  `/sys/class/power_supply/bq27441-0/status` ∈ {Charging, Full, Discharging}.
- Awake idle draw measured by the tabloid author on an rM1 (Nov 2026): 100 % → 55 % in 3.5 h
  ≈ 13 %/h. That is why the ticking clock is a USB-power feature.
- Deep sleep: `echo mem > /sys/power/state` with an RTC alarm, Wi-Fi back within seconds.

Host (omarchyl)

- Arch + Omarchy, HKT. On the tablet's LAN (192.168.50.153 ↔ 192.168.50.177) and on USB
  (10.11.99.2 ↔ 10.11.99.1). No cron → systemd user timers. `uv` via mise; Playwright's
  Chromium will be installed by `uv`; no Go → `mise install go` (no sudo). Noto Sans CJK HK is
  installed, so Chinese headlines render through font fallback.

Sources (probed today)

- CNN: `rss.cnn.com` is dead (items dated April 2023; https unreachable). Use Google News
  `https://news.google.com/rss/search?q=site:cnn.com&hl=en-US&gl=US&ceid=US:en` — 100 items,
  fresh; tabloid already strips the " - CNN" suffix Google News appends.
- RTHK: `https://rthk9.rthk.hk/rthk/news/rss/c_expressnews_greaterchina.xml` — 20 items,
  zh-HK, fresh. Other RTHK category URLs are unverified (the news site links no RSS); they
  go in config and must pass the feed gate (A3).
- Now News: `https://newsapi1.now.com/pccw-news-api/api/getNewsList?category=119&pageNo=1&pageSize=20`
  — JSON array with `title` (zh), `publishDate` (epoch ms), `newsId`; 119 = 港聞, 120 = 兩岸國際.
- Comics (probed today; RSS with images and dates): War and Peas `https://warandpeas.com/feed/`
  (20 items, fresh), Poorly Drawn Lines `https://poorlydrawnlines.com/feed/` (10 items,
  enclosure images), They Can Talk `https://theycantalk.com/rss` (20 items, images inside the
  content), XKCD `https://xkcd.com/info.0.json` (latest only, 3×/week — the fallback). Dead or
  unusable: The Far Side and GoComics (403), Cyanide & Happiness and Dilbert (no RSS), Reddit
  RSS (403). `meme-api.com/gimme` works but is uncurated — opt-in only, not a default.

Tabloid internals this design touches

- `render.py`: screenshot 1872×1404 landscape → `rotate(90)` → snapped to 16 greys → 1404×1872.
- `sources/extras.py::headlines(feeds, per_feed)`: RSS/Atom via `xml.etree`, dedupes similar
  titles, no pubDate handling. Template shows headlines only on the `morning` screen.
- `bin/sleep-loop.sh`: transient unit; honours `hold` (stay awake) and `busy` (push in
  progress, ignored once 5 min old) in `/home/root/tabloid`; reads `offset` for local time.
- `device.py`: pushes over paramiko, writes `offset` on every push, starts the sleep loop with
  `systemd-run`, `tablet setup` backs up notebooks and refuses unknown models.

## 4. Approaches considered

- A. Host-rendered snapshots only (clock = time of last refresh). Simplest; rejected by the user.
- B. Always awake, host pushes every minute. A full GC16 flash every minute, ~13 %/h, host must
  be on. Rejected.
- C. **On-device clock daemon, A2 partial updates.** Tablet stays awake on USB power (the
  battery is the UPS), the clock ticks even when the host is asleep, page pushes stay at 30 min.
  On battery it hands over to the sleep loop. **Picked.**
- D. RTC wake every minute, suspend between. The fixed resume cost dominates (the
  wall-dashboard project measured 0.6 %/h at 5-minute wakes on an rM2; per-minute would be
  several times that) and it cycles Wi-Fi suspend every minute. Rejected.
- E. LCARS suspend screen, remarkable-wall-dashboard, TRMNL, Toltec: rejected earlier —
  wrong model, paid, unsupported on 3.30, or erase `/home`.

## 5. Architecture

Host — tabloid plus our changes, one repo, one branch

1. `config.toml` (git-ignored where secret): location Hong Kong, °C, masthead title, calendar
   iCal URLs (the user pastes them; never echoed), `[headlines] enabled = true, per_feed = 10,
   `max_age_hours = 3, feeds = [CNN, RTHK, Now News]`, `[comic] enabled = true, change_at =
   "08:30", sources = [warandpeas, pdl, theycantalk, xkcd]`, `[screens] morning = "08:30-12:00",
   night = "22:30-08:30"` (greetings only — every screen is the same page), `[tablet] host =
   192.168.50.177` (Wi-Fi only, user reserves the address), `sleep = true`, schedule 30 min.
2. Template `templates/dashboard.html` — geometry, typography and trim rules are specified in
   `docs/layout.md` (mock: `docs/layout-mock.html` / `docs/layout-mock.png`):
   - Header: title left; weekday + date and a fixed `#clock` box (600 × 150 px at x 1224, y 87)
     right. The host renders the snapshot HH:MM into it ("as of" time, used on battery and as
     the fallback); the daemon blits into the same box.
   - Body: three columns — weather + daily comic (580) | month view + today's events (560) |
     news (592), 945 px tall, footer below. Every screen (morning / day / night) uses this
     layout; only the masthead greeting and the Today ↔ Tomorrow list change.
   - News on the `day` screen: one section per feed, kicker "<feed> · past 3 h", up to 10
     single-line headlines each (ellipsis); 30 headlines fit the column (measured in the mock).
   - CSS font stack gains `"Noto Sans CJK HK"` so Chinese headlines are deterministic.
3. Headlines code
   - `headlines()` takes `max_age_hours`; items are dated from `pubDate` (RSS),
     `published`/`updated` (Atom) or `publishDate` (Now News, epoch ms); older items are dropped.
   - New feed kind `{"kind": "nownews", "category": 119}` mapped to `{title, source, published}`.
   - A feed that fails to load is dropped. A feed that loads but has nothing inside the window
     keeps its section with one line, "Nothing in the past 3 h", so the column geometry never
     changes (ruling 7 below).
3b. Daily comic (`sources/comic.py`, new). Sources in configured order; per source parse RSS
   (title, pubDate, first image URL from `enclosure` / `media:content` / `<img>` in the
   content) or XKCD's JSON. Selection, deterministic for the day: `day = local date`; the first
   source with an item published within the last 24 h wins; otherwise cycle that source's items
   by `day.toordinal() % len(items)`, skipping the URL recorded in `out/comic-last.json`
   (written after every render). Download the image (follow redirects, ≤ 10 MB, GIF → first
   frame), convert to 16 greys, fit inside 557 × 300 (contain) → `out/comic.png`, and expose
   `comic = {source, title, image, url, published}` to the template. All sources failing →
   `comic = None`, the box shows a smiley and "No comic today". Tabloid's existing `xkcd`
   module is replaced by this one (the template's `xkcdbox` goes away).
4. Clock geometry
   - `render.py` records the `#clock` bounding box with Playwright, maps it through the 90°
     rotation to panel coordinates and writes `out/clock.json` `{x, y, w, h, size}`; `device.py`
     pushes it on every push, exactly like `offset`.
   - The host also renders `clock-glyphs.png` (0-9 and `:` in Fraunces at the slot size) and
     pushes it when its hash changes. The daemon blits glyphs from it — no font code on-device.
   - Test: a page with a solid black box in the clock slot at known coordinates; the rotated PNG
     must have black pixels exactly at the mapped rect.
5. Scheduling: `~/.config/systemd/user/tabloid-refresh.service` + `.timer`
   (`OnCalendar=*-*-* *:00/30:00`, no delay, not persistent); the 08:30 tick is the daily comic
   change. The service runs
   `uv run tabloid push`, which already waits for the tablet's awake window. Install/uninstall
   with `systemctl --user enable --now` / `disable --now`.
6. Battery log: `docs/battery.md` — %/h for "USB, daemon ticking" and "battery, deep sleep".

Tablet — only `/home/root/tabloid`

7. `tabloid-show-armv7` rebuilt from `device/main.go` (212 lines, reviewed):
   `GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 go build`; sha256 recorded in the doc.
8. `tabloid-clock` — new, Go, static, `device/clock/main.go`, started by our push wrapper as a
   transient unit next to the sleep loop (so a reboot always returns to stock). Loop:
   - Power `Charging`/`Full`: keep `hold` present (touch every 30 s — the sleep loop then never
     suspends). At each minute boundary blit `HH:MM` from the atlas into the rect on `/dev/fb0`
     and send `MXCFB_SEND_UPDATE` {waveform A2, update mode PARTIAL, region = rect}. Every
     15 minutes the same region gets a GC16 update to clear ghosting.
   - After a push (`clock.json` mtime changed, or `busy` just cleared): redraw immediately.
   - While `busy` is fresh (< 5 min, the sleep loop's rule) do not touch the framebuffer.
   - Power `Discharging`: remove `hold`, stop ticking, poll every 60 s; the sleep loop takes
     over and the e-ink keeps the snapshot time. Power back → resume ticking.
   - Exits on SIGTERM; never touches xochitl; writes only `/dev/fb0` and `/home/root/tabloid/*`.
9. Local time on the tablet: the daemon uses the host's `offset` file (HKT, no DST) the same
   way the sleep loop does.

## 6. Decided here vs left to the builder

Decided: everything above — fonts (Fraunces digits), 30-min page refresh, 15-min GC16, A2
waveform, 3-hour window, 10 per feed, landscape, HKT, systemd user timer, Go for the daemon,
and the layout (`docs/layout.md`: regions, sizes, trim order).

Builder's call: glyph atlas layout; whether `hold` is touched every 10 s or 30 s; internal
code structure of the daemon; test names.

## 7. Acceptance (each backed by a command in the plan)

- A1 `tabloid preview --demo` renders the three-column page with the month grid, the comic box
   and the clock slot; output PNG is 1404×1872 with 16 grey levels.
- A2 Unit tests: 3-hour window filter; Google News suffix strip; Now News mapping; dead feed
  skipped; clock rect mapping after rotation.
- A3 Feed gate (live): every configured feed returns ≥ 1 item dated within 24 h, else non-zero.
- A4 Tablet after `tablet setup` + push: page visible; `pidof tabloid-clock` > 0; the time on
  screen advances every minute (fb0 crop hash changes over 3 minutes); no full-page flash on a
  tick (observed).
- A5 Unplug USB: `hold` is gone within one daemon poll (≤ 60 s) and the tablet suspends by the
  end of the current wake window (≤ 3 min, `awake_seconds` 180) — it then stops answering ping
  until the next :00/:30 window; plug back in → ticking resumes.
- A6 Reboot → `pidof xochitl` > 0; notebook file count equals the backup's.
- A7 Battery %/h for both modes recorded in `docs/battery.md`.
- A8 `systemctl --user list-timers` shows the next :00/:30; a manual `systemctl --user start
  tabloid-refresh.service` pushes successfully.
- A9 Comic: with fixture feeds, renders for two consecutive dates pick different images and the
   08:30 render matches the day's pick on every later render the same day; a dead source list
   yields the "No comic today" box without failing the page.
- A10 Month view: for a fixture calendar, today's cell is inverted, dots equal the event count
   (max 4), a month needing 6 rows still fits 945 px, the night screen lists tomorrow.
- A11 Screens: `tabloid preview --demo --at 09:00`, `--at 13:00`, `--at 23:00` all render the
   same three-column layout; only the masthead and the Today/Tomorrow list differ.

## 8. Risks

- Firmware 3.30 vs the author's 3.29.1.0: same kernel and ioctl path; `tablet setup` refuses
  unknown models; worst case a reboot.
- A2 ghosting on the digits: 15-min regional GC16, tunable.
- **A2 partial updates are not yet verified on this unit.** Update modes are confirmed from the
  rM1 kernel header (`UPDATE_MODE_PARTIAL = 0`, `FULL = 1`; tabloid-show's GC16 = 2 and
  `MXCFB_SEND_UPDATE = 0x4048462E` match). The first tablet task in the plan is a spike: blit
  a small rect with A2, GL16 and DU/PARTIAL over a blank screen and observe. Fallback order:
  GL16 (glare-less 16-grey), then DU, then regional GC16 (a flash in the clock box only), then
  snapshot clock. The chosen waveform is a `clock.json` field.
- Feed drift (RTHK categories, Now API, Google News): guarded by A3; a dead feed is skipped.
- Host asleep → no pushes; the clock keeps ticking, the page goes stale until the next push.
- Two writers on `/dev/fb0`: the `busy` pause rule; worst case one garbled minute until the
  next blit.

## 9. Builder-check rulings (Qwen reader, 8 Dec 2026)

Settled by me — the builder follows these without asking:

1. Morning screen keeps its headlines: `data.py` fetches headlines for both `morning` and `day`
   (the gate becomes `screen in ("morning", "day")`). Whether timed screens are used at all is
   the user's call (§10, pending).
2. `restore()` and `uninstall()` stop the `tabloid-clock` unit (`systemctl stop`, reset-failed)
   and remove the binary, next to `tabloid-sleep` — otherwise the daemon would draw over the
   stock UI after a restore.
3. Clock format: 24-hour, zero-padded `HH:MM`. The atlas is rendered by Playwright from the
   same CSS as `#clock` (Fraunces 700, 150 px), snapped to the 16 panel levels like the page;
   the daemon clears the rect to white before every blit, so a push→tick handoff is invisible.
4. `clock.json` `size` = the clock font size in px (150). `render.py` captures
   `page.locator('#clock').bounding_box()` before the browser closes. The rotation mapping
   handles `rotate` 0, 90, 180, 270 (90: `(y, W − x − w, h, w)`; 270: `(H − y − h, x, h, w)`).
5. `tabloid-clock` is uploaded by `tablet setup`/`install()` next to `tabloid-show`; the
   transient unit is started (idempotently) by `show()` after the first draw, like the sleep
   loop. Nothing starts before the first push.
6. Stale `hold` guard: `sleep-loop.sh` ignores `hold` older than 10 minutes (same `fresh()`
   logic as `busy`); the daemon re-touches it every 30 s, a human re-touches during long
   maintenance. A crashed daemon can no longer keep the tablet awake forever.
7. Empty-in-window feeds keep their section with "Nothing in the past 3 h" (see §5.3).
8. Tests: `pytest` in a `uv` dev dependency group, `tests/` package at the repo root, fixtures
   under `tests/fixtures/` (RSS, Atom, Now News JSON, iCal); `device/size_check_test.go` is the
   model for the Go side.
9. Tablet address: **Wi-Fi only** (user's call) — `tablet.host = 192.168.50.177`, reserved on
   the router by the user; the USB link is power plus SSH for maintenance (`10.11.99.1`), never
   the push target. `tablet setup` is run over USB once.

## 10. Resolved — the user's calls (8 Dec 2026)

- Timed screens: greetings kept (morning 08:30–12:00, night 22:30–08:30, afternoon/evening for
  one refresh), **every screen uses the new three-column layout**; night lists Tomorrow.
- Clock risk: **spike A2/PARTIAL first** on the real unit; fallbacks DU, then regional GC16.
- Tablet address: **Wi-Fi only** (`192.168.50.177`, router reservation by the user); USB is power
  and maintenance SSH.
- A5: **relaxed** — sleeps by the end of the current wake window (≤ 3 min).
- Calendar: **month view** (user's correction, 8 Dec 2026) with today's events below the grid.
- Daily comic: added (G8), changes at **08:30**, sources in the order above.
