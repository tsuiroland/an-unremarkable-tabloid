# Clock — waveform spike and decisions (plan Task 11)

Measured on the real tablet, not from memory: reMarkable 1.0, firmware 3.30.0.117,
kernel 5.4.70-v1.6.4-rm10x, EPDC through `/dev/fb0` — `xres=1404 yres=1872
xres_virtual=1408 yoffset=0 bpp=16 line_length=2816` (`tabloid-show -info`).

- Binary: `tabloid-clock-armv7` sha256 `5374bc9c…a35dda` (docs/build.md), uploaded over USB.
- Run: 2026-12-09 03:08 HKT, `tabloid-clock -spike`, xochitl stopped for the 100 s
  of the run (watchdog armed to restart it after 240 s), restarted afterwards: `active`.
- Raw output: every line the spike printed is reproduced in the table below.

## Timings

Each update = write the 400×200 px region to the framebuffer, `MXCFB_SEND_UPDATE`
(PARTIAL mode, ambient temperature), then `WAIT_FOR_COMPLETE`.

| mode | value | updates (ms)                         | median | verdict                     |
|------|-------|--------------------------------------|--------|-----------------------------|
| A2   | 4     | 221, 226, 228, 227, 227              | 227 ms | fastest and stable — chosen |
| A2IN | 9     | 80, 5023, 310, 5086, 192             | 310 ms | erratic: two 5-second stalls — rejected |
| GL16 | 3     | 118, 824, 827, 817, 827              | 824 ms | grey mode, 3.6× slower      |
| DU   | 1     | 81, 399, 398, 397, 397               | 397 ms | stable — first fallback     |
| GC16 | 2     | 85, 823, 827, 829, 818               | 823 ms | full quality, flashes — the clean |

The first update of each mode is faster because it follows the previous mode's last
frame with few pixel transitions. No ioctl error occurred in any mode.

## Decision

- `clock.waveform = "A2"` (value 4) for the minute ticks in the clock's glyph box
  (119×525 px on the panel; the 400×200 spike region took 227 ms, so expect about 200–250 ms),
  no full-page flash.
- Regional GC16 clean every `clean_minutes = 15` (about 820 ms, confined to the clock box).
- A2IN is rejected (stalls). GL16/GC16 as the tick waveform cost 3.6× more for no gain on
  1-bit content. DU is the fallback if A2 ever ghosts badly on this panel.
- The header conflict (4 = A2 in one table, GLR16 = 4 in another) is settled by the
  measurement: value 4 behaves as a fast 1-bit mode here — a grey mode would take
  ~800 ms like GL16 and GC16.

Fallback order on device (design §8): A2 → DU → regional GC16 → snapshot clock.

## Battery policy (user ruling 2026-12-09)

`clock.tick_on_battery = true` (default): the daemon ticks on battery too and touches `hold`
every 30 s, so the tablet no longer sleeps while the policy is on — about 13 %/h awake, i.e.
roughly 7 h from full. With `false`, the old behaviour returns: on battery the daemon drops
`hold` and idles, the sleep loop suspends the tablet between the :00/:30 windows and the page
shows the host-rendered snapshot time. An unreadable power sensor is treated as idle with no
hold, so a broken sensor can never keep the tablet awake forever.

## Not measured — needs eyes on the panel

Flash and residual ghosting cannot be read back from an e-ink panel. The spike leaves
five witness bands on screen (one per mode at x=100, y=100/350/600/850/1100, each after
20 black/white alternations) until xochitl redraws. To look at them:

```
ssh root@192.168.50.177 'systemctl stop xochitl; /home/root/tabloid/tabloid-show /home/root/tabloid/blank.png; /home/root/tabloid/tabloid-clock -spike'
# watch the panel, then bring the stock UI back:
ssh root@192.168.50.177 'systemctl start xochitl'
```

If the ticks leave ghosting that the 15-minute clean does not clear, set
`waveform = "DU"` in `config.toml` (one value, pushed with the next page).
