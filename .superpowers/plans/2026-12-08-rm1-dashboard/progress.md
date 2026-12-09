# Plan ledger — plan: docs/plans/2026-12-08-rm1-dashboard.md

Spec: docs/specs/2026-12-08-rm1-dashboard-design.md (approved 2026-12-08)
Workspace: .worktrees/rm1-dashboard-impl, branch rm1-dashboard-impl (fast-forwarded into rm1-dashboard at finish)
Children: Qwen4-35B-A3B-oQ8e-mtp via tf-8080 (delegation.provider / delegation.model pinned)
Setup: worktree ready at ~/Projects/an-unremarkable-tabloid/.worktrees/rm1-dashboard-impl; repo clean at
d2e55b6; baseline: no Python test suite yet (Task 1 adds pytest + dev group), Go not installed yet
(Task 1 installs it) — "Tests passing (0 tests)" is therefore the honest baseline.
Ruling: this ledger is committed with each task (user rule: push everything), not git-ignored as
executing-plans defaults — cost if wrong: a few small commits in history.
Ruling: worktree branch is rm1-dashboard-impl, not rm1-dashboard — git forbids the same branch in
two worktrees — fast-forward into rm1-dashboard at finish — cost if wrong: one merge step.

## Pre-flight interface scan

| Producer | Consumer | Produces | Expects | Status |
|---|---|---|---|---|
| Task 2 DEFAULTS | Tasks 3, 4, 5, 8 | headlines.max_age_hours, comic.*, calendar.week_start/holidays, clock.waveform | same keys | ok |
| Task 3 headlines(feeds, per_feed, max_age_hours, now) → items with published | Task 6 | signature + published | same | ok |
| Task 4 comic.for_page(cfg, now, base) → pick + image file URI | Tasks 6, 7 | dict or None with image URI | `<img src>` | ok |
| Task 5 month_grid / grid_range / calendar(span) → by_day | Tasks 6, 7 | cell fields day, date, in_month, today, holiday, events | same | ok |
| Task 6 ctx keys comic, month, list_day, list_events, other_line, headlines | Task 7 | keys | template uses them | ok |
| Task 7 #clock, .col ids, minimal render.measure | Task 8 | ids + measure dict | extends measure | ok |
| Task 8 out/clock.json {x,y,w,h,size,cw,ch,waveform} | Tasks 9, 10 | file | upload / parse | ok |
| Task 9 install() uploads bin/tabloid-clock-armv7 | Task 10 builds it | runtime artifact | tests fake it; exists before any device run | note: order 9 → 10 is safe |
| Task 10 flags -spike, -dir | Task 11 | CLI | same | ok |
| Task 13 ExecStart python -m unremarkable --dir base run | cli `run` | existing command | — | ok |

## Progress

FINAL whole-branch review (Qwen4-35B-FP8, range 05747a2..30f7ef4): fix_needed → one fix pass by the orchestrator in df25e79 (Python suite 89 passed, Go vet + tests ok). Critical fixed: the rM1 draw path could leave xochitl stopped with a frozen screen if the SSH session died after `systemctl stop xochitl` — show() now arms a detached watchdog ON THE TABLET before the stop (after 180 s it starts xochitl only when neither xochitl, tabloid-sleep nor tabloid-clock is active); RED observed (no watchdog command recorded), test_frozen_screen_watchdog. Importants: (1) busy-skip before reload — Ruling: reload stays after the busy check, because the busy window is what keeps the daemon from reading a half-uploaded atlas; the real gap was a failed load never retried → now retried with backoff 10 s doubling to 10 min and the same mtime re-read (TestReloadRetriesAfterABadClockJSON; RED: undefined field). (2) A regional GC16 clean could flash a page that a push had just redrawn → the clean timer restarts with every successful reload. (3) `--at` kept the real second → data.at_time() zeroes second and microsecond (RED: no attribute). (4) Short Chinese headlines (no run of 4+ word characters) were dropped as duplicates of earlier stories — confirmed RED ('港股' missing) → such titles are never duplicates; exact repeats always are. (5) The sleep loop's hold semantics had no test → the real script now runs under stub date/sleep with the RTC and suspend targets in tmp: a fresh hold never suspends, a 700 s-old one or none writes `mem`. Minors fixed: vacuous `or True` branch in the hourly-label test; a missing offset file is logged; the crontab fallback quotes its paths. Rulings on declines: A5 and A7 stay pending hands; the waveform spike and the acceptance evidence are measurements. Deferred minors: draw() copies pixel by pixel; no recover() around the loop; make_glyphs duplicates the browser launch; no runtime guard for atlas width % 11; info() quotes remote_dir inconsistently; two vacuous first assertions in test_month.py; the calendar guard is broader than its comment.

