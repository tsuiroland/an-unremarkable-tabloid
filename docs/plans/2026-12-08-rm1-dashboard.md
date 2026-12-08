# rM1 Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: use subagent-driven-development
> (recommended) or executing-plans to implement this task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the reMarkable 1 into a landscape e-ink dashboard — weather, month-view calendar,
per-minute clock (USB power) and last-3-hours news, plus a daily comic — rendered on the host
and pushed over SSH, reversible by a reboot.

**Architecture:** Tabloid (Python/uv, Jinja + Playwright Chromium) renders a 1872×1404 page on
the host every 30 min and pushes it with paramiko; a Go daemon (`tabloid-clock`) on the tablet
blits HH:MM into a measured clock rect with EPDC partial updates while on USB power, else the
stock sleep loop deep-sleeps between pushes. Layout, flow and fields are fixed in
`docs/layout.md`, `docs/flow.md`, `docs/data-dictionary.md`.

**Tech Stack:** Python ≥3.11 (uv), Jinja2, Pillow, Playwright Chromium, paramiko, pytest;
Go (armv7 cross-build via mise-installed Go), mxcfb EPDC ioctls; systemd user timer on the host;
BusyBox shell + transient systemd units on the tablet (stock firmware 3.30.0.117).

**Spec:** `docs/specs/2026-12-08-rm1-dashboard-design.md` (approved 8 Dec 2026) — binding.
Layout: `docs/layout.md` v2. Tablet facts and safety rules: `docs/flow.md` §1, `CLAUDE.md`.

## Global Constraints

- Work on branch `rm1-dashboard` in a git worktree (never on `main`); after every task:
  commit, then `git push origin rm1-dashboard` (user rule: everything is pushed as written).
  Commit the ledger `.superpowers/plans/2026-12-08-rm1-dashboard/progress.md` with the task.
- Test commands: Python `uv run pytest -q` (all green before each commit); Go `cd device &&
  go vet ./... && go test ./...`. Integration tests use Playwright Chromium (installed in Task 1).
- Go builds: `GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 go build -trimpath -ldflags='-s -w'`;
  record `go version` and `sha256sum` of every shipped binary in `docs/build.md`.
- EPDC constants (verified from reMarkable/linux `rm1xx_5.4.70_v1.6.x` headers and tabloid-show):
  `MXCFB_SEND_UPDATE = 0x4048462E`, `MXCFB_WAIT_FOR_UPDATE_COMPLETE = 0xC008462F`,
  `UPDATE_MODE_PARTIAL = 0`, `UPDATE_MODE_FULL = 1`, `TEMP_USE_AMBIENT = 0x1000`,
  waveform candidates `DU = 1`, `GC16 = 2`, `GL16 = 3`, `A2 = 4`, `A2IN = 9`, `A2OUT = 10`
  (the spike, Task 11, picks the one we ship; `clock.waveform` default `"A2"`).
- Tablet safety rules, no exceptions: write only under `/home/root/tabloid`; never
  `systemctl disable`/`mask` xochitl — only `stop` during a draw and `start` after the spike;
  back up the notebooks (`tabloid tablet backup`) before any device change; a reboot must
  always return to the stock UI. Every device command in a task ends with the restore command.
- Secrets never reach git: `config.toml`, `.env`, `backup/`, `out/` are git-ignored; the
  committed config template is `docs/config.example.toml` with placeholders.
- Timezone HKT (`Asia/Hong_Kong`); local time on the tablet = tablet clock + `offset` file
  (28800 s). Headlines window 3 h, `per_feed` 10; comic changes at 08:30; page every 30 min.
- No new runtime dependencies beyond `pyproject.toml`'s; `pytest` goes in a uv dev group.
- Tasks 11, 12 and 14 touch the tablet or the user's hardware: the orchestrator runs them
  itself, or reviews every command a child is about to run there.

## Review Focus

1. Feed timestamps in mixed forms (RFC 822 with `+0800` vs `GMT`, Atom ISO, epoch **ms** vs s)
   — Task 3 pins ms-vs-s detection and a malformed date.
2. Comic image that is huge, not an image, or animated — Task 4 pins size cap, garbage bytes,
   GIF first frame.
3. Month grid across a year boundary and 6-row months — Task 5 pins Dec 2026 → Jan 2027 cells
   and May 2027 (6 rows).
4. Daemon with missing or corrupt `clock.json` — Task 10 pins "log, idle, no crash".
5. Push overlapping a tick — Task 10 pins the `busy` skip rule.
6. `#clock` moved in the template — Task 8 pins the rect via measurement, not constants.
7. Low battery during a tick (gauge ≤ 10 % while discharging) — daemon still removes `hold`
   (Task 10 pins `powerState("Discharging")` → idle regardless of level).

---

### Task 1: Toolchain and test scaffolding

**Files:**
- Modify: `pyproject.toml` (add `[dependency-groups]`)
- Modify: `unremarkable/bin/tabloid-show-armv7` (rebuilt from `device/main.go`)
- Create: `docs/build.md`

- [x] **Step 1: Add the dev group** — in `pyproject.toml` after `[tool.hatch.build.targets.wheel]`:
  ```toml
  [dependency-groups]
  dev = ["pytest>=8"]
  ```
- [x] **Step 2: Install** — `uv sync` → Expected: `Resolved N packages` and `.venv/` created;
  `uv run pytest --version` → `pytest 8.`; `uv run playwright install chromium` → download
  ends without error.
- [x] **Step 3: Go** — `mise install go@latest && mise use -g go@latest`; `go version` →
  `go version go1.`; `cd device && go vet ./... && go test ./...` → `ok` (existing
  `size_check_test.go`).
