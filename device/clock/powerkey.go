package main

import (
	"encoding/binary"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync/atomic"
)

const (
	evKey    = 0x01 // EV_KEY
	keyPower = 116  // KEY_POWER
)

type evdevEvent struct {
	Type, Code uint16
	Value      int32
}

// decodeEvent parses one struct input_event. On the 32-bit ARM kernel it is 16
// bytes: a timeval of two int32, then type uint16, code uint16, value int32.
func decodeEvent(b []byte) (evdevEvent, bool) {
	if len(b) != 16 {
		return evdevEvent{}, false
	}
	return evdevEvent{
		Type:  binary.LittleEndian.Uint16(b[8:10]),
		Code:  binary.LittleEndian.Uint16(b[10:12]),
		Value: int32(binary.LittleEndian.Uint32(b[12:16])),
	}, true
}

// shouldSleep is true for any press (value 1) of a key on the gpio-keys device.
// The stock handler (xochitl) is stopped while the dashboard is up, so without
// us the button would do nothing at all. The capture of a real press (2026-12-09)
// showed codes 102 and 106 from the short and the long press — not KEY_POWER (116)
// — so we react to whatever the firmware sends instead of guessing a code.
func shouldSleep(ev evdevEvent) bool {
	return ev.Type == evKey && ev.Value == 1
}

// powerKeyDevice returns the /dev/input/eventN of the gpio-keys device from the
// kernel's input-device listing, or "" when there is none.
func powerKeyDevice(procPath string) string {
	data, err := os.ReadFile(procPath)
	if err != nil {
		return ""
	}
	name := ""
	for _, line := range strings.Split(string(data), "\n") {
		line = strings.TrimSpace(line)
		switch {
		case strings.HasPrefix(line, "N: Name="):
			name = strings.Trim(strings.TrimPrefix(line, "N: Name="), "\"")
		case strings.HasPrefix(line, "H: Handlers=") && name == "gpio-keys":
			for _, f := range strings.Fields(strings.TrimPrefix(line, "H: Handlers=")) {
				if strings.HasPrefix(f, "event") {
					return "/dev/input/" + f
				}
			}
		}
	}
	return ""
}

// watchPowerKey suspends the tablet on a short press of the power button while
// the dashboard is up, and hands it back to the sleep loop: a second later the
// kernel suspends, then the hold file goes and this unit stops. Waking is the
// button again (the same hardware path stock uses); the tablet then sleeps
// between the :00/:30 windows like it does on battery, and the next push brings
// the dashboard and this daemon back. The script runs after the suspend request
// (not before) so systemd cannot kill it with this unit on the way down.
func listDir(dir string) []string {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil
	}
	names := make([]string, 0, len(entries))
	for _, e := range entries {
		names = append(names, e.Name())
	}
	return names
}

func readTrimmed(path string) string {
	data, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(data))
}

func watchPowerKey(path string, enabled *atomic.Bool, dir string, logf func(string, ...any)) {
	// Make sure the button can also WAKE the tablet: without the input device
	// registered as a wakeup source, a button suspend could only be ended by
	// the RTC alarm.
	for _, entry := range listDir("/sys/class/input") {
		if readTrimmed(filepath.Join("/sys/class/input", entry, "name")) == "gpio-keys" {
			w := filepath.Join("/sys/class/input", entry, "power", "wakeup")
			if err := os.WriteFile(w, []byte("enabled"), 0o644); err != nil {
				logf("power key: cannot enable wakeup (%v): %v", w, err)
			} else {
				logf("power key: %s registered as a wakeup source", entry)
			}
		}
	}
	f, err := os.Open(path)
	if err != nil {
		logf("power key: cannot open %s: %v", path, err)
		return
	}
	defer f.Close()
	buf := make([]byte, 16)
	for {
		if _, err := io.ReadFull(f, buf); err != nil {
			logf("power key: read failed, watcher stopped: %v", err)
			return
		}
		ev, ok := decodeEvent(buf)
		if !ok || !shouldSleep(ev) || !enabled.Load() {
			continue
		}
		logf("power key: code %d pressed: suspending, handing the tablet to the sleep loop", ev.Code)
		script := fmt.Sprintf("sleep 1; echo mem > /sys/power/state; rm -f %s/hold; systemctl stop tabloid-clock; true", dir)
		if err := exec.Command("/bin/sh", "-c", script).Start(); err != nil {
			logf("power key: suspend script failed: %v", err)
		}
		return
	}
}