Binaries rebuilt after the fix pass — clock 811f58b0…, show 4f9d5010… (docs/build.md) — deployed 04:35 over USB (stop unit → scp → `tabloid push` from the main checkout): sha256 on the tablet == docs; journal `loaded clock.json … tick 04:35 (A2, 226 ms)`; the watchdog shell was armed by that push and must exit by itself ~04:38 without touching xochitl (our units are active).
Task 15 Step 1: A1–A11 recorded in docs/acceptance.md — pass: A1, A2, A3, A4, A6, A8, A9, A10, A11 (A4 now with objective evidence: three framebuffer dumps 65 s apart — the clock-box hash changes each minute, the rest-of-page hash is identical). Ruling: A5 (unplug) and A7 (battery %/h) stay pending — both need hands on the tablet; the code paths are unit-tested and the exact procedure is written for the user. Cost if wrong: a sleep/wake defect would surface as a tablet that stays awake on battery (visible in the journal within a day).

Task 13: complete — review fix_needed (the verify test never ran the real binary because schedule.subprocess IS the global module; unquoted paths with spaces; no bound on a hung run) -> fixed by the orchestrator in 9ae5c34: real `systemd-analyze --user verify` plus a deliberately broken copy that must fail it, _arg() quoting for whitespace paths, RuntimeMaxSec=600 / TimeoutStopSec=20, timer restarted on re-install, status() reports 'disabled', remove() says when nothing was installed. Live on the host: first real start failed with 209/STDOUT (missing logs dir) -> f326912; manual start OK; automatic fire 04:00:07 -> push logged 04:00:17; re-installed from the main checkout (9ae5c34). Suite 85 passed.

Task 14: complete — 35ec8d3: README 'This fork' section with docs/dashboard-demo.png and the six-command install, docs/battery.md (both methods, rows 'to be measured', estimate labelled), docs/flow.md hold expires after 10 min. Ruling: CLAUDE.md is a protected agent-instruction file (the environment denied the write) -> the same rules live in docs/agent-rules.md (9ae5c34) for the user to paste if wanted. Cost if wrong: an agent working in the repo does not auto-load the rules.
Task 13: implemented in bcfd29e (RED: AttributeError no unit_texts + install/remove assertions; GREEN: `uv run pytest -q` -> 81 passed; orchestrator re-ran the schedule tests: 7 passed; unit texts inspected: WorkingDirectory/ExecStart `python -m unremarkable --dir BASE run`/PATH/log append, timer `OnCalendar=*-*-* *:00/30:00`, AccuracySec=10s, Persistent=false). Deviation accepted: the step form is used only for 0 < minutes < 60 and 60 % minutes == 0 (systemd rejects a step >= 60); 60 falls through to one explicit :00 line. Review pending; real install is the orchestrator's step (from the main checkout after the fast-forward).

Task 10: complete — review approve (ioctl struct checked against the kernel header). Hardening applied by the orchestrator in 20c8713: WriteRect rejects images whose bounds do not cover the written rect (test), rect-inside-screen check at load, a string that cannot fit is logged, tick duration in the journal, cellsLayout used by blit, duplicate struct-size test consolidated, -poll help wording, spike end message. Ruling: the WAIT_FOR_COMPLETE ioctl's own error stays ignored (as upstream tabloid-show always has) and is now documented — making it fatal was not tested on hardware and could turn benign collision reports into a retry storm; cost if wrong: a rare missed wait, overwritten by the next tick. Deferred minors: reload does not retry a transiently corrupt clock.json until its mtime changes; readOffset is silent when the offset file is missing; draw() copies pixel by pixel; no recover() around the loop; naming nits.

Task 9: complete — re-review approve (sentinel cannot mask a later command; `held || fresh busy` parses as intended). Deferred: the draw-guard test is a substring check; an async unit failure right after start is silent until the next push; info() quotes remote_dir inconsistently (pre-existing).

