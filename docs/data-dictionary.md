# Data dictionary — rM1 dashboard

Every field the host renders, every file that crosses to the tablet, and every device
interface the clock daemon touches. "Ours" marks additions on branch `rm1-dashboard`; the rest
is tabloid as cloned. Types are Python-ish on the host side, C structs on the device side.

## A. `config.toml` (host; git-ignored — contains the iCal secrets)

| Key | Type | Default / value | Meaning |
|---|---|---|---|
| `dashboard.title` | str | user's masthead | Shown top-left |
| `dashboard.orientation` | `"landscape"\|"portrait"` | `landscape` | Page orientation before rotation |
| `dashboard.rotate` | int | `90` | Degrees applied to the screenshot to reach panel orientation |
| `location.name` | str | `"Hong Kong"` | Label only |
| `location.latitude`, `location.longitude` | float | from `tabloid init --city` | Open-Meteo query |
| `location.timezone` | str | `"auto"` | IANA zone for display times (HKT) |
| `units.temperature` | `"celsius"\|"fahrenheit"` | ours: `celsius` | |
| `units.aqi` | `"us"\|"eu"` | `us` | |
| `calendar.ics_urls` | list[str] | user pastes | Secret iCal links |
| `calendar.days_ahead` | int | `3` | Days of events fetched for the dots and the list |
| `calendar.week_start` | int | ours: `6` (Sunday) | First weekday column of the month grid (0 = Monday) |
| `[comic]` | table | **ours** | `enabled = true`, `change_at = "08:30"`, `sources = ["warandpeas", "pdl", "theycantalk", "xkcd"]` (ordered), `max_age_hours = 24` |
| `[screens]` | table | ours: `morning = "08:30-12:00"`, `night = "22:30-08:30"` | Greetings only; every screen is the same three-column page |
| `headlines.enabled` | bool | `true` | |
| `headlines.per_feed` | int | ours: `10` | Max items per feed |
| `headlines.max_age_hours` | int | **ours, new** `3` | Drop items older than this |
| `headlines.feeds` | list[str \| dict] | ours: CNN (Google News), RTHK, Now News | `{"name": ..., "url": ...}` RSS/Atom, or `{"kind": "nownews", "name": ..., "category": 119}` **ours** |
| `schedule.minutes` | int | `30` | Refresh interval; must match the timer |
| `tablet.host` | str | ours: `192.168.50.177` (Wi-Fi, router-reserved) | SSH target; USB `10.11.99.1` only for setup/maintenance |
| `tablet.user` | str | `root` | |
| `tablet.key` | str | ours: `~/.ssh/id_ed25519` (code default `~/.ssh/remarkable_dashboard`) | Host private key whose public half is enrolled on the tablet |
| `tablet.awake_seconds` | int | `180` | Length of the wake window on battery; pushes must land inside it |
| `clock.tick_on_battery` | bool | `true` (user ruling 2026-12-09) | Keep ticking the clock on battery (~13 %/h, ~7 h from full); `false` = deep sleep on battery, snapshot time only |
| `tablet.remote_dir` | str | `/home/root/tabloid` | Only directory touched on the tablet |
| `tablet.sleep` | bool | `true` | Run the sleep loop (battery mode) |
| `battery.low` | int | `10` | Percent that triggers the "charge me" screen |

## B. Page data model (Jinja context of `templates/dashboard.html`)