- [x] **Step 4: Rebuild tabloid-show from source** — `cd device && GOOS=linux GOARCH=arm
  GOARM=7 CGO_ENABLED=0 go build -trimpath -ldflags='-s -w' -o /tmp/tabloid-show-armv7 . &&
  sha256sum /tmp/tabloid-show-armv7 ../unremarkable/bin/tabloid-show-armv7`; write both hashes
  and `go version` to `docs/build.md`; `cp /tmp/tabloid-show-armv7 ../unremarkable/bin/`.
  Expected: the new file is a 32-bit ARM ELF (`file` says `ELF 32-bit LSB executable, ARM`).
- [x] **Step 5: Commit** — `git add pyproject.toml uv.lock docs/build.md unremarkable/bin/tabloid-show-armv7
  && git commit -m "build: pytest dev group, Go toolchain notes, tabloid-show built from source"`.

### Task 2: Config defaults and the example config

**Files:**
- Modify: `unremarkable/config.py:9-31` (`DEFAULTS`)
- Create: `tests/__init__.py`, `tests/test_config.py`
- Create: `docs/config.example.toml`

**Interfaces:**
- Produces: `DEFAULTS["headlines"]["max_age_hours"] = 3`; `DEFAULTS["comic"] = {"enabled": True,
  "change_at": "08:30", "sources": ["warandpeas", "pdl", "theycantalk", "xkcd"],
  "max_age_hours": 24}`; `DEFAULTS["calendar"] += {"week_start": 6, "holidays": []}`;
  `DEFAULTS["clock"] = {"waveform": "A2", "clean_minutes": 15}`.

- [x] **Step 1: Write the failing test** — `tests/test_config.py`:
  ```python
  from unremarkable import config
  def test_defaults_have_dashboard_keys():
      assert config.DEFAULTS["headlines"]["max_age_hours"] == 3
      assert config.DEFAULTS["comic"]["sources"][:3] == ["warandpeas", "pdl", "theycantalk"]
      assert config.DEFAULTS["calendar"]["week_start"] == 6
      assert config.DEFAULTS["clock"] == {"waveform": "A2", "clean_minutes": 15}
  def test_merge_keeps_sibling_defaults():
      cfg = config.merge(config.DEFAULTS, {"calendar": {"days_ahead": 5}})
      assert cfg["calendar"]["days_ahead"] == 5 and cfg["calendar"]["week_start"] == 6
  ```
- [x] **Step 2: Run it** — `uv run pytest -q tests/test_config.py` → Expected: FAIL `KeyError`
  on `max_age_hours`.
- [x] **Step 3: Implement** the `DEFAULTS` additions exactly as in Interfaces.
- [x] **Step 4: Run** — `uv run pytest -q` → Expected: PASS (2 passed).
- [x] **Step 5: Write `docs/config.example.toml`** — this deployment's full config with
  placeholders: `title = "The Tsui Times"`, `[location] name = "Hong Kong" latitude = 22.3193
  longitude = 114.1694 timezone = "Asia/Hong_Kong"`, `[units] temperature = "celsius"`,
  `[screens] morning = "08:30-12:00" night = "22:30-08:30"`, `[headlines] per_feed = 10
  max_age_hours = 3` with feeds `{"name": "CNN", "url": "https://news.google.com/rss/search?q=site:cnn.com&hl=en-US&gl=US&ceid=US:en"}`,
  `{"name": "RTHK 即時新聞", "url": "https://rthk9.rthk.hk/rthk/news/rss/c_expressnews_greaterchina.xml"}`,
  `{"kind": "nownews", "name": "Now 新聞", "category": 119}`; `[comic]` as defaults;
  `[calendar] ics_urls = ["<paste-your-ical-secret-address>"] week_start = 6 holidays =
  ["2026-12-25", "2026-12-26", "2027-01-01"]`; `[tablet] host = "192.168.50.177"`;
  `[xkcd] enabled = false` (replaced by `[comic]`); `[glance] enabled = false`.
- [x] **Step 6: Commit** — `git add tests docs/config.example.toml unremarkable/config.py &&
  git commit -m "config: comic, clock, calendar and headline defaults; example config"`.

### Task 3: Headlines — 3-hour window, timestamps, Now News kind

**Files:**
- Modify: `unremarkable/sources/extras.py:60-90`
- Create: `tests/fixtures/google_news_cnn.xml`, `tests/fixtures/rthk.xml`,
  `tests/fixtures/nownews_119.json`, `tests/fixtures/atom.xml`, `tests/test_headlines.py`

**Interfaces:**
- Produces: `headlines(feeds, per_feed=4, max_age_hours: int | None = None,
  now: dt.datetime | None = None) -> list[dict]` where each feed is
  `{"name": str, "items": [{"title": str, "source": str, "published": dt.datetime | None}]}`;
  a feed that loads with zero in-window items is kept with `items == []`; a feed that fails to
  load is skipped; if all fail, the last error is raised.
- Produces: `_parse_date(el, atom) -> dt.datetime | None` (RSS `pubDate` via
  `email.utils.parsedate_to_datetime`, Atom `published` then `updated` via
  `dt.datetime.fromisoformat`); `_nownews(category: int, limit: int) -> list[item]`
  (`get_json("https://newsapi1.now.com/pccw-news-api/api/getNewsList",
  {"category": category, "pageNo": 1, "pageSize": limit})`; `publishDate` epoch **ms** if
  `> 1e11` else s → `datetime.fromtimestamp(..., dt.timezone.utc)`; `source` = `"Now 新聞"`).

