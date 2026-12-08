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
    assert len(out["by_day"][dt.date(2026, 12, 8)]) == 2