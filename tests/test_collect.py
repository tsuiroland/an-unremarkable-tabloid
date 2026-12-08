"""Task 6: collect() wires the month view, the daily comic and headlines on
every screen.

Every source is stubbed at the name collect() actually resolves: weather,
air_quality and calendar are attributes of unremarkable.data, while
screens.pick, extras.headlines and comic.for_page are reached through the
modules collect() imports inside the function. Nothing here touches the
network — the retired xkcd/on-this-day sources stay stubbed too, so even the
pre-Task-6 code path cannot reach out.
"""

from __future__ import annotations

import datetime as dt

import pytest

from unremarkable import config, data


def make_cfg() -> dict:
    return config.merge(config.DEFAULTS, {})


def ev(title: str, time: str) -> dict:
    """One calendar event, shaped like unremarkable.data.calendar()'s output."""
    return {"day": dt.date(2026, 12, 8), "start": None, "all_day": False,
            "title": title, "time": time}


@pytest.fixture
def stubs(monkeypatch):
    """Patch every source collect() reaches for; return (calls, state)."""
    calls = {"headlines": 0, "comic": 0, "calendar": 0}
    state = {"screen": "day", "cal": None, "comic_now": None, "headlines_now": None}

    monkeypatch.setattr(data, "weather", lambda cfg: {"tz": "Asia/Hong_Kong"})
    monkeypatch.setattr(data, "air_quality", lambda cfg, env=None: None)
    monkeypatch.setattr("unremarkable.screens.pick",
                        lambda cfg, now, battery: {"screen": state["screen"], "masthead": "T"})

    def fake_headlines(feeds, per_feed=4, max_age_hours=None, now=None):
        calls["headlines"] += 1
        state["headlines_now"] = now
        return []

    def fake_for_page(cfg, now, base, fetch=None):
        calls["comic"] += 1
        state["comic_now"] = now
        return None

    def fake_calendar(cfg, tz, today, span=None):
        calls["calendar"] += 1
        cal = state["cal"]
        if callable(cal):
            return cal(today)
        if cal is None:
            return {"today": [], "upcoming": [], "errors": [], "by_day": {}}
        return cal

    # Retired sources: never reached after Task 6; stubbed so the old code
    # path stays offline while these tests are written first (TDD step 1).
    monkeypatch.setattr("unremarkable.sources.extras.xkcd", lambda: {"num": 0, "title": ""})
    monkeypatch.setattr("unremarkable.sources.extras.on_this_day", lambda day, n=3, lang="en": [])

    monkeypatch.setattr("unremarkable.sources.extras.headlines", fake_headlines)
    monkeypatch.setattr("unremarkable.sources.comic.for_page", fake_for_page)
    monkeypatch.setattr(data, "calendar", fake_calendar)
    return calls, state


def test_context_has_month_comic_headlines(tmp_path, stubs):
    calls, state = stubs
    ctx = data.collect(make_cfg(), tmp_path, at=dt.time(17, 30))
    # The month view is always present, straight from month_grid().
    assert ctx["month"]["weeks"]  # KeyError 'month' before Task 6
    assert ctx["month"]["name"]
    assert all(len(row) == 7 for row in ctx["month"]["weeks"])
    assert {"day", "date", "in_month", "today", "holiday", "events"} <= set(ctx["month"]["weeks"][0][0])
    # Comic and headlines keys exist; the retired modules are None.
    assert ctx["comic"] is None
    assert ctx["headlines"] == []
    assert ctx["xkcd"] is None
    assert ctx["onthisday"] is None
    assert ctx["glance"] is None
    # The comic runs on every screen; headlines run on the day screen
    # (ledger ruling 8 Dec 2026, progress.md: morning/day/night).
    assert calls["comic"] == 1
    assert calls["headlines"] == 1
    # The --at-adjusted now reaches every fetch, unchanged.
    assert ctx["now"].hour == 17 and ctx["now"].minute == 30
    assert state["comic_now"] == ctx["now"]
    assert state["headlines_now"] == ctx["now"]


def test_night_lists_tomorrow(tmp_path, stubs):
    calls, state = stubs
    state["screen"] = "night"
    t1, t2 = ev("Dentist", "10 AM"), ev("Dinner", "7 PM")

    def cal_fn(today):
        return {"today": [ev("Late call", "9 PM")], "upcoming": [], "errors": [],
                "by_day": {today + dt.timedelta(days=1): [t1, t2]}}

    state["cal"] = cal_fn
    ctx = data.collect(make_cfg(), tmp_path)
    assert ctx["list_day"] == "tomorrow"
    assert ctx["list_events"] == [t1, t2]  # tomorrow, from by_day
    # The other day (today, filtered) contributes the one-line summary.
    assert ctx["other_line"] == [{"time": "9 PM", "title": "Late call"}]
    assert calls["headlines"] == 1  # night is inside the gate too