- [x] **Step 1: Fixtures** — Google News XML with 3 items dated relative to a fixed `now`
  (write absolute dates: `Tue, 08 Dec 2026 09:40:00 GMT` = 17:40 HKT is *after* `now`, so use
  `Tue, 08 Dec 2026 08:40:00 GMT` [1 h before 17:30 HKT], `Tue, 08 Dec 2026 04:40:00 GMT`
  [5 h before], and one item with no `pubDate`); each title ends with ` - CNN` and the item has
  `<source url="https://www.cnn.com">CNN</source>`. RTHK XML: 2 items with `+0800` dates, one
  30 min old. `nownews_119.json`: 3 objects (`newsId`, `title` zh, `publishDate` ms: 2 within
  3 h, one 20 h old, newest first NOT guaranteed — make the oldest first). Atom: one entry
  with `<updated>2026-12-08T09:10:00Z</updated>`.
- [x] **Step 2: Write the failing tests** — `tests/test_headlines.py`, `NOW =
  dt.datetime(2026, 12, 8, 17, 30, tzinfo=dt.timezone(dt.timedelta(hours=8)))`, monkeypatch
  `unremarkable.sources.extras._get` to return fixture bytes by URL suffix and `get_json` for
  nownews:
  ```python
  def test_window_and_suffix_strip():      # 3h window -> 1 item, " - CNN" removed, published == 2026-12-08 16:40+08
  def test_undated_dropped_only_when_windowing():   # max_age_hours=None -> 2 dated+1 undated kept; =3 -> 1
  def test_nownews_kind():                 # -> 2 items newest first, published tz-aware, titles zh
  def test_atom_updated():                 # -> 1 item, published == 2026-12-08 17:10+08
  def test_dead_feed_skipped():            # bad URL skipped, RTHK returned
  def test_all_dead_raises():              # urllib.error.URLError
  def test_empty_feed_kept():              # RTHK with now = 23:59 -> {"name": "RTHK 即時新聞", "items": []}
  def test_per_feed_cap():                 # 12 fresh Google items -> 10
  def test_malformed_date_is_undated():    # "not a date" -> published None (dropped under window)
  ```
- [x] **Step 3: Run** — `uv run pytest -q tests/test_headlines.py` → Expected: FAIL (TypeError:
  unexpected keyword `max_age_hours`).
- [x] **Step 4: Implement** per Interfaces; keep the existing dedupe and suffix logic.
- [x] **Step 5: Run** — `uv run pytest -q` → Expected: PASS (all).
- [x] **Step 6: Commit** — `git add tests unremarkable/sources/extras.py && git commit -m
  "headlines: 3-hour window, timestamps, Now News feed kind"`.

### Task 4: Daily comic module

**Files:**
- Create: `unremarkable/sources/comic.py`, `tests/test_comic.py`, `tests/fixtures/comic_*.xml/json`

**Interfaces:**
- `SOURCES = {"warandpeas": {"url": "https://warandpeas.com/feed/", "kind": "rss"}, "pdl":
  {"url": "https://poorlydrawnlines.com/feed/", "kind": "rss"}, "theycantalk":
  {"url": "https://theycantalk.com/rss", "kind": "rss"}, "xkcd":
  {"url": "https://xkcd.com/info.0.json", "kind": "xkcd"}}`
- `items(source: str, fetch=_get) -> list[{"title": str, "url": str, "link": str,
  "published": dt.datetime | None}]` — image URL = first of `enclosure[@type~image]/@url`,
  `media:content/@url`, first `<img src>` in `content:encoded`/`description`; xkcd: one item,
  `published` from `year/month/day`.
- `pick(cfg: dict, now: dt.datetime, last_url: str | None, fetch=_get) -> dict | None` —
  for source in `cfg["comic"]["sources"]`: fresh = items with `published` within
  `max_age_hours`; first fresh wins; else if no source was fresh, first source with items:
  `cand = its[now.date().toordinal() % len(its)]`, and if `cand["url"] == last_url` take the
  next index; `None` when every source fails. Returns `{"source", "title", "url", "link",
  "published"}`.
- `prepare(data: bytes, box=(557, 300), out: Path) -> Path` — `len(data) <= 10_000_000` else
  `ValueError`; PIL open (first frame), `convert("L")`, snap `round(v/17)*17`, contain within
  `box` preserving aspect, paste centered on a white canvas of exactly `box`, save PNG.
- `for_page(cfg, now, base: Path, fetch=_get) -> dict | None` — reads `base/out/comic-last.json`
  (`{"url": ...}`), calls `pick`, downloads `url`, `prepare` → `base/out/comic.png`, writes
  `comic-last.json`, returns the pick plus `"image": (base/"out"/"comic.png").as_uri()`;
  any failure → `None`.