Task 12: complete except A5 (needs hands) — install 03:35 over USB, first push 03:38:30 over Wi-Fi, A4 pass (journal ticks + framebuffer read-back shows 03:40), A6 pass (reboot -> stock UI, 422 notebooks intact, re-push ok); record in docs/acceptance.md (81ab2f0). Hardened binaries deployed 03:45 (sha256 == docs/build.md), daemon restarted: `tick 03:46 (A2, 241 ms)`.
Task 11: complete (orchestrator-run, tablet). Backup first: /home/root/.local/share/remarkable/xochitl tarred to ~/Projects/rm1-backup/xochitl-2026-12-09.tar.gz (517 MB, 8,522 entries, 422 notebooks, gzip ok, sha256 96d1c583…). Binaries uploaded over USB (sha256 on tablet == host), `tabloid-show -info` ok (1404x1872, 16 bpp). Spike 03:08 HKT with xochitl stopped behind a 240 s watchdog, restarted -> active: per 400x200 update incl. wait: A2 median 227 ms (221-228), DU 397, GL16 824, GC16 823, A2IN erratic (80 / 5023 / 310 / 5086 / 192 ms); no ioctl errors. Ruling: clock.waveform = A2 (value 4) for ticks, regional GC16 clean every 15 min, DU first fallback; A2IN rejected — cost if wrong: one config value. Value 4 is a fast 1-bit mode on this panel, settling the header's A2/GLR16 conflict. Ghosting/flash not measurable without eyes: witness re-run documented in docs/clock.md (commit 30f7a6e).

Orchestrator fixes after looking at the first real renders (30f7a6e, 848bd34; suite 74 passed): (1) page clock vs glyph atlas mismatch — the page used tabular figures at 80 px pitch, the atlas default figures at 105 px, so every tick would have jumped ~66 px off the page clock; now #clock draws each character centred in a 1ch cell (no tabular-nums, letter-spacing 0, cells 38 px into the box) and test_page_clock_equals_daemon_blit proves page == blit (RED before: 28,212 px differed). (2) Ruling: the rect pushed in clock.json is the five glyph cells' box trimmed to the digits' ink band + 3 px (103, 85, 119 x 525), not the whole #clock box — the box contains the header rule, which a tick would have erased. (3) Hourly labels are 24-hour two-digit strings (AM/PM labels wrapped and pushed icons out of line). (4) config.toml needs tablet.key = ~/.ssh/id_ed25519 (code default is ~/.ssh/remarkable_dashboard). (5) The rM1 draw path now restarts xochitl when the draw fails (as the rM2 path already did). A3 feed gate: CNN 4, RTHK 3, Now News 0 inside 3 h at 03:10 (newest item 4 h old; 10 inside 24 h) -> alive, overnight lull; the 3 h window is the user's ruling, noted for the summary.

Task 9: fix pass landed in e36efd2 (RED observed for 5 behaviour tests; `uv run pytest -q` -> 70 passed; pushed): install gate tests both binaries, start_clock non-fatal and after the sleep loop, info() installed= needs both, `held || fresh busy` before deep sleep, 8 tests. Re-review pending.

