package main

import (
	"encoding/binary"
	"fmt"
	"io"
	"os"
	"os/exec"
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

// shouldSleep is true for a short press (value 1) of the power key: the stock
// handler (xochitl) is stopped while the dashboard is up, so without us the
// button would do nothing at all.
func shouldSleep(ev evdevEvent) bool {
	return ev.Type == evKey && ev.Code == keyPower && ev.Value == 1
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
func watchPowerKey(path string, enabled *atomic.Bool, dir string, logf func(string, ...any)) {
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
		logf("power button pressed: suspending, handing the tablet to the sleep loop")
		script := fmt.Sprintf("sleep 1; echo mem > /sys/power/state; rm -f %s/hold; systemctl stop tabloid-clock; true", dir)
		if err := exec.Command("/bin/sh", "-c", script).Start(); err != nil {
			logf("power key: suspend script failed: %v", err)
		}
		return
	}
}