- [x] **Step 1: Fixtures** — `comic_warandpeas.xml` (10 items with `<enclosure url="https://example.invalid/wap/i{n}.png" type="image/png"/>`, dates spread over the last 20 days relative to a fixed `now`, none within 24 h), `comic_pdl.xml` (3 items, images as `<img src="https://example.invalid/pdl/i{n}.png">` in `content:encoded`), `comic_xkcd.json` (`{"num": 3334, "safe_title": "Metacleaner", "img": "https://example.invalid/xkcd/3334.png", "alt": "...", "year": "2026", "month": "12", "day": "7"}`); a 2-frame GIF built in the test with PIL, a 1000×100 white PNG built in the test.
- [x] **Step 2: Write the failing tests** — `tests/test_comic.py` with `NOW = 2026-12-08 17:30 +08:00`
  and a `fetch(url)` stub:
  ```python
  def test_fresh_item_wins()            # pdl fixture has a 2 h-old item -> source "pdl"
  def test_cycle_is_deterministic_and_skips_last()   # only warandpeas -> date D and D+1 give different urls; with last_url == pick(D) -> next index
  def test_xkcd_fallback_and_date()     # only xkcd reachable -> source "xkcd", published 2026-12-12? no: 2026-12-07 (from fields), title "Metacleaner"
  def test_all_fail_is_none()
  def test_prepare_gif_first_frame_and_levels(tmp_path)   # output size <= (557,300), set(px) <= {0,17,...,255}, one frame
  def test_prepare_rejects_garbage_and_oversize()   # b"nope" -> ValueError/OSError; 11 MB bytes -> ValueError
  def test_prepare_preserves_aspect(tmp_path)       # 1000x100 -> height 56 (±1), width 557
  def test_for_page_writes_last_json(tmp_path)      # comic-last.json has the url; image is a file URI that exists
  ```
- [x] **Step 3: Run** — `uv run pytest -q tests/test_comic.py` → Expected: FAIL (ModuleNotFoundError).
- [x] **Step 4: Implement** per Interfaces (reuse `extras._get`, `_parse_date`).
- [x] **Step 5: Run** — `uv run pytest -q` → Expected: PASS.
- [x] **Step 6: Commit** — `git add unremarkable/sources/comic.py tests && git commit -m "comic: ordered daily sources, deterministic pick, 16-grey fit"`.

### Task 5: Month view

**Files:**
- Modify: `unremarkable/data.py` (`calendar()` at 167-212; add `grid_range`, `month_grid`)
- Create: `tests/test_month.py`, `tests/fixtures/basic.ics`

**Interfaces:**
- `grid_range(year: int, month: int, week_start: int = 6) -> tuple[dt.date, dt.date]` — first =
  the `week_start` weekday on/before the 1st (Python weekday: Mon=0 … Sun=6); rows until the
  month ends; last = day before the next `week_start`.
- `month_grid(by_day: dict[dt.date, list], year: int, month: int, today: dt.date,
  week_start: int = 6, holidays: Iterable[dt.date] = ()) -> dict` —
  `{"name": "December", "year": 2026, "week": today.isocalendar().week, "weeks": [[cell]*7]*n}`
  with `cell = {"day": int, "date": date, "in_month": bool, "today": bool, "holiday": bool,
  "events": int}` (events = `len(by_day.get(date, []))`, uncapped).
- `calendar(cfg, tz, today, span: tuple[dt.date, dt.date] | None = None)` — events fetched
  over `span` (default: `grid_range(today)` widened to `today + days_ahead`); returns the
  existing dict plus `"by_day": by_day`.

- [x] **Step 1: Fixture** — `basic.ics`: VEVENTs `DTSTART;TZID=Asia/Hong_Kong:20261208T093000`
  "Standup", `20261208T193000` "Team sync", `20261209T100000` "Dentist", all-day
  `DTSTART;VALUE=DATE:20261225` "Christmas Day", `20270102T120000` "Lunch".
- [x] **Step 2: Write the failing tests** — `tests/test_month.py`:
  ```python
  def test_dec_2026_sunday_start()   # 5 weeks; weeks[0][0].date == 2026-11-29, in_month False (Dec 1, 2026 is a Tuesday — ruling 8 Dec 2026); today 2026-12-08 -> weeks[1][2].today; events 2 on 2026-12-08; holiday on 12-25; week == 50; name == "December"
  def test_may_2027_has_six_rows()     # len(weeks) == 6
  def test_monday_start_shifts()       # Feb 2027: sunday -> first cell 2027-01-31; monday -> 2027-02-01
  def test_year_boundary_cells()       # Dec 2026: last row has 2027-01-01..02 with in_month False
  def test_calendar_span(monkeypatch)  # urlopen -> basic.ics; span (2026-11-29, 2026-12-31): by_day[2026-12-08] has 2 events, 2027-01-02 absent; spans are inclusive on both ends: span end 2027-01-02 keeps 'Lunch' 12:00 that day (ruling 8 Dec 2026)
  ```
- [x] **Step 3: Run** — `uv run pytest -q tests/test_month.py` → Expected: FAIL (ImportError `grid_range`).
- [x] **Step 4: Implement**; in `calendar()` fetch `between(start, end)` where start = span[0]
  00:00 and end = (span[1] + 1 day) 00:00 in `tz` (span inclusive on both ends — ruling);
  keep sorting and `upcoming` as today+1…days_ahead; `by_day` indexes every in-span event
  (month dots never vanish as the day advances), `today`/`upcoming` keep the pre-existing
  "already over" filter.
- [x] **Step 5: Run** — `uv run pytest -q` → Expected: PASS.
- [x] **Step 6: Commit** — `git add unremarkable/data.py tests && git commit -m "calendar: month grid and span-based fetch"`.

### Task 6: Wire `collect()` — comic, month, headlines on every screen

**Files:**
- Modify: `unremarkable/data.py:284-366`
- Create: `tests/test_collect.py`

**Interfaces:**
- Consumes: `extras.headlines(feeds, per_feed, max_age_hours, now)`, `comic.for_page(cfg, now, base)`,
  `month_grid`, `calendar(cfg, tz, today, span)`.
- Produces: `ctx["comic"]`, `ctx["month"]`, `ctx["list_day"]` (`"today"` or `"tomorrow"` on the
  night screen), `ctx["list_events"]` (≤ 4), `ctx["other_line"]` (≤ 2 events of the other day),
  `ctx["headlines"]` for screens morning/day/night; `ctx["xkcd"]`, `ctx["onthisday"]`,
  `ctx["glance"]` are `None` and no longer fetched.