Task 10: review in progress (diff bc63d78..51ba416).
Task 10: implemented in 51ba416 (RED observed by the child: `go test` -> undefined: waveformByName; GREEN: `gofmt -l` empty, `go vet ./...` ok, `go test ./...` -> ok tabloid-show/clock, ok tabloid-show/epdc; both binaries built as 32-bit ARM ELF, sha256s in docs/build.md: clock 5374bc9c…, show rebuilt 33c001c4…). Split of work: the child (Qwen4-35B-FP8) wrote package epdc, the tabloid-show refactor and clock_test.go; its two final replies were cut off because it pasted code into chat instead of writing files, so the orchestrator wrote device/clock/main.go and spike.go from the same contract (the child's tests, incl. the rotation-equivalence test, pass against it). Ruling: glyphPanelPos takes n (7 arguments) — the cell layout depends on the string length; cost if wrong: a signature only. Ruling: the page clock is centred with letter-spacing 0 (bc63d78) so the daemon's centred 5-cell string coincides with the page clock. Review pending.

Task 9: review fix_needed — Important (upgrade path only): show()'s install gate tests only tabloid-show, so an old install lacks tabloid-clock and a failing systemd-run (systemd 259 pre-checks the executable) would skip start_sleeping -> tablet never sleeps; fix = include the clock binary in the gate and make start_clock non-fatal/after the sleep loop. Minors: `held || fresh busy` before deep_sleep; tests for install 755, info clock=, is-active other states. Fix pass queued.
Task 9: implemented in d39c132 (RED: 5 failing — no start_clock, restore issued no stop, show() took no extra, no held(), extra None; GREEN: `uv run pytest -q` -> 62 passed; orchestrator re-ran: 62 passed, pushed, clean). No deviations (start_clock runs after every draw; uninstall already removes the whole remote dir; placeholder binary shipped for Task 10 to replace). Review pending.

Task 8: complete — review approve. Deferred minors: make_glyphs duplicates the browser-launch block; a dead `w, h = img.size`; no 'L'-mode assertion on the atlas; no runtime guard for width % 11; silent skip when #clock is missing. Docs fixed by the orchestrator now: data-dictionary clock.json lists all 8 fields, list_day/list_events/other_line documented, retired keys marked.

Task 7: complete — fix 09115a4 (cards minmax(0,1fr) 19 px, footer power label, horizontal-overflow assertion, fallback/trim/lowbattery tests, .cell overflow hidden, demo cleanup, layout.md 1032), re-review approve. Deferred minors for the final fix pass: hourly strip labels with AM/PM wrap to two lines (switch the hourly labels to 24-hour); test_no_overflow depends on the live weather fetch; the trim test does not pin that earlier feeds stay untouched; a broken comic image src would show a broken image instead of the smiley fallback.
Task 8: implemented in 599e824 (RED: AttributeError no to_panel_rect/make_glyphs; GREEN: `uv run pytest -q` -> 50 passed; orchestrator re-ran: 50 passed, pushed, clean; fresh demo render writes clock.json {x 87, y 48, w 150, h 600, size 150, cw 105, ch 150, waveform A2} and a 1155x150 glyph atlas — orchestrator viewed the atlas: 0-9 and : in equal cells, crisp, nothing clipped). Ruling: the brief's expected value 1622 for the 90° mapping of (100,200,50,40) was a typo; the formula gives 1722 and the child verified it empirically with PIL — accepted. Review pending.

Task 7: review fix_needed — Critical: 5-day cards overflow (root cause `repeat(5, 1fr)` = minmax(auto, 1fr); fix minmax(0, 1fr) + ellipsis/nowrap). Important: footer power label wrong on battery ('USB power' when not charging — should read 'battery, deep sleep'); test gaps (horizontal overflow unmeasured; trim script, comic None, 'Nothing in the past 3 h', 'No calendar configured'/'Nothing scheduled', lowbattery screen, footer, dots cap, holiday/out-of-month classes untested). Minors: .cell.today overflows 3 px; demo.py dead sample data + ticktick still enabled in DEMO_CONFIG + stale docstring; layout.md 945 -> 1032; nth-child(7n) fragility; trim 'smiley only' wording. Fix pass queued (now).

Task 7: implemented in 4b6121a (RED: no render.measure / missing #month; GREEN: `uv run pytest -q` -> 46 passed; orchestrator re-ran: 46 passed, fresh `preview --demo --at 17:30` renders 1872x1404 / 1404x1872; measured #clock box exactly (1224, 87, 600, 150); every .col scroll == client at 1032 px). The child's final structured reply was truncated (status 'failed') but all work is committed and pushed — verified by the orchestrator. Rulings/deviations: body columns are 1032 px tall (layout.md said 945 — my arithmetic; the mock measures 1032; docs to correct); month cells are repeat(7, 1fr) ≈ 73.5 px (80 px cannot fit the 560 px track with paddings); demo mode uses a data-URI smiley comic and in-memory ICS and disables live comic/headline fetches (deterministic tests; weather/AQI stay live). Orchestrator visual check of the first real page: header, clock, weather, hourly, month grid (today under TUE, dots visible), Today list, three news feeds, footer all present and legible — ONE defect: the five 5-day cards overflow the weather column horizontally, the 5th card is clipped (the test only checks vertical overflow). Fix queued with the review pass; also add a horizontal overflow assertion. Review pending.

Task 6: complete — fix 7e08538, re-review approve. Deferred minors: a comment says 'empty grid' where the fallback is a full zero-count grid; the guard's except also catches KeyError (harmless).

Model: since 00:23 HKT children run on Qwen4-35B-FP8 via http://192.168.1.111:8888/v1 (delegation.provider=custom) — the MacBook endpoint (tf-8080) was taking 10–14 min per generation after its maintenance; switch back with `hermes config set delegation.provider tf-8080` + `delegation.model Qwen4-35B-A3B-oQ8e-mtp` and clear base_url/api_key/api_mode when it is fast again.
Task 6: fix pass 7e08538 (RED per item: dropping 'morning'/'night' from the gate -> calls 0; removing [:4] -> 5 events; bad calendar config -> uncaught ValueError; now-propagation pin passed immediately — pin only); `uv run pytest -q` -> 42 passed; orchestrator re-ran: 42 passed, pushed, clean. Ruling: a malformed [calendar] config degrades (empty-grid month + 'Calendar config unreadable' problem) instead of crashing the page. Re-review pending.

Task 5: complete — fix 89f8ddb (dots-vs-list split pinned with an over-but-in-month event; holiday datetimes normalised; week_start %= 7; default-span widening pinned), re-review approve. Deferred minors: two vacuous list-side assertions in test_past_event_kept_in_dots_but_not_listed (the complementary calls carry the proof); negative week_start values normalise silently (only 13 is pinned).

Task 6: implemented in f40af03 (RED: KeyError 'month' / 'list_day', comic fetch count 0 — all 6 failing; GREEN: `uv run pytest -q` -> 37 passed; orchestrator re-ran: 37 passed, pushed, clean). No deviations. Note for docs: data-dictionary section B still lists the retired `tm` and lacks list_day/list_events/other_line — update with Task 7. Review: fix_needed (test-only Important) → fixed in 7e08538.

Task 4: complete — fix c397b7d (RED observed per item: 'assert 102 == 100' pinning the 16-level snap; image-less item won the pick; relative base -> None; fixture KeyError), re-review approve; deferred minors: naive `now` must be aware (document in pick()), data-dictionary XKCD `alt` row, no explicit never-raises test for for_page, fixture indentation cosmetic.

Task 5: review fix_needed — Important: the by_day/listed split is not test-pinned (removing the 'already over' filter fails no test) → fix: fixture VEVENT with a far-past DTEND, assert present in by_day, absent from today/upcoming. Minors to fix in the same pass: month_grid holidays given as datetime never flag a cell (normalize with .date()); grid_range hangs for week_start outside 0..6 (guard with % 7); pin the default-span widening (assert 2026-12-25 in by_day under the default span). Fix queued behind the Task 6 writer.

Task 3: complete — re-review approve after the fix (each finding reproduced RED against the old code). Deferred minor (pre-existing, out of scope): the headline dedupe treats a title with no 4+ character word as a duplicate of everything already kept; irrelevant for CJK titles; one-line hardening later (`if not words` skip).

Task 5: implemented in 99a1ac0 (RED: ImportError cannot import name 'grid_range'; GREEN: `uv run pytest -q` -> 28 passed; orchestrator re-ran: 28 passed, pushed, clean). Rulings: (1) the plan's December-2026 cell values were off by one day (Dec 1, 2026 is a Tuesday): grid starts Sun 2026-11-29, Dec 8 sits at weeks[1][2], trailing days 2027-01-01..02 — plan text corrected; (2) calendar spans are inclusive on both ends (fetch to last+1 day 00:00); (3) accepted the worker's deviation: `by_day` indexes every in-span event so month dots never vanish as the day advances, while `today`/`upcoming` keep the pre-existing "already over" filter — cost if wrong: a Today list without past events (desired). Docs: docs/layout.md region map and docs/layout-mock.html month grid regenerated from the real month_grid() (PNG re-rendered, no overflow). Deferred minor for Task 7: in the inverted today cell the dots must not obscure the day number (visible in the mock). Review pending.

Task 4: review fix_needed — Important: the 16-level snap in prepare() is not pinned by any test (the test GIF is pure black/white, already on-level) though the implementation is correct (reviewer probe: grey 100 -> 102). Fix queued (after Task 5 landed, one writer at a time): assert the snapped value on the grey test image; plus three cheap hardening minors (skip items without an image URL when picking; base.resolve() so a relative base does not silently yield None; pin "newest fresh item wins" with a two-fresh-item fixture). Other minors deferred: naive `now` raises TypeError in pick() (for_page swallows it — document), data dictionary lists XKCD `alt` though the code does not read it, no explicit never-raises test for for_page.

Task 3: review fix_needed (3 Important) → fixed in 0a56787: sort newest-first BEFORE the per_feed cap (oldest-first feeds kept their oldest items); one malformed Now News timestamp no longer kills the feed (per-item try/except → undated); Now News page size max(20, per_feed) then window/cap. RED observed for each finding; `uv run pytest -q` -> 23 passed; orchestrator re-ran: 23 passed, pushed, clean. Ruling: Now News fetches 20 per page — cost if wrong: a slightly larger API response. Minors done: fixture typo 渦聞→港聞; pinning test for epoch-seconds and naive-as-UTC dates. Orchestrator live check with real feeds (3 h window, per_feed 10, ~22:00 HKT): CNN 9, RTHK 2, Now 新聞 10. Re-review pending.

Task 4: implemented in bbeb75b (RED: ImportError cannot import name 'comic' — same cause as the plan's ModuleNotFoundError; GREEN 19 passed); orchestrator-verified: live for_page() picked a real War and Peas strip, comic.png 557×300 mode L with exactly 16 levels. Deviation: the aspect-test image is grey, not white (white on a white canvas is unmeasurable). Review pending.

Task 2: complete (commits ee13e92..2dcf836, tests: `uv run pytest -q` -> 2 passed; review: approve). Deferred minors: tests/test_config.py has PEP8 blank lines the plan snippet lacked (cosmetic); docs/config.example.toml repeats week_start = 6 which equals the default (intentional: full example).

Task 3: implemented in 36c5592 (RED observed: TypeError unexpected keyword 'max_age_hours', all 9 failing; GREEN: `uv run pytest -q` -> 11 passed; orchestrator re-ran: 11 passed, clean, pushed). Child's own first implementation had a bug (RSS pubDate never parsed because the Atom namespace string is always truthy) caught by its tests and fixed before commit. Ruling: nownews fixture order NOW-20h, NOW-2h, NOW-1h (oldest first) — the brief's order was self-contradictory, the plan's "oldest first" wins — cost if wrong: none (fixture only). Review pending.

RESUMED 2026-12-08 21:17 HKT: Qwen endpoint up (HTTP 401); fresh reviewer for Task 1 and fresh
implementer for Task 2 dispatched.

Task 1: complete (commits c873fa8..24b7a90, tests: `cd device && go vet ./... && go test ./...` -> ok on go1.27.4; `uv run pytest --version` -> 9.2.0; review: approve). Deferred minor: uv.lock `revision = 3 -> 5` — uv's own side effect of `uv sync`, cosmetic. Reviewer declined to judge: the Playwright download's cleanliness (caches present in ~/.cache/ms-playwright) and on-device behaviour of the binary (covered by Tasks 11–12).

Task 2: implemented in 2dcf836 (RED observed with the implementation stashed: KeyError 'max_age_hours'; GREEN: 2 passed); orchestrator-verified: `uv run pytest -q` -> 2 passed, docs/config.example.toml parses and merges over DEFAULTS to the three feeds / host 192.168.50.177 / screens 08:30-12:00, 22:30-08:30. Review pending.

PAUSED 2026-12-08 ~19:40 HKT at the user's request: the Qwen endpoint (tf-8080, delegation
model) goes offline for maintenance for a few hours. Both running children were stopped
(delegate list = 0 live). Resume on the user's word after
`curl -s -o /dev/null -w '%{http_code}\n' --max-time 8 http://100.74.254.15:8080/v1/models`
answers 401 (= up).

Task 1: implemented in 24b7a90 (pushed); orchestrator-verified: `go vet`/`go test` ok on
go1.27.4, `uv run pytest --version` → 9.2.0, bin/tabloid-show-armv7 = ELF 32-bit ARM with sha256
0cd28983… matching docs/build.md. Review NOT done — the reviewer child was stopped before
delivering; re-dispatch a fresh reviewer for diff c873fa8..24b7a90 on resume. Not complete.

Task 2: IN PROGRESS, stopped mid-task at Step 5 (the child's last words: "Step 4: 2 passed.
Step 5: writing docs/config.example.toml"). Orchestrator re-ran `uv run pytest -q` on the WIP:
2 passed. Uncommitted WIP in the worktree: tests/__init__.py, tests/test_config.py (plan text
verbatim), unremarkable/config.py DEFAULTS edits (diff matches the plan's Interfaces).
docs/config.example.toml NOT written; no commit, no push; RED observation not recorded.
Resume instruction for the fresh implementer: keep the WIP; observe RED by
`git stash push -- unremarkable/config.py`, `uv run pytest -q tests/test_config.py` (FAIL:
KeyError), `git stash pop`, `uv run pytest -q` (PASS), then Steps 5–6 as written.

Task 1: Ruling: accept pytest 9.2.0 for the Expected line "pytest 8." — the plan's binding text is `dev = ["pytest>=8"]`, which resolves to 9.2.0 today, and every planned test uses only stable pytest APIs (asserts, monkeypatch, tmp_path) — cost if wrong: a pytest-9 incompatibility in a test, visible as a failing test, fixable by pinning `<9`.

2026-12-09 10:35 HKT — user follow-up after the A5 test: in dashboard mode the power button
did nothing and the stock UI could not be reached without SSH. Cause: xochitl (stopped while the
page is up) is the stock power-button handler and UI; the sleep loop never suspends while held.
Ruling (user's request): the button works again. Implemented in the clock daemon (`powerkey.go`):
the daemon reads `gpio-keys` (event1) itself and on a short press suspends the tablet a second
later, removes `hold` and stops its own unit — the tablet then behaves like stock on battery
(sleeps between windows), wakes on the next button press, and the next push restores the
dashboard and the daemon. Gated by `tablet.power_button_sleep` (default true) carried in
clock.json; a missing/unreadable button device leaves the button inert. Tests: decodeEvent,
shouldSleep, powerKeyDevice (fake /proc listing), reload flag propagation (RED first). Host
suite 89 passed; Go vet + tests green. Binary 09cdf37c… deployed 10:33, daemon ticking,
clock.json carries power_button_sleep true. Physical verification needs a human press: the user
will try it; exits meanwhile: `tabloid tablet restore`, reboot, hold-power force-off.

2026-12-09 11:10 HKT — button capture verdict: the power button DOES produce evdev events on
gpio-keys (event1), but with codes 102 and 106 — not KEY_POWER (116), which is what the first
watcher waited for, hence "the button does nothing". Watcher now reacts to any EV_KEY press on
the button device (codes logged), and registers the device as a wakeup source at start so a
button suspend can be ended by the button again. Tests updated to the captured codes; go vet +
23 tests green; binary b3fdaab9… built. Tablet unreachable from 11:04 (USB and Wi-Fi both down —
powered off or deep suspend cutting both); deploy pending: as soon as it is reachable, swap the
binary and push. Open question for a later capture: which code is short vs long press (102 vs
106); for now any press suspends, and power-off stays hold-power / SSH.

2026-12-09 12:50 HKT — user ruling: the footer notice must show sleeping/awake right after the
clock-ticking phrase. Implemented: template #status slot (7ch x 1em) after the power phrase;
render.py measures it and writes status/status_cw/status_ch into clock.json plus a second atlas
status-glyphs.png (12 cells "sleepingawke", first-occurrence layout); the daemon blits the word
into the slot (statusCellsLayout anchors page-left = panel-bottom so short words hang left like
text), default "awake", "sleeping" drawn on button press before the suspend, back to "awake"
from the awake marker the suspend script leaves; a page redraw erases the word and reload puts it
back. blit() generalised to take layout + cell functions (clock passes digitsLayout/cellsLayout).
Also fixed the trap that bit the deploy: start_clock kept a running daemon forever, so a swapped
binary never took effect — it now restarts when the on-disk binary is newer than the process
start (FakeTablet gains clock_start_us/clock_file_mtime; two new tests). Suite 91 passed, go vet
+ 26 tests green, binary df1a12f5 deployed 12:46 (needed a manual unit restart to take effect —
the fix above prevents that class of surprise). Live: journal shows status word "awake".
