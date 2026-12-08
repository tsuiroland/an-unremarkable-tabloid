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