- [x] **Step 1: Write the failing tests** — `tests/test_collect.py` with monkeypatched
  `unremarkable.data.weather` (returns `{"tz": "Asia/Hong_Kong", ...}` minimal dict),
  `screens.pick` → `{"screen": "day", "masthead": "T"}`, `extras.headlines` → `[]`,
  `comic.for_page` → `None`, `calendar` → a dict with `by_day`, `today`, `upcoming`, `errors: []`:
  ```python
  def test_context_has_month_comic_headlines()   # all three keys present; xkcd is None; glance is None
  def test_night_lists_tomorrow()                # screens.pick -> night -> list_day == "tomorrow"
  def test_month_survives_calendar_failure()     # calendar raises -> ctx["month"]["weeks"] still a list; problems mentions Calendar
  def test_headlines_not_fetched_on_lowbattery() # extras.headlines not called
  ```
- [x] **Step 2: Run** — `uv run pytest -q tests/test_collect.py` → Expected: FAIL (`KeyError: 'month'`).
- [x] **Step 3: Implement** in `collect()`; `now` already respects `at`.
- [x] **Step 4: Run** — `uv run pytest -q` → Expected: PASS.
- [x] **Step 5: Commit** — `git add unremarkable/data.py tests && git commit -m "collect: month view, daily comic, headlines on every screen"`.

### Task 7: Template — layout v2

**Files:**
- Modify: `unremarkable/templates/dashboard.html` (CSS and body; keep `icon()`, `body[data-ready]`)
- Create: `tests/test_template_render.py`

**Interfaces:**
- Consumes: `ctx` keys from Task 6 and the data dictionary; `#clock`, `#month`, `#news`,
  `#comic` element ids (Task 8 measures `#clock`).
- Produces: the layout of `docs/layout.md` v2 — header, `main` grid `580 / 560 / 592`, footer.

- [x] **Step 1: Write the failing test** — `tests/test_template_render.py` (integration):
  run `uv run tabloid preview --demo --at 17:30` in a tmp dir via `subprocess`, then:
  ```python
  def test_preview_geometry():   # out/preview.png size == (1872, 1404); out/dashboard.png == (1404, 1872); unique values of dashboard.png <= {0,17,...,255}
  def test_no_overflow():        # uses unremarkable.render.measure(): every .col scrollHeight == clientHeight; clock bbox == (1224, 87, 600, 150) ± 1
  def test_sections_present():   # html text contains id="month", id="comic", id="news", id="clock", now's "%B %Y"
  def test_every_screen_same_layout():   # A11: --at 09:00, 13:00, 23:00 -> each html has #month, #news, #comic; only the masthead and the list head differ
  ```
  (`measure` is added in Task 8; for this task implement a minimal `measure(page_html, w, h)`
  in `render.py` returning `{"clock": bbox, "cols": [(scroll, client)], "html": page_html}` and
  extend it in Task 8 — otherwise the test cannot run.)
- [x] **Step 2: Run** — `uv run pytest -q tests/test_template_render.py` → Expected: FAIL (no
  `#month`).
- [x] **Step 3: Implement the template** per `docs/layout.md` §2–§5: CSS values from §3–§4; body:
  header → `main` (three `.col`) → footer; month grid loop `for week in month.weeks` / `for c in
  week`; event dots `"●" * min(c.events, 4)`; `#clock` text `{{ now.strftime('%H:%M') }}`;
  comic box `{{ comic.image }}` or smiley + "No comic today"; headlines sections with
  `{% if f["items"] %}…{% else %}Nothing in the past 3 h{% endif %}`; keep the `lowbattery`
  branch as the only other page. Font stack `"Inter", "Noto Sans CJK HK", sans-serif`.
- [x] **Step 4: Run** — `uv run pytest -q` → Expected: PASS; `uv run tabloid preview --demo --at 17:30`
  writes `out/preview.png` — view it yourself against `docs/layout-mock.png`.
- [x] **Step 5: Commit** — `git add unremarkable/templates/dashboard.html unremarkable/render.py tests &&
  git commit -m "template: layout v2 — month view, daily comic, three columns on every screen"`.

### Task 8: Clock geometry and glyph atlas

**Files:**
- Modify: `unremarkable/render.py`
- Create: `tests/test_clock_geometry.py`, `unremarkable/templates/glyphs.html`

**Interfaces:**
- `to_panel_rect(rect, rotate, page_w, page_h) -> tuple[int, int, int, int]` — 90:
  `(y, page_w − x − w, h, w)`; 270: `(page_h − y − h, x, h, w)`; 180: `(page_w − x − w,
  page_h − y − h, w, h)`; 0: identity.
- `measure(page_html, w, h) -> dict` — `{"clock": [x, y, w, h], "font_size": int, "cols":
  [[scroll, client], …]}` via Playwright (`locator('#clock').bounding_box()`,
  `getComputedStyle(el).fontSize`, each `.col`).
- `make_glyphs(size: int, out: Path) -> tuple[Path, int, int]` — renders `templates/glyphs.html`
  (same `@font-face`, `font-size: {{ size }}px`, 11 `<span>` in `#glyphs`, each
  `display:inline-block; width:1ch; text-align:center`, `line-height: {{ size }}px`), element
  screenshot → PNG; returns `(path, cw = width // 11, ch = height)`.
- `render()` writes `out/clock.json` = `{"x","y","w","h","size","cw","ch","waveform"}`.

- [x] **Step 1: Write the failing tests** — `tests/test_clock_geometry.py`:
  ```python
  def test_to_panel_rect_rotations():   # (100,200,50,40) on 1872x1404: 90 -> (200,1622,40,50); 270 -> (1164,100,40,50); 180 -> (1722,1164,50,40); 0 -> identity
  def test_black_box_lands_in_rect():   # synthetic page 1872x1404 with a black #clock at (100,200,50,40): screenshot -> rotate(90) -> black pixels count == 2000 and all inside to_panel_rect
  def test_make_glyphs_grid(tmp_path):  # width % 11 == 0, height == size, every cell has a dark pixel
  def test_render_writes_clock_json():  # demo ctx, rotate 90 -> x == 87, y == 48, w == 150, h == 600, size == 150, cw/ch ints > 0
  ```
- [x] **Step 2: Run** — `uv run pytest -q tests/test_clock_geometry.py` → Expected: FAIL
  (ImportError).
- [x] **Step 3: Implement**; `screenshot()` gains `on_page=None` callback so `measure` and the
  screenshot share one browser session.
- [x] **Step 4: Run** — `uv run pytest -q` → Expected: PASS.
- [x] **Step 5: Commit** — `git add unremarkable tests && git commit -m "render: clock rect to panel coordinates, glyph atlas, clock.json"`.

### Task 9: Device integration — push extra files, clock unit, hold guard

**Files:**
- Modify: `unremarkable/device.py` (`show`, `install`, `restore`, `uninstall`, `info`, new
  `start_clock`, `stop_clock`, `CLOCK_UNIT`), `unremarkable/bin/sleep-loop.sh:30,46`,
  `unremarkable/cli.py` (`cmd_push`)
- Create: `tests/test_device_clock.py`

**Interfaces:**
- `CLOCK_UNIT = "tabloid-clock"`; `show(self, png: bytes, extra: dict[str, bytes] | None = None)
  -> str` — uploads each `extra[remote_name]` after `dashboard.png`, draws, then
  `start_clock()` when `self.sleep` or always (the daemon decides by power state), then the
  sleep loop as today.
- `start_clock(self) -> None` — if `systemctl is-active tabloid-clock` == `active` return;
  else `stop_clock()`; `systemd-run --unit=tabloid-clock --collect {dir}/tabloid-clock -dir {dir}`.
- `stop_clock(self) -> None` — like `stop_sleeping()`. `install()` also uploads
  `bin/tabloid-clock-armv7` → `{dir}/tabloid-clock` (755). `restore()` = `stop_clock()`,
  `stop_sleeping()`, `systemctl start xochitl`. `info()` adds `clock=`.
- `sleep-loop.sh`: `held() { [ -e "$DIR/hold" ] && [ $(( $(date +%s) - $(stat -c %Y "$DIR/hold") )) -lt 600 ]; }`
  replaces the `[ -e "$DIR/hold" ]` test (ruling 6).
- `cmd_push`: `extra = {"clock.json": (out/"clock.json").read_bytes(), "clock-glyphs.png":
  (out/"clock-glyphs.png").read_bytes()}` → `tablet.show(png, extra)`.

- [x] **Step 1: Write the failing tests** — `tests/test_device_clock.py` with a `FakeTablet`
  subclass overriding `run()` to record commands and answer `is-active` from a dict:
  ```python
  def test_start_clock_is_idempotent()   # inactive -> systemd-run issued once; active -> not issued
  def test_restore_stops_clock_and_starts_xochitl()   # command order: stop tabloid-clock, stop tabloid-sleep, start xochitl
  def test_show_uploads_extra_then_draws()   # order: put dashboard.png, put clock.json, put clock-glyphs.png, draw, start_clock
  def test_hold_guard_in_sleep_loop()   # the shipped script contains held() with -lt 600 and no bare [ -e "$DIR/hold" ]
  ```
- [x] **Step 2: Run** — `uv run pytest -q tests/test_device_clock.py` → Expected: FAIL.
- [x] **Step 3: Implement** per Interfaces.
- [x] **Step 4: Run** — `uv run pytest -q` → Expected: PASS.
- [x] **Step 5: Commit** — `git add unremarkable tests && git commit -m "device: clock unit lifecycle, clock.json/glyph push, stale-hold guard"`.

### Task 10: Clock daemon in Go (`device/clock`) and shared `epdc` package

**Files:**
- Create: `device/epdc/epdc.go`, move `device/size_check_test.go` → `device/epdc/`
- Modify: `device/main.go` (use `epdc`; CLI and behaviour unchanged)
- Create: `device/clock/main.go`, `device/clock/clock_test.go`, `device/clock/spike.go`
- Modify: `unremarkable/bin/tabloid-show-armv7`, create `unremarkable/bin/tabloid-clock-armv7`, `docs/build.md`

**Interfaces (Go, module path per `device/go.mod`):**
- `package epdc`: `type Rect struct{ Top, Left, Width, Height uint32 }`;
  `type Screen struct{ Xres, Yres, XresVirtual, Yoffset, Bpp, LineLength uint32 }`;
  `func Open(path string) (*FB, error)`; `func (fb *FB) Info() Screen`;
  `func (fb *FB) WriteRect(g *image.Gray, top, left int) error` (writes only those rows);
  `func (fb *FB) Update(r Rect, waveform, mode uint32) error` (SEND_UPDATE with
  `Temp: 0x1000`, then WAIT); `func Gray565(v uint8) uint16`;
  consts `WaveDU=1, WaveGC16=2, WaveGL16=3, WaveA2=4, WaveA2In=9, WaveA2Out=10, ModePartial=0, ModeFull=1`.
