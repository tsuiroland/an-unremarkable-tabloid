# Battery — what the dashboard costs

Two measurements are still **to be taken**: both need hands on the tablet (unplug the USB
cable), so they are not done yet. The method and the exact commands are below; the results
table has empty rows to fill in.

The USB-power case costs nothing: while the tablet is plugged in it is charging, so the
per-minute clock daemon (A2 partial ticks, ~240 ms each, plus a regional GC16 clean every
15 minutes) runs on mains power.

**Policy (user ruling 2026-12-09): `clock.tick_on_battery = true` by default.** On battery
the daemon therefore keeps ticking and holds the tablet awake: A7a below is the *default*
battery mode (~13 %/h awake, about 7 h from full), and A7b (deep sleep) only applies with
`tick_on_battery = false`, or right after a reboot before the daemon is started again.

## A7a — USB-awake drain (tablet unplugged, kept awake, clock ticking)

Measures the cost of the awake state with the clock daemon ticking, which is the worst case
for battery operation.

1. Unplug the USB cable (the tablet then runs on battery, `Discharging`).
2. Keep the sleep loop from suspending it — the clock daemon removes `hold` when it sees
   `Discharging`, so create the hold file yourself and keep it fresh:

   ```sh
   ssh root@192.168.50.177 'touch /home/root/tabloid/hold'
   # every few minutes, for the whole hour:
   ssh root@192.168.50.177 'touch /home/root/tabloid/hold'
   ```

   (A `hold` older than 10 minutes is ignored, so it must be re-touched at least every
   10 minutes; the daemon re-touches it only while charging.)
3. Read the gauge at T0 and again at T0 + 60 min:

   ```sh
   ssh root@192.168.50.177 'cat /sys/class/power_supply/bq27441-0/capacity'
   ```

   (For mAh instead of %: `charge_full` is 3.44 Ah — `cat /sys/class/power_supply/bq27441-0/charge_full`.)
4. **%/h = capacity(T0) − capacity(T0+60 min)**, since the interval is exactly one hour.
5. Clean up:

   ```sh
   ssh root@192.168.50.177 'rm /home/root/tabloid/hold'
   ```

## A7b — deep-sleep drain (tablet on battery overnight, sleep loop running)

Measures the normal battery mode: the tablet wakes for the first 180 s after every 30-minute
boundary (the host timer `tabloid-refresh.timer` pushes then), and deep-sleeps in between.

1. Push the dashboard (`uv run tabloid push`), confirm the sleep loop is running
   (`systemctl is-active tabloid-sleep` → `active`), then **unplug the USB cable**.
2. Leave the tablet on battery overnight — **6 hours or more** — with nothing touching it.
3. Read the gauge before and after:

   ```sh
   ssh root@192.168.50.177 'cat /sys/class/power_supply/bq27441-0/capacity'
   ```

4. **%/h = (capacity(start) − capacity(end)) / hours elapsed.**

## Results

| Mode | Measured | Notes |
|------|----------|-------|
| A7a — USB-awake, clock ticking (unplugged, `hold` kept fresh) | to be measured | |
| A7b — deep sleep, 30-min wake windows (unplugged, overnight) | to be measured | |
| Design estimate, awake idle (spec §3: 100 % → 55 % in 3.5 h, measured by the tabloid author on an rM1, Nov 2026) | ≈ 13 %/h | **estimate, not a measurement** — the tabloid author's figure for an always-awake rM1; our A7a should land near it |

For reference only: the wall-dashboard project measured 0.6 %/h at 5-minute wakes on an rM2
(design §4, approach D) — a different mode (periodic wakes, not deep sleep between 30-minute
windows), quoted here so nobody mistakes it for this deployment's number.