| Variable | Type | Produced by | Notes |
|---|---|---|---|
| `now` | datetime | data.py | Render time, local tz; `now.strftime(...)` in template; **ours:** also fills `#clock` snapshot text `HH:MM` |
| `screen` | `"morning"\|"day"\|"night"\|"lowbattery"` | screens.py | Decides which modules show |
| `masthead` | str | screens.py | Title or greeting |
| `orientation`, `width`, `height` | str, int, int | render.py | `landscape`, 1872, 1404 |
| `fonts` | str (path) | render.py | Directory of bundled woff2 fonts |
| `weather` | dict or None | sources/weather | See B1 |
| `aqi` | `{value:int, label:str, source:str, pm25:float\|None, scale:str}` or None | sources | |
| `calendar` | `{today: list[event], upcoming: list[day]}` or None | sources/calendar | `event = {title:str, time:str ("All day" or "HH:MM"), all_day:bool}`; `day = {date:date, label:str, events:list[event]}` |
| `month` | `{name:str, year:int, week:int, weeks:list[list[cell]]}` **ours** | data.py (from the same iCal data) | `cell = {day:int, date:date, in_month:bool, today:bool, holiday:bool, events:int}`; 5 or 6 weeks, Sunday first |
| `comic` | `{source:str, title:str, image:str (file path), url:str, published:datetime}` or None **ours** | sources/comic.py | Deterministic per local date; `None` → "No comic today" box |
| `list_day` | `"today"` or `"tomorrow"` (the night screen lists tomorrow) **ours** | data.py | Which day the events list under the month grid shows, and the label on the other-day line (`other_line`) |
| `list_events` | list[event], at most 4 **ours** | data.py | Today: the filtered upcoming events (calendar['today']); tomorrow: calendar['by_day'][tomorrow] |
| `other_line` | list[`{time: str, title: str}`], at most 2 **ours** | data.py | The other day's first events, for the line at the bottom of the calendar column |
| `tm`, `xkcd`, `onthisday`, `glance` | None | data.py | Retired on this branch (kept in the context as None so old guards render); the comic module replaced `xkcd` |
| `tasks` | list[task] | sources/ticktick | `task = {title:str, when:str, high:bool, list:str}` |
| `due_today`, `due_tomorrow` | list[task] | data.py | |
| `headlines` | list[feed] | sources/extras.headlines | `feed = {name:str, items:list[{title:str, source:str, published:datetime **ours**}]}`; already windowed, capped, deduped |
| `glance` | `{next:{title,time,in}\|None, meetings_left:int, due_today:int, overdue:int, bars:list[{label:str, note:str, pct:int}]}` | data.py | Day screen only |
| `sports` | list[team] | sources/sports | See tabloid; not used by us |
| `xkcd`, `quote`, `onthisday`, `notes_title` | various | data.py | Optional modules |
| `battery` | `{level:int, charging:bool}` or None | device.py | Read over SSH at push time |

### B1. `weather`

| Field | Type | Source (Open-Meteo) |
|---|---|---|
| `temp`, `feels` | int ° | `current.temperature_2m`, `current.apparent_temperature` (rounded) |
| `unit` | `"C"\|"F"` | from `units.temperature` |
| `icon`, `text` | str | mapped from `current.weather_code` |
| `today` | day | `daily` index 0 |
| `days` | list[day] (5) | `daily` indexes 1-5 |
| `hourly` | list[`{label:str, temp:int, icon:str, rain:int}`] | `hourly` next 10 h |
| day | `{date:date, name:str, high:int, low:int, text:str, icon:str, rain:int}` | |

## C. External source schemas (as consumed)