- `package main` (clock): flags `-dir` (default `/home/root/tabloid`), `-fb`, `-poll` (1s),
  `-once`, `-spike`. Pure functions: `parseClockJSON([]byte) (clockCfg, error)`,
  `waveformByName(string) (uint32, error)`, `localNow(offsetSec int, t time.Time) time.Time`,
  `nextMinute(time.Time) time.Time`, `needsClean(last time.Time, now time.Time, every time.Duration) bool`,
  `digitsLayout(s string) []int` (`"17:30"` → `[1,7,10,3,0]`), `powerState(string) string`,
  `touchDue(last time.Time, now time.Time) bool` (30 s), `shouldSkip(busyAge time.Duration) bool`
  (skip when `busy` younger than 5 min).
- Loop per `docs/flow.md` §3; blit = clear rect to `0xFFFF`, then copy atlas cells (binary
  waveforms threshold `< 128`; grey waveforms map the 16 levels to RGB565); `GC16` regional
  clean every `clean_minutes` (from `clock.json`? no — flag `-clean 15m`); logs each tick to
  stdout (journal). `-spike`: for `waveform` in `[4 A2, 9 A2IN, 3 GL16, 1 DU, 2 GC16]`: five
  updates of a 400×200 pattern at (100,100), printing `mode=<name> value=<n> elapsed=<ms> err=<e>`.

- [x] **Step 1: Write the failing tests** — `device/clock/clock_test.go` (table tests for
  `waveformByName` incl. case-insensitivity and unknown → error; `digitsLayout`; `localNow`
  offset 28800 → 09:30Z becomes 17:30; `nextMinute` 17:30:15 → 17:31:00; `needsClean` 14 min
  false / 15 min true; `powerState("Discharging\n") == "Discharging"`; `touchDue` 29 s false /
  30 s true; `shouldSkip` 4 min true / 6 min false; `parseClockJSON` valid round trip and
  corrupt → error) and `device/epdc/epdc_test.go` (`Gray565(0)=0x0000, Gray565(255)=0xFFFF,
  Gray565(128)=0x7BEF`; `unsafe.Sizeof(updateData{}) == 72`).
- [x] **Step 2: Run** — `cd device && go test ./...` → Expected: FAIL (undefined: `waveformByName`).
- [x] **Step 3: Implement** the package split and the daemon.
- [x] **Step 4: Run** — `cd device && go vet ./... && go test ./...` → Expected: PASS.
- [x] **Step 5: Build both binaries** with the Global Constraints flags into
  `unremarkable/bin/`; append hashes to `docs/build.md`; `file` reports 32-bit ARM ELF.
- [x] **Step 6: Commit** — `git add device unremarkable/bin docs/build.md && git commit -m
  "clock: EPDC package, minute-tick daemon with A2/GL16 spike mode"`.

### Task 11: Spike on the tablet (first device task — orchestrator-run)

**Files:** Create `docs/clock.md`

- [x] **Step 1: Backup** — `RM_HOST=10.11.99.1 uv run tabloid tablet backup` (read `cmd_tablet`
  for the exact verb) → Expected: a tar under `backup/`, size > 0.
- [x] **Step 2: Upload** — `ssh root@10.11.99.1 'mkdir -p /home/root/tabloid'` ;
  `scp unremarkable/bin/tabloid-show-armv7 unremarkable/bin/tabloid-clock-armv7 out/blank.png
  root@10.11.99.1:/home/root/tabloid/` after renaming on the host (`tabloid-show`,
  `tabloid-clock`, `blank.png` = white 1404×1872 PNG from PIL); `ssh … 'chmod 755
  /home/root/tabloid/tabloid-*'`.
- [x] **Step 3: Run the spike** — one SSH session:
  `systemctl stop xochitl; /home/root/tabloid/tabloid-show /home/root/tabloid/blank.png;
  /home/root/tabloid/tabloid-clock -spike -dir /home/root/tabloid; systemctl start xochitl`
  → Expected: five `mode=… elapsed=…` lines (A2 ≈ 120–300 ms, GL16 ≈ 400–600 ms, DU ≈ 250 ms,
  GC16 ≈ 400 ms with a visible flash), ioctl errors if any, and `systemctl is-active xochitl`
  → `active` afterwards. The user watches the panel: which modes flash, which look clean.
- [x] **Step 4: Decide and record** — `docs/clock.md`: table of modes (value, elapsed,
  flash, quality), the chosen `clock.waveform` (set in `docs/config.example.toml` and
  `DEFAULTS["clock"]["waveform"]`), ledger `Ruling:` line. If no partial mode is flash-free
  and clean, fall back to regional GC16 (flash only in the clock box) per spec §8.
- [x] **Step 5: Commit** — `git add docs unremarkable/config.py && git commit -m "clock: spike results, chosen waveform"`.

### Task 12: Install, first push, on-device checks A4–A6 (orchestrator-run)

- [x] **Step 1: Config** — `uv run tabloid init --city "Hong Kong" --celsius`, then copy the
  rest of `docs/config.example.toml` into `config.toml`; the user pastes the iCal secret
  address (never echo it). `uv run tabloid preview --at 17:30` → Expected: a full page in
  `out/preview.png` with live weather, headlines and a comic; `cat out/clock.json` shows
  `"size": 150` and a 150×600 rect.
