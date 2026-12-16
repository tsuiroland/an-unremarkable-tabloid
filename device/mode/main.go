// Command tabloid-mode watches the touchscreen for the mode-switch gesture —
// a finger held down and still for at least holdSeconds — and toggles the
// tablet between dashboard mode (tabloid-clock + tabloid-sleep, xochitl
// stopped) and notes mode (the stock UI, xochitl running).
//
// The gesture uses the FINGER on purpose: the power button is taken (short
// press = sleep in dashboard mode, long press = hardware reset below the OS)
// and the rM1 pen has no button, while xochitl ignores finger input entirely —
// so the same gesture is safe in both modes and collides with nothing.
// The watcher cancels the pending toggle when the finger moves, when a second
// finger lands, when the touch ends before the hold elapses, or when the pen
// comes into proximity (the user is writing, not gesturing).
//
// It runs as a transient systemd unit started by the host after every push,
// so it survives the dashboard↔notes switch in both directions (it must stay
// alive to switch back) and dies on reboot — a reboot therefore always returns
// to the stock UI, and the gesture comes back with the next push. Nothing is
// written outside /home/root.
//
// For tests and host-side control it also accepts -toggle=notes|dashboard,
// which performs one switch immediately and exits.
package main

import (
	"encoding/binary"
	"flag"
	"fmt"
	"io"
	"log"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const (
	evSyn = 0x00
	evKey = 0x01
	evAbs = 0x03

	absMtPositionX = 0x35
	absMtPositionY = 0x36
	absMtTrackingID = 0x39

	btnTouch    = 0x14a // 330
	btnToolPen  = 0x140 // 320, Wacom proximity
	synReport   = 0x00
	synMtReport = 0x0e
)

type evdevEvent struct {
	Type, Code uint16
	Value      int32
}

// decodeEvent parses one struct input_event. On the 32-bit ARM kernel it is 16
// bytes: a timeval of two int32, then type uint16, code uint16, value int32.
// (Same layout the clock daemon decodes; kept local so each device binary is
// self-contained, as they are built and shipped separately.)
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

// eventDevice returns the /dev/input/eventN handling the named device from the
// kernel's input-device listing, or "" when there is none.
func eventDevice(procPath, want string) string {
	data, err := os.ReadFile(procPath)
	if err != nil {
		return ""
	}
	return eventDeviceFrom(string(data), want)
}

// eventDeviceFrom parses one /proc/bus/input/devices listing.
func eventDeviceFrom(listing, want string) string {
	name := ""
	for _, line := range strings.Split(listing, "\n") {
		line = strings.TrimSpace(line)
		switch {
		case strings.HasPrefix(line, "N: Name="):
			name = strings.Trim(strings.TrimPrefix(line, "N: Name="), "\"")
		case strings.HasPrefix(line, "H: Handlers=") && strings.Contains(name, want):
			for _, f := range strings.Fields(strings.TrimPrefix(line, "H: Handlers=")) {
				if strings.HasPrefix(f, "event") {
					return "/dev/input/" + f
				}
			}
		}
	}
	return ""
}

// gesture is the long-touch state machine. The cyttsp5 touch panel is a
// type-B multitouch device: contacts are tracked by ABS_MT_TRACKING_ID
// (>= 0 = down, -1 = lift) and it NEVER emits BTN_TOUCH. A hold fires
// holdSeconds after a single contact lands, unless the finger moved more
// than moveMax raw counts from where it landed. A second contact cancels.
// Positions set the origin on their first report after down.
type gesture struct {
	holdSeconds float64
	moveMax     float64
	now         func() time.Time

	started  bool      // a finger is down and we are timing it
	originX  float64   // first reported position per axis
	originY  float64
	haveX    bool      // X origin seen since down
	haveY    bool      // Y origin seen since down
	haveOrg  bool      // both origins seen: movement checks active
	downAt   time.Time // tracking-id down time
	armed    bool      // hold elapsed: the toggle should fire once
	fired    bool      // already fired for this touch
	contacts int       // concurrent contacts (tracking-id downs without lifts)
}

func newGesture(hold float64, moveMax float64) *gesture {
	return &gesture{holdSeconds: hold, moveMax: moveMax, now: time.Now}
}

// step consumes one event and reports whether the gesture completed.
func (g *gesture) step(ev evdevEvent) bool {
	switch {
	case ev.Type == evAbs && ev.Code == absMtTrackingID:
		if ev.Value >= 0 {
			g.contacts++
			if g.contacts > 1 {
				g.cancel() // a second finger: not a hold
				return false
			}
			g.started, g.haveOrg, g.downAt, g.armed, g.fired = true, false, g.now(), false, false
			return false
		}
		g.cancel() // finger lifted
		return false

	case ev.Type == evAbs && ev.Code == absMtPositionX:
		if !g.started || g.fired {
			return false
		}
		if !g.haveX {
			g.originX, g.haveX = float64(ev.Value), true
			g.haveOrg = g.haveX && g.haveY
			return false
		}
		return g.moved(float64(ev.Value)-g.originX, float64(ev.Value)-g.originY)

	case ev.Type == evAbs && ev.Code == absMtPositionY:
		if !g.started || g.fired {
			return false
		}
		if !g.haveY {
			g.originY, g.haveY = float64(ev.Value), true
			g.haveOrg = g.haveX && g.haveY
			return false
		}
		return g.moved(float64(ev.Value)-g.originX, float64(ev.Value)-g.originY)

	case ev.Type == evSyn && ev.Code == synReport:
		if g.started && !g.armed && !g.fired && g.haveOrg &&
			g.now().Sub(g.downAt).Seconds() >= g.holdSeconds {
			g.armed, g.fired = true, true
			return true
		}
		return false
	}
	return false
}

func (g *gesture) cancel() {
	g.started, g.haveOrg, g.armed, g.fired, g.contacts = false, false, false, false, 0
	g.haveX, g.haveY = false, false
}

// moved cancels the pending hold when the finger travelled beyond the budget.
func (g *gesture) moved(dx, dy float64) bool {
	if dx*dx+dy*dy > g.moveMax*g.moveMax {
		g.started, g.armed = false, false // moved: not a hold, wait for release
	}
	return false
}

// runner abstracts the shell so tests can record commands instead of running
// them on a real tablet.
type runner interface {
	run(cmd string) error
	output(cmd string) (string, error)
}

type shellRunner struct{}

func (shellRunner) run(cmd string) error {
	_, err := shellRunner{}.output(cmd)
	return err
}

func (shellRunner) output(cmd string) (string, error) {
	out, err := exec.Command("/bin/sh", "-c", cmd).CombinedOutput()
	if err != nil {
		log.Printf("mode: %q failed: %v: %s", cmd, err, strings.TrimSpace(string(out)))
	}
	return string(out), err
}

// active reports a systemctl is-active answer ("active" or anything else).
func active(r runner, unit string) bool {
	_, err := r.output(fmt.Sprintf("systemctl is-active --quiet %s", unit))
	return err == nil
}

// unitStartLine rebuilds the systemd-run command that re-creates a transient
// unit with its current arguments, from the unit's ExecStart line. systemd
// forgets a transient unit the moment it is stopped, so the notes switch must
// save these lines and the dashboard switch must re-run them. Returns ""
// when the unit is not loaded.
func unitStartLine(r runner, unit string) string {
	out, _ := r.output("systemctl show -p ExecStart --value " + unit)
	i := strings.Index(out, "argv[]=")
	if i < 0 {
		return ""
	}
	rest := out[i+len("argv[]="):]
	if j := strings.Index(rest, " ;"); j >= 0 {
		rest = rest[:j]
	}
	argv := strings.Split(strings.TrimSpace(rest), ";")
	if len(argv) == 0 || argv[0] == "" {
		return ""
	}
	return "systemd-run --unit=" + unit + " --collect " + strings.Join(argv, " ")
}

// decide returns the action for the current unit states: bring the dashboard
// up when xochitl owns the screen (stock or notes mode), otherwise hand the
// screen back to xochitl.
func decide(xochitlActive bool) string {
	if xochitlActive {
		return "dashboard"
	}
	return "notes"
}

// apply performs one switch and records the resulting mode in the marker file
// the host reads to skip scheduled pushes while the user is in notes mode.
// The units started with systemd-run after the last push still exist here;
// after a reboot neither the units nor this watcher exist, so this path can
// only run while the host pushed at least once since boot.
func apply(r runner, action, dir string) error {
	if action != "dashboard" && action != "notes" {
		return fmt.Errorf("unknown action %q", action)
	}
	d := strings.ReplaceAll(dir, "'", `''`)
	if action == "dashboard" {
		if err := r.run("systemctl stop xochitl"); err != nil {
			return err
		}
		// Redraw the last pushed page before the clock starts ticking on top
		// of it. tabloid-show does a full-screen (GC16) update.
		if err := r.run(fmt.Sprintf("'%s/tabloid-show' '%s/dashboard.png'", d, d)); err != nil {
			return err
		}
		// Re-create the transient units from the lines the notes switch saved:
		// a stopped transient unit is forgotten by systemd, so a plain
		// `systemctl start` would fail with "Unit ... not found".
		saved, err := os.ReadFile(filepath.Join(dir, "mode-units"))
		if err != nil {
			log.Printf("mode: no saved unit lines (%v); the next push restores the units", err)
		}
		for _, line := range strings.Split(string(saved), "\n") {
			if line = strings.TrimSpace(line); line != "" {
				if err := r.run(line); err != nil {
					return err
				}
			}
		}
		return r.run(fmt.Sprintf("echo dashboard > '%s/mode'", d))
	}
	// notes: save how the units were started (their ExecStart argv), then stop
	// them. Without this the dashboard switch could not bring them back.
	var saved strings.Builder
	for _, unit := range []string{"tabloid-clock", "tabloid-sleep"} {
		if line := unitStartLine(r, unit); line != "" {
			saved.WriteString(line + "\n")
		}
	}
	if err := r.run("systemctl stop tabloid-clock tabloid-sleep"); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(dir, "mode-units"), []byte(saved.String()), 0o644); err != nil {
		log.Printf("mode: cannot save unit lines: %v (the next push restores the units)", err)
	}
	if err := r.run("systemctl start xochitl"); err != nil {
		return err
	}
	return r.run(fmt.Sprintf("echo notes > '%s/mode'", d))
}