| Source | Endpoint | Fields used | Timestamp |
|---|---|---|---|
| Open-Meteo | `https://api.open-meteo.com/v1/forecast?...` | `current.{temperature_2m,apparent_temperature,weather_code}`, `hourly.{time,temperature_2m,precipitation_probability,weather_code}`, `daily.{time,temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code}` | ISO 8601 |
| iCal | any `https://…ics` | `SUMMARY`, `DTSTART`, all-day flag | iCal date / datetime |
| Google News (CNN) | `https://news.google.com/rss/search?q=site:cnn.com&hl=en-US&gl=US&ceid=US:en` | `item/title` (`"Headline - CNN"`, suffix stripped), `item/pubDate`, `item/source` | RFC 822 (`Tue, 08 Dec 2026 07:40:57 GMT`) |
| RTHK 即時新聞 | `https://rthk9.rthk.hk/rthk/news/rss/c_expressnews_greaterchina.xml` | `channel/title`, `item/title` (CDATA, zh-HK), `item/pubDate`, `item/link`, `item/guid` | RFC 822 with `+0800` |
| Now News | `https://newsapi1.now.com/pccw-news-api/api/getNewsList?category=119&pageNo=1&pageSize=20` | JSON array: `newsId:str`, `title:str` (zh), `categoryName:str`, `publishDate` | epoch **milliseconds** |
| TickTick | Open API (optional) | tasks | — |
| War and Peas | `https://warandpeas.com/feed/` (RSS) | `item/title`, `item/pubDate`, first image in `enclosure` / `media:content` / content `<img>` **ours** | RFC 822 |
| Poorly Drawn Lines | `https://poorlydrawnlines.com/feed/` (RSS) | same; images are `wp-content/uploads/…/*.png` enclosures **ours** | RFC 822 |
| They Can Talk | `https://theycantalk.com/rss` (RSS) | same; images are `64.media.tumblr.com/…` inside the content **ours** | RFC 822 |
| XKCD | `https://xkcd.com/info.0.json` | `num`, `safe_title`, `img`, `alt`, `year`, `month`, `day` **ours** (fallback) | date fields |

Windowing rule (ours): keep items with `published ≥ now − max_age_hours`, newest first, then
`per_feed`. Items without a parsable timestamp are dropped (never shown as fresh).

## D. Files exchanged host → tablet (all under `/home/root/tabloid`)

| File | Direction | Format | Written by | Read by |
|---|---|---|---|---|
| `dashboard.png` | host → tablet | PNG, 1404×1872, 16 grey levels | device.py on push | `tabloid-show` |
| `clock.json` | host → tablet | JSON `{"x": int, "y": int, "w": int, "h": int, "size": int, "cw": int, "ch": int, "waveform": str}` — the box of the five glyph cells on the panel, measured from `#clock` each render and trimmed to the digits' ink band plus 3 px (default layout: `103, 85, 119 × 525`), so a tick never repaints the header rule; `size` = font px (150); `cw` = one cell = 1ch of Fraunces 700 at `size` px (105); `ch` = the trimmed band height (119); `waveform` from `[clock]` (default `A2`, chosen by the Task 11 spike); `tick_on_battery`; `status`/`status_cw`/`status_ch`/`status_h_css` (2026-12-09): the footer slot where the daemon draws the sleeping/awake word — measured from the `#status` span right after the power phrase, atlas `status-glyphs.png` (12 cells `sleepingawke`, first occurrence wins) |
(bool, default true — user ruling 2026-12-09: the daemon ticks on battery too, ~13 %/h;
false = deep sleep on battery and the page shows only the host snapshot). Alignment contract: `#clock` draws each character centred in a 1ch cell with the five cells starting 38 px into its 600 px box (no tabular-nums, `letter-spacing: 0`), the atlas uses the same cells, and the daemon stacks the cells bottom-up centred in the rect — page clock and tick coincide pixel for pixel (`test_page_clock_equals_daemon_blit`) | render.py (ours) → device.py | `tabloid-clock` (ours) |
| `clock-glyphs.png` | host → tablet, when its sha256 changes | PNG, 8-bit grey, 11 cells in order `0 1 2 3 4 5 6 7 8 9 :`, each cell `cw × ch`, background 255, glyph 0 | render.py (ours) | `tabloid-clock` (ours) |
| `status-glyphs.png` | host → tablet, when its sha256 changes | PNG, 8-bit grey, 12 cells in order `s l e e p i n g a w k e`, each cell `status_cw × status_ch`, background 255, glyph 0; the repeated `e` cells stay unused | render.py (ours) | `tabloid-clock` (ours) |
| `offset` | host → tablet | ASCII int, UTC offset seconds (HKT `28800`) | device.py each push | sleep-loop.sh, tabloid-clock |
| `busy` | host → tablet | empty file; mtime = push start; ignored once 5 min old | device.py | sleep-loop.sh, tabloid-clock |
| `hold` | tablet | empty file; presence = stay awake | tabloid-clock (mains, or battery while `tick_on_battery`) or a human | sleep-loop.sh |
| `tabloid-show` | host → tablet | static armv7 ELF, built from `device/main.go` (ours, from source) | device.py (`tablet setup`) | systemd transient (one-shot per push) |
| `tabloid-clock` | host → tablet | static armv7 ELF, built from `device/clock/main.go` (ours) | device.py (ours) | transient unit `tabloid-clock` |
| `sleep-loop.sh` | host → tablet | POSIX sh | device.py | transient sleep unit |
| `tabloid.log` | tablet | text | sleep-loop / pushes | humans |

