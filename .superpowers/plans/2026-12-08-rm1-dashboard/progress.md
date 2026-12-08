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

Task 1: Ruling: accept pytest 9.2.0 for the Expected line "pytest 8." — the plan's binding text is `dev = ["pytest>=8"]`, which resolves to 9.2.0 today, and every planned test uses only stable pytest APIs (asserts, monkeypatch, tmp_path) — cost if wrong: a pytest-9 incompatibility in a test, visible as a failing test, fixable by pinning `<9`.
