# Build notes — shipped device binaries

Every binary shipped in `unremarkable/bin/` is recorded here with its `go version`
and `sha256sum` (Global Constraints, plan 2026-12-08).

## tabloid-show-armv7

Built from source on 2026-12-08 from `device/main.go` (module `tabloid-show`, go 1.22 directive).

- Toolchain: `go version go1.27.4 linux/amd64` (mise, `go@latest`, installed 2026-12-08)
- Build command (from `device/`):
  `GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 go build -trimpath -ldflags='-s -w' -o /tmp/tabloid-show-armv7 .`
- sha256 (new, built from source — **now shipped**):
  `0cd2898321fa2ae5ecec3fa8c6b88d1ba5fbe6370f9cb35323ac80f975b2b01e`
- sha256 (previously shipped, upstream prebuilt binary — replaced):
  `2eb7a8206e9da4920a5036d9383518e7e5d40c6ba2cfe2a09ceb2a891c4b1d00`

Both are `ELF 32-bit LSB executable, ARM, EABI5 ... statically linked, stripped`.
## tabloid-clock-armv7

Built from source on 2026-12-09 from `device/clock/` (package `main` of module
`tabloid-show`, using `device/epdc`). It replaces the text placeholder shipped by Task 9.

- Toolchain: `go version go1.27.4 linux/amd64` (mise)
- Build command (from `device/`):
  `GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 go build -trimpath -ldflags='-s -w' -o ../unremarkable/bin/tabloid-clock-armv7 ./clock`
- sha256 (shipped now — rebuilt 2026-12-09 for the sleeping/awake footer word
  (status-glyphs.png atlas + status slot in clock.json):
  `df1a12f576823d16e8fff93d94cafdeae8f658c4184c773c1f3aa3a7925e9caf`
- sha256 (replaced earlier the same day — the live button test build):
 reacts to any
  gpio-keys press (firmware sent 102/106 in one capture and 116 in another), registers
  the button as a wakeup source where the kernel allows it, and sets a 30-minute RTC
  alarm as the wake safety net before suspending):
  `5a8660f0e44d05c777a6fd2f1bf4ce643afd1d2563510d6bb8239168932f5d95`
- sha256 (replaced earlier the same day): `09cdf37c2d38a5e7b204704c4ee499740b2e9f0ebb2966180702f1d12fafc06f`
- sha256 (replaced, earlier builds of 2026-12-09): `db7cbd061a55fdb701c2856a69284977001a054b5cb4c2c5605acccdcaf8a0fe`
- sha256 (replaced, earlier builds of 2026-12-09): `811f58b0474d4ea150f46213332a29ea461cd712eb1981bd38e5cfb3f0199438`
- sha256 (replaced, earlier builds of 2026-12-09): `0e2b66e0d4fedb2a4e427cf1fa4ea6d69b59c99af69d6c0a0424f1b442861736`
  (after the Task 10 review) and `5374bc9cc72118b2d3b05bada7ffb10be1bb645af9a5b754d8e689841fa35dda` (first)
- `file`: `ELF 32-bit LSB executable, ARM, EABI5 version 1 (SYSV), statically linked, stripped`

## tabloid-show-armv7 — rebuilt 2026-12-09 after the `epdc` package split

Same source and behaviour; `device/main.go` now uses `device/epdc` for the framebuffer
and EPDC ioctls (shared with the clock daemon). CLI unchanged.

- Build command (from `device/`):
  `GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 go build -trimpath -ldflags='-s -w' -o ../unremarkable/bin/tabloid-show-armv7 .`
- sha256 (shipped now — rebuilt 2026-12-09 with the final clock daemon, same command):
  `4f9d50103ac2a193095a1c424fb32801e5b82ff457b5f63e078567ce194ed110`
- sha256 (replaced, earlier builds): `b6af5b1dc16fd01fe3e6bda5817a66c073098a34f293e38cd1534e7ad7366f91`
  (after the Task 10 review) and `33c001c4fd1379f08a2b94f84da3362de94e2faf5f7fb4ed98a4502046cb71e2` (after the split)
- sha256 (replaced, from 2026-12-08): `0cd2898321fa2ae5ecec3fa8c6b88d1ba5fbe6370f9cb35323ac80f975b2b01e`

## 2026-12-09 — tabloid-mode (v2.0 item 4)

- `device/mode` → `bin/tabloid-mode-armv7`, sha256 `9bd134afda06627b…` (rev 2: transient units are re-created from saved systemd-run lines, not systemctl start) (cross-compiled
  GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0, -trimpath -ldflags='-s -w').
- Watcher unit: transient `tabloid-mode` (systemd-run at push, like the clock); it dies
  on reboot, so reboot still returns to the stock UI and the gesture returns with the
  next push. Gated by `[tablet] mode_switch` (default false).