## E. Device interfaces (reMarkable 1, kernel 5.4.70)

| Interface | Details |
|---|---|
| `/dev/fb0` | 1404 × 1872 visible, 16 bpp RGB565 little-endian (2 bytes/pixel); geometry from `FBIOGET_VSCREENINFO` {xres, yres, xres_virtual, yres_virtual}, line length from `FBIOGET_FSCREENINFO` |
| `MXCFB_SEND_UPDATE` | `0x4048462E` — `struct mxcfb_update_data { update_region {top,left,width,height}, waveform_mode, update_mode, update_marker, temp, flags, dither_mode, quant_bit, alt_buffer_data }` (72 bytes on ARM32), then `MXCFB_WAIT_FOR_UPDATE_COMPLETE` `0xC008462F` with `{marker, collision_test}` |
| waveform modes | i.MX EPDC: `DU = 1`, `GC16 = 2` (full quality, flashes; what tabloid-show uses), `GL16 = 3` (16-grey, glare-less), `A2 = 4` (1-bit fast, ~120-260 ms, our minute ticks); `GLR16 = 4`/`GLD16 = 5` per the rM1 header differ from A2 — the spike decides, see plan Task 11 |
| update modes | `UPDATE_MODE_PARTIAL = 0`, `UPDATE_MODE_FULL = 1` (from `include/uapi/linux/mxcfb.h`, reMarkable/linux `rm1xx_5.4.70_v1.6.x`; tabloid-show uses FULL = 1) |
| temp / flags | `TEMP_USE_AMBIENT = 0x1000`; `EPDC_FLAG_FORCE_MONOCHROME = 0x02`, `EPDC_FLAG_USE_REGAL = 0x8000` |
| Power | `/sys/class/power_supply/bq27441-0/status` ∈ `Charging`, `Full`, `Discharging` (`capacity`, `charge_full` µAh, `voltage_now` µV) |
| Sleep | `/sys/power/state` (`mem`), `/sys/class/rtc/rtc0/wakealarm` (`+seconds`) |
| Model | `/sys/devices/soc0/machine` (`reMarkable 1.0`), `soc_id` (`i.MX6SL`) |

## F. Units and commands

| Name | Where | Purpose |
|---|---|---|
| `tabloid-refresh.timer` / `.service` | host, `~/.config/systemd/user/` (ours) | `OnCalendar=*-*-* *:00/30:00` → `uv run tabloid push` |
| `tabloid-sleep` transient unit (`SLEEP_UNIT` in device.py) | tablet, `systemd-run` | Deep sleep between windows |
| `tabloid-clock` transient unit | tablet, `systemd-run` (ours) | Minute ticks (mains, and battery while `tick_on_battery`) |
| `tabloid preview --demo` | host | Render without touching the tablet |
| `tabloid push` | host | Render + show now |
| `tabloid tablet setup` / `restore` / `backup` | host | Install / undo / back up notebooks |
| `tabloid schedule install` | host | Prints a cron line — we use the systemd timer instead (ours) |