- [x] **Step 1b: A3 feed gate (live)** — `uv run python -c "import datetime as dt,
  unremarkable.config as c, unremarkable.sources.extras as e; cfg=c.load(__import__('pathlib').Path('config.toml'));
  fs=e.headlines(cfg['headlines']['feeds'], 10, 3); [print(f['name'], len(f['items'])) for f in fs];
  import sys; sys.exit(0 if fs and all(len(f['items'])>=1 for f in fs) else 1)"` → Expected: three
  feed names with ≥ 1 item each, exit 0 (if a feed has 0 inside the window, widen the check to
  24 h with `max_age_hours=24` before judging it dead).
- [x] **Step 2: Install over USB** — `RM_HOST=10.11.99.1 uv run tabloid tablet setup` →
  Expected: model/firmware accepted, binaries installed, notebooks backed up.
- [x] **Step 3: First push over Wi-Fi** — `ping -c2 192.168.50.177`; `uv run tabloid push` →
  Expected: `ok`; on the panel the full page. `ssh root@192.168.50.177 'pidof tabloid-clock;
  systemctl is-active tabloid-clock tabloid-sleep; journalctl -u tabloid-clock -n 3'` →
  Expected: two pids / `active` ×2 / tick lines with advancing minutes (wait 3 min).
- [ ] **Step 4: A5 (user unplugs USB)** — within 60 s `ls /home/root/tabloid/hold` fails; by
  the end of the wake window pings stop; at the next :00/:30 they answer again; replug →
  `journalctl` shows ticks resumed.
- [x] **Step 5: A6** — `ssh … 'reboot'`; after ~1 min `ssh root@192.168.50.177 'pidof xochitl;
  ls /home/root/.local/share/remarkable/xochitl/documents | wc -l'` → Expected: xochitl pid
  and the same document count as before (record both). Re-push to resume.
- [x] **Step 6: Record** results in `docs/acceptance.md` (A4–A6); commit and push.

### Task 13: Host timer — systemd user units

**Files:**
- Modify: `unremarkable/schedule.py` (Linux branch), Create: `tests/test_schedule.py`

**Interfaces:**
- `unit_texts(base: Path, py: str, minutes: int) -> tuple[str, str]` — service:
  `[Unit] Description=tabloid refresh`, `[Service] WorkingDirectory={base} ExecStart={py} -m
  unremarkable --dir {base} run Environment=PATH={PATH} StandardOutput=append:{base}/logs/tabloid.log
  StandardError=inherit`; timer: `[Timer] OnCalendar=<cal> AccuracySec=10s Persistent=false`,
  `[Install] WantedBy=timers.target`, where `<cal>` = `*-*-* *:00/{minutes}:00` when
  `60 % minutes == 0`, else one `OnCalendar=` line per `*-*-* *:{mm}:00`.
- `install()` on Linux: if `systemctl --user show-environment` succeeds → write both units to
  `~/.config/systemd/user/tabloid-refresh.{service,timer}`, `daemon-reload`, `enable --now
  tabloid-refresh.timer`; else keep the cron line. `remove()` disables and deletes;
  `status()` reports `is-enabled`.

- [x] **Step 1: Write the failing tests** — `tests/test_schedule.py`: `unit_texts` content
  for 30 and 45; `install(tmp_path)` with `subprocess.run` monkeypatched → files written and
  `systemctl --user enable --now tabloid-refresh.timer` among the calls; `systemd-analyze
  --user verify` on the two files when `systemd-analyze` exists (skip otherwise).
- [x] **Step 2: Run** — `uv run pytest -q tests/test_schedule.py` → Expected: FAIL (no `unit_texts`).
- [x] **Step 3: Implement**.
- [x] **Step 4: Run** — `uv run pytest -q` → PASS; then for real: `uv run tabloid schedule install`
  → `systemctl --user list-timers | grep tabloid-refresh` shows the next :00/:30 (A8);
  `systemctl --user start tabloid-refresh.service` → a push in the journal.
- [x] **Step 5: Commit** — `git add unremarkable/schedule.py tests && git commit -m "schedule: systemd user timer on Linux"`.

### Task 14: Battery log, README and agent rules

**Files:** Create `docs/battery.md`; Modify `README.md`, `CLAUDE.md`, `docs/flow.md` (hold note)

- [ ] **Step 1: USB-awake measurement** — with the daemon ticking, `ssh root@192.168.50.177
  'cat /sys/class/power_supply/bq27441-0/capacity'` at T0 and T0+60 min while the tablet is
  unplugged from USB but kept awake by `touch /home/root/tabloid/hold` → %/h (A7a). Then remove
  `hold`.
- [ ] **Step 2: Deep-sleep measurement** — user leaves the tablet on battery overnight
  (≥ 6 h) with the sleep loop running → %/h (A7b). Write both to `docs/battery.md` with the
  method and the numbers.
- [x] **Step 3: Docs** — README: a "This fork" section (layout v2 image, clock daemon, comic,
  month view, install in 6 commands); CLAUDE.md: project rules (layout source of truth is
  `docs/layout.md`, the clock daemon's safety rules, "push after every task", the plan and
  ledger locations); `docs/flow.md`: `hold` expires after 10 min.
- [x] **Step 4: Commit** — `git add README.md CLAUDE.md docs && git commit -m "docs: battery log, fork README, agent rules"`.

### Task 15: Acceptance run and final review

- [x] **Step 1: A1–A11** — run every check in spec §7 (A4–A8 already recorded), write
  `docs/acceptance.md` with command + output per item; Expected: all pass, or a ledger
  `Ruling:` line for each that does not.
- [x] **Step 2: Commit and push** — `git add docs && git commit -m "acceptance: A1–A11 recorded"`.
- [x] **Step 3: Whole-branch review** per subagent-driven-development (`git merge-base main
  HEAD`..HEAD), findings dispositioned, then `finishing-a-development-branch`.