def test_month_survives_calendar_failure(tmp_path, stubs):
    calls, state = stubs

    def raiser(today):
        raise RuntimeError("ical down")

    state["cal"] = raiser
    ctx = data.collect(make_cfg(), tmp_path)
    assert isinstance(ctx["month"]["weeks"], list)  # the grid survives a dead calendar
    assert ctx["month"]["weeks"]
    assert ctx["calendar"] is None
    assert any("Calendar" in p for p in ctx["problems"])
    assert ctx["list_day"] == "today"
    assert ctx["list_events"] == []
    assert ctx["other_line"] == []


def test_month_survives_bad_calendar_config(tmp_path, stubs):
    # A malformed [calendar] config (non-ISO holiday, non-int week_start) must
    # degrade like every other source — an empty grid plus a problems note —
    # instead of crashing the whole render.
    for bad in ({"holidays": ["not-a-date"]}, {"week_start": "sunday"}):
        cfg = config.merge(config.DEFAULTS, {"calendar": bad})
        ctx = data.collect(cfg, tmp_path)
        assert ctx["month"]["weeks"]  # a full grid, just without dots/holidays
        assert all(len(row) == 7 for row in ctx["month"]["weeks"])
        assert any("Calendar" in p for p in ctx["problems"]), bad
        assert ctx["list_day"] == "today"  # the rest of collect still runs


def test_headlines_not_fetched_on_lowbattery(tmp_path, stubs):
    calls, state = stubs
    state["screen"] = "lowbattery"
    ctx = data.collect(make_cfg(), tmp_path)
    assert ctx["screen"] == "lowbattery"
    assert calls["headlines"] == 0
    assert ctx["headlines"] is None
    assert calls["comic"] == 1  # the comic still runs on every screen


def test_headlines_fetched_on_morning(tmp_path, stubs):
    calls, state = stubs
    state["screen"] = "morning"
    ctx = data.collect(make_cfg(), tmp_path)
    assert ctx["screen"] == "morning"
    assert calls["headlines"] == 1  # morning is inside the gate (ledger ruling)
    assert ctx["headlines"] == []
    assert calls["comic"] == 1


def test_today_list_is_filtered_upcoming(tmp_path, stubs):
    calls, state = stubs
    a, b = ev("Standup", "9 AM"), ev("Sync", "1 PM")
    c = ev("Past meeting", "7 AM")  # already over: dots only, never listed
    d, e = ev("Retro", "3 PM"), ev("Demo", "5 PM")
    five = [a, b, d, e, ev("Late sync", "8 PM")]  # five upcoming events today

    def cal_fn(today):
        # calendar['today'] is the filtered list (c is already over); by_day
        # keeps every event for the month dots (ruling, 8 Dec 2026).
        return {"today": five, "upcoming": [], "errors": [],
                "by_day": {today: five + [c]}}

    state["cal"] = cal_fn
    ctx = data.collect(make_cfg(), tmp_path)  # default screen: day
    assert ctx["list_day"] == "today"
    assert len(ctx["list_events"]) == 4  # the list is capped at four
    assert ctx["list_events"] == five[:4]
    dots = [cell for row in ctx["month"]["weeks"] for cell in row if cell["today"]][0]
    assert dots["events"] == 6  # by_day keeps all six, dots are uncapped


def test_other_line_tomorrow(tmp_path, stubs):
    calls, state = stubs
    t1, t2, t3 = ev("Board", "9 AM"), ev("Lunch", "12 PM"), ev("Gym", "6 PM")

    def cal_fn(today):
        return {"today": [ev("Now", "8 AM")], "upcoming": [], "errors": [],
                "by_day": {today + dt.timedelta(days=1): [t1, t2, t3]}}

    state["cal"] = cal_fn
    ctx = data.collect(make_cfg(), tmp_path)  # day screen -> the list is today
    assert ctx["list_day"] == "today"
    assert [e["title"] for e in ctx["list_events"]] == ["Now"]
    # The other day (tomorrow) contributes its first two, time + title only.
    assert ctx["other_line"] == [{"time": "9 AM", "title": "Board"},
                                 {"time": "12 PM", "title": "Lunch"}]