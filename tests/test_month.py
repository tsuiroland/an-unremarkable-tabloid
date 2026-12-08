"""Task 5: month view — grid_range, month_grid, and calendar's span fetch."""
import datetime as dt
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

from unremarkable.data import calendar, grid_range, month_grid  # noqa: F401

FIX = Path(__file__).parent / "fixtures"
HKT = ZoneInfo("Asia/Hong_Kong")
TODAY = dt.date(2026, 12, 8)  # a Tuesday, ISO week 50


def _cell(grid, day):
    return next(c for week in grid["weeks"] for c in week if c["date"] == day)


class _FakeResponse:
    def __init__(self, body):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_dec_2026_sunday_start():
    grid = month_grid({TODAY: [{"title": "Standup"}, {"title": "Team sync"}]},
                      2026, 12, TODAY, week_start=6,
                      holidays=[dt.date(2026, 12, 25)])
    assert grid["name"] == "December"
    assert grid["year"] == 2026
    assert grid["week"] == 50
    assert len(grid["weeks"]) == 5
    # Ruling 2026-12-08: the plan's Dec 2026 cells were off by one day — 2026-12-01
    # is a Tuesday, so the Sunday-start grid begins 2026-11-29 and today is weeks[1][2].
    assert grid["weeks"][0][0]["date"] == dt.date(2026, 11, 29)
    assert grid["weeks"][0][0]["in_month"] is False
    assert grid["weeks"][1][2]["today"] is True
    assert grid["weeks"][1][2]["events"] == 2
    assert _cell(grid, dt.date(2026, 12, 25))["holiday"] is True
    assert _cell(grid, dt.date(2026, 12, 24))["holiday"] is False


def test_may_2027_has_six_rows():
    grid = month_grid({}, 2027, 5, dt.date(2027, 5, 1), week_start=6)
    assert len(grid["weeks"]) == 6


def test_monday_start_shifts():
    sun = month_grid({}, 2027, 2, dt.date(2027, 2, 1), week_start=6)
    assert sun["weeks"][0][0]["date"] == dt.date(2027, 1, 31)
    mon = month_grid({}, 2027, 2, dt.date(2027, 2, 1), week_start=0)
    assert mon["weeks"][0][0]["date"] == dt.date(2027, 2, 1)


def test_year_boundary_cells():
    grid = month_grid({}, 2026, 12, TODAY, week_start=6)
    # Ruling: the grid ends 2027-01-02 — the day before the next Sunday after the month
    tail = [c for c in grid["weeks"][-1] if c["date"] > dt.date(2026, 12, 31)]
    assert [c["date"] for c in tail] == [dt.date(2027, 1, 1), dt.date(2027, 1, 2)]
    assert all(c["in_month"] is False for c in tail)


def test_calendar_span(monkeypatch):
    body = (FIX / "basic.ics").read_bytes()
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=None, **kw: _FakeResponse(body))
    cfg = {"calendar": {"ics_urls": ["https://example.com/basic.ics"], "days_ahead": 3}}
    out = calendar(cfg, HKT, TODAY, span=(dt.date(2026, 11, 29), dt.date(2026, 12, 31)))
    assert out is not None
    assert out["errors"] == []
    assert len(out["by_day"][dt.date(2026, 12, 8)]) == 2
    assert dt.date(2027, 1, 2) not in out["by_day"]  # Lunch is past the span end
    # Ruling: span dates are INCLUSIVE on both ends — an event on the last day is kept
    out = calendar(cfg, HKT, TODAY, span=(dt.date(2026, 11, 29), dt.date(2027, 1, 2)))
    assert out is not None
    assert [e["title"] for e in out["by_day"][dt.date(2027, 1, 2)]] == ["Lunch"]
    out = calendar(cfg, HKT, TODAY)  # default span covers today + days_ahead
    assert out is not None
    assert dt.date(2026, 12, 9) in out["by_day"]
    # Review fix (c): the default span covers the WHOLE grid (through 2027-01-02),
    # not just today + days_ahead (2026-12-11)
    assert [e["title"] for e in out["by_day"][dt.date(2026, 12, 25)]] == ["Christmas Day"]
    assert len(out["by_day"][dt.date(2026, 12, 8)]) == 2


def test_past_event_kept_in_dots_but_not_listed(monkeypatch):
    """Review fix (Task 5): an event that has ended stays in by_day (the month
    dots) but must never reach the today/upcoming lists. 'Ancient meeting'
    (2026-11-30 10:00-11:00 HKT, inside the grid span) is long over for any run
    after 8 Dec 2026."""
    body = (FIX / "basic.ics").read_bytes()
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=None, **kw: _FakeResponse(body))
    cfg = {"calendar": {"ics_urls": ["https://example.com/basic.ics"], "days_ahead": 3}}
    out = calendar(cfg, HKT, dt.date(2026, 12, 8))
    assert out is not None and out["errors"] == []
    assert [e["title"] for e in out["by_day"][dt.date(2026, 11, 30)]] == ["Ancient meeting"]
    assert all(e["title"] != "Ancient meeting" for e in out["today"])
    assert all(e["title"] != "Ancient meeting"
               for day in out["upcoming"] for e in day["events"])
    # The two list-side checks above are vacuous with today=2026-12-08 (30 Nov is
    # in neither today's nor upcoming 9-11 Dec's day), so pin the lists where they
    # DO cover 30 Nov: as the first upcoming day (today = the eve) and as today.
    eve = calendar(cfg, HKT, dt.date(2026, 11, 29))
    assert eve is not None
    entry = next(d for d in eve["upcoming"] if d["date"] == dt.date(2026, 11, 30))
    assert all(e["title"] != "Ancient meeting" for e in entry["events"])
    same = calendar(cfg, HKT, dt.date(2026, 11, 30))
    assert same is not None
    assert all(e["title"] != "Ancient meeting" for e in same["today"])


def test_holiday_datetime_flags_cell():
    # Review fix (a): a dt.datetime holiday must still flag the cell — datetime is
    # a date subclass, so it passes isinstance(h, dt.date) and then never matches a
    # plain date; month_grid has to normalise it with .date()
    grid = month_grid({}, 2026, 12, TODAY, week_start=6,
                      holidays={dt.datetime(2026, 12, 25)})
    assert _cell(grid, dt.date(2026, 12, 25))["holiday"] is True


def test_week_start_out_of_range():
    # Review fix (b): week_start 13 must not hang the weekday scan — grid_range
    # normalises with week_start % 7, so 13 behaves exactly like 6 (Sunday)
    assert grid_range(2026, 12, 13) == grid_range(2026, 12, 6)