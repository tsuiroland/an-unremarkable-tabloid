"""Sample data for `tabloid preview --demo`.

Renders a full dashboard (month view, daily comic, headlines) without any of
your own accounts, so screenshots for the README or a bug report never leak
personal data. Weather and air quality are still fetched live for the demo
city. The comic and the headlines are sample data; the calendar is sample
events, but they go through the real collect() path as an in-memory ICS feed,
so the month dots, the list and the other-day line are produced by exactly
the code the real dashboard uses.
"""

from __future__ import annotations

import base64
import datetime as dt
import io
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw

from unremarkable import config, data

DEMO_CONFIG = {
    "dashboard": {"title": "The Morning Edition", "name": "Alex"},
    "location": {"name": "Brooklyn, NY", "latitude": 40.6782, "longitude": -73.9442,
                 "timezone": "America/New_York"},
    "units": {"temperature": "fahrenheit", "aqi": "us"},
    "ticktick": {"enabled": True, "max_items": 6},
    "calendar": {"days_ahead": 3},
    "comic": {"sources": []},         # the sample comic below; no live fetch
    "headlines": {"enabled": False},  # the sample headlines below; no live fetch
}


def _task(title: str, when: str = "", high: bool = False) -> dict[str, Any]:
    return {"title": title, "when": when, "high": high}