func main() {
	dir := flag.String("dir", "/home/root/tabloid", "state directory")
	hold := flag.Float64("hold", 1.5, "seconds a still finger must be held")
	moveMax := flag.Float64("move", 250, "movement budget in raw counts")
	toggle := flag.String("toggle", "", "perform one switch (notes|dashboard) and exit")
	keyHold := flag.Float64("key-hold", 5.0, "seconds the middle button must be held to toggle")
	flag.Parse()

	r := shellRunner{}
	if *toggle != "" {
		if *toggle != "notes" && *toggle != "dashboard" {
			log.Fatalf("mode: -toggle must be notes or dashboard, got %q", *toggle)
		}
		if err := apply(r, *toggle, *dir); err != nil {
			log.Fatalf("mode: %s switch failed: %v", *toggle, err)
		}
		log.Printf("mode: switched to %s", *toggle)
		return
	}

	touch := eventDevice("/proc/bus/input/devices", "cyttsp5")
	if touch == "" {
		log.Fatal("mode: no touchscreen (cyttsp5) in /proc/bus/input/devices")
	}
	tf, err := os.Open(touch)
	if err != nil {
		log.Fatalf("mode: cannot open %s: %v", touch, err)
	}
	defer tf.Close()
	// NO PEN WATCHER: the notes daemon owns the Wacom device, and two
	// concurrent readers split the event stream randomly — the guard then
	// misses BTN_TOOL_PEN releases (stuck penNear: finger gestures never
	// fire) while the notes daemon loses half its stroke samples. The rM1
	// hardware already guards us: the pen disables the capacitive touch
	// panel while in proximity, so a finger hold cannot happen mid-stroke.
	log.Printf("mode: watching %s, hold %.1fs (no pen guard: notes owns event0)", touch, *hold)

	g := newGesture(*hold, *moveMax)
	events := make(chan evdevEvent, 32)
	go readEvents(tf, events, "touch")

	doToggle := func(source string) {
		if busyPending(*dir) {
			log.Printf("mode: push in progress (busy marker); toggle deferred")
			return
		}
		action := decide(active(r, "xochitl"))
		log.Printf("mode: %s accepted -> %s", source, action)
		if err := apply(r, action, *dir); err != nil {
			log.Printf("mode: %s switch failed: %v", action, err)
		} else {
			log.Printf("mode: switched to %s", action)
		}
	}

	keys := eventDevice("/proc/bus/input/devices", "gpio-keys")
	keyEvents := make(chan evdevEvent, 16)
	if keys != "" {
		if kf, err := os.Open(keys); err == nil {
			defer kf.Close()
			go readEvents(kf, keyEvents, "keys")
		}
	}
	k := &keyHoldToggler{held: *keyHold, now: time.Now}
	keysTicker := time.NewTicker(200 * time.Millisecond)
	defer keysTicker.Stop()

	for {
		select {
		case ev, ok := <-events:
			if !ok {
				return
			}
			if g.step(ev) {
				doToggle("touch gesture")
			}
		case kev := <-keyEvents:
			if k.step(kev) == "fire" {
				doToggle("button hold")
			}
		case <-keysTicker.C:
			if k.due() == "fire" {
				doToggle("button hold")
			}
		}
	}
}