def _demo_ics(tz: ZoneInfo, today: dt.date) -> str:
    """Sample events today / tomorrow / the day after, as one ICS document.
    Times are anchored on the demo city's today so the month grid, the dots
    and the lists always have data, whatever day the demo runs on."""
    events = [
        (today, [(9, 30, "Standup"), (11, 0, "Design review"),
                 (14, 0, "1:1 with Sam"), (19, 30, "Team sync")]),
        (today + dt.timedelta(days=1), [(10, 0, "Dentist"), (15, 0, "Budget call"),
                                        (19, 0, "Dinner")]),
        (today + dt.timedelta(days=2), [(8, 0, "Farmers market")]),
    ]
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//tabloid demo//EN", "CALSCALE:GREGORIAN"]
    n = 0
    for day, items in events:
        for h, m, title in items:
            n += 1
            start = dt.datetime.combine(day, dt.time(h, m), tz).astimezone(dt.timezone.utc)
            lines += ["BEGIN:VEVENT", f"UID:demo-{n}@tabloid.test", "DTSTAMP:20261201T000000Z",
                      f"DTSTART:{start:%Y%m%dT%H%M%SZ}", f"SUMMARY:{title}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines)


def _demo_comic_image() -> str:
    """A small smiley PNG as a data: URI — the demo's daily comic."""
    img = Image.new("L", (300, 300), 255)
    d = ImageDraw.Draw(img)
    d.ellipse((30, 30, 270, 270), outline=0, width=10)
    d.ellipse((100, 110, 124, 134), fill=0)
    d.ellipse((176, 110, 200, 134), fill=0)
    d.arc((90, 130, 210, 230), start=20, end=160, fill=0, width=10)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


# Three feeds, ten word-distinct sample titles each — the same shape the real
# headlines() returns, Chinese for the RTHK and Now feeds.
DEMO_HEADLINES = [
    {"name": "CNN", "items": [{"title": t, "source": "", "published": None} for t in (
        "Analysts split on whether the rate cut lands before the spring",
        "Coastal cities brace for the year's highest tide this weekend",
        "Chipmakers pledge new fabs as demand outstrips forecasts",
        "Talks resume over a framework for the shared rail corridor",
        "Storm system weakens after leaving thousands without power",
        "Museum returns a disputed sculpture after 40-year loan",
        "Startups bet on smaller models as inference costs fall",
        "Wintry mix expected to slow evening commutes in the north",
        "League expands review rules after two disputed calls",
        "Harbor cleanup reaches the halfway mark ahead of schedule")]},
    {"name": "RTHK 即時新聞", "items": [{"title": t, "source": "", "published": None} for t in (
        "政府公布新一年度財政預算初步框架",
        "市建局啟動兩個舊區重建項目諮詢",
        "機場客運量回復至疫情前八成水平",
        "環保團體促請加強管制即棄塑膠",
        "港股收市上升 成交額逾千億",
        "教育局推初中人工智能課程先導計劃",
        "醫管局提醒市民接種季節性流感疫苗",
        "西九文化區冬季節目本周開鑼",
        "運輸署檢討過海隧道分流安排",
        "科學園初創融資額創新高")]},
    {"name": "Now 新聞", "items": [{"title": t, "source": "", "published": None} for t in (
        "李家超：繼續全力支持國際調解院落戶香港",
        "警方搗破洗黑錢集團 涉款約三億元",
        "寒潮週末抵港 天文台料市區降至十二度",
        "區議會討論夜經濟 延長商場營業時間",
        "港鐵星期日維修 東涌綫服務調整",
        "學界游泳比賽刷新兩項紀錄",
        "房屋協會推出過渡房屋新申請期",
        "消委會測試十八款暖風機安全表現",
        "大嶼山登山徑完成路段維修重開",
        "本地樂團周末舉行露天音樂會")]},
]


def collect(base: Path, battery: dict[str, Any] | None = None, at: dt.time | None = None) -> dict[str, Any]:
    cfg = config.merge(config.DEFAULTS, DEMO_CONFIG)
    # The demo calendar: sample events through the real collect() path, as an
    # in-memory ICS feed (live calendars stay off in demo mode).
    tz = ZoneInfo(cfg["location"]["timezone"])
    today = dt.datetime.now(tz).date()
    ics = _demo_ics(tz, today)
    cfg["calendar"]["ics_urls"] = ["data:text/calendar;base64,"
                                   + base64.b64encode(ics.encode()).decode()]
    ctx = data.collect(cfg, base, battery=battery or {"level": 82, "charging": False}, at=at)
    today = ctx["now"].date()
    day = lambda n: today + dt.timedelta(days=n)  # noqa: E731
    # Sample comic and headlines: deterministic, and real news stays out of
    # screenshots. month/list_events/other_line already came from collect().
    ctx["comic"] = {"source": "War and Peas", "title": "The Grim Reaper's day off",
                    "image": _demo_comic_image(), "url": "", "link": "", "published": None}
    ctx["headlines"] = DEMO_HEADLINES
    groups = [
        {"name": "Home", "items": [
            _task("Renew car insurance", "Overdue", True), _task("Book flights for the holidays", "Today"),
            _task("Fix the squeaky hinge"), _task("Return library books", "Sat"),
            _task("Order more coffee beans"), _task("Call grandma"), _task("Water the ferns")]},
        {"name": "Work", "items": [
            _task("Ship the onboarding redesign", "Today 3 PM", True), _task("Review Sam's pull request", "Today"),
            _task("Draft Q1 roadmap", "Fri"), _task("Update the status page copy"),
            _task("Prep slides for all-hands", "Mon")]},
    ]
    ctx["tasks"] = {"groups": groups, "items": [i for g in groups for i in g["items"]],
                    "count": sum(len(g["items"]) for g in groups)}
    ctx["sports"] = [{
        "name": "Knicks", "sport": "basketball",
        "next": {"opponent": "Celtics", "home": True, "competition": "NBA", "day": f"{day(2):%a %b} {day(2).day}",
                 "time": "7:30 PM", "venue": "", "days_away": 2},
        "last": {"opponent": "Heat", "score": "112–104", "result": "W", "home": False},
        "table": {"rank": "2", "points": None, "record": "14–6", "group": None},
    }]
    ctx["notes"] = []
    items = ctx["tasks"]["items"]
    ctx["due_today"] = [i for i in items if i["when"].startswith(("Overdue", "Today"))]
    ctx["due_tomorrow"] = ctx["due_today"] + [i for i in items if i["when"] == "Sat"][:1]
    return ctx