// keyHoldToggler fires a toggle once after the middle button (the home key
// on gpio-keys, code 102) has been held keyHold seconds — the user's chosen
// switch. It exists because in stock-notes mode xochitl reads the touch
// panel too: two readers split the event stream and the touch gesture
// starves, so the physical button is the reliable way back. KEY_POWER stays
// with the kernel; the side buttons are left alone.
type keyHoldToggler struct {
	held   float64
	now    func() time.Time
	downAt time.Time
	down   bool
	code   uint16
}

// keyMiddleButton is KEY_HOME, the round button at the bottom bezel centre.
const keyMiddleButton = 102

func (k *keyHoldToggler) step(ev evdevEvent) string {
	if ev.Type != evKey || ev.Code != keyMiddleButton {
		return ""
	}
	if ev.Value == 1 && !k.down {
		k.down, k.code, k.downAt = true, ev.Code, k.now()
		return ""
	}
	if ev.Value == 0 && k.down && ev.Code == k.code {
		k.down = false
		return ""
	}
	return ""
}

func (k *keyHoldToggler) due() string {
	if k.down && k.now().Sub(k.downAt).Seconds() >= k.held {
		k.down = false // one switch per press; another press toggles again
		return "fire"
	}
	return ""
}

// readEvents pumps decoded events from one input device into ch, logging and
// stopping the pump on a read error (the watcher keeps working on the other
// device; a dead touchscreen ends the gesture feature by design).
func readEvents(f *os.File, ch chan<- evdevEvent, label string) {
	buf := make([]byte, 16)
	for {
		if _, err := io.ReadFull(f, buf); err != nil {
			log.Printf("mode: %s read failed, pump stopped: %v", label, err)
			close(ch)
			return
		}
		if ev, ok := decodeEvent(buf); ok {
			ch <- ev
		}
	}
}

func busyPending(dir string) bool {
	_, err := os.Stat(filepath.Join(dir, "busy"))
	return err == nil
}
