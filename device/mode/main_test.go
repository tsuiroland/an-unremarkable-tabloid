package main

import (
	"encoding/binary"
	"testing"
	"time"
)

func ev(t uint16, c uint16, v int32) evdevEvent { return evdevEvent{Type: t, Code: c, Value: v} }

func enc(e evdevEvent) []byte {
	b := make([]byte, 16)
	binary.LittleEndian.PutUint16(b[8:10], e.Type)
	binary.LittleEndian.PutUint16(b[10:12], e.Code)
	binary.LittleEndian.PutUint32(b[12:16], uint32(e.Value))
	return b
}

func TestDecodeEventRejectsShortRead(t *testing.T) {
	if _, ok := decodeEvent([]byte{0, 0, 0}); ok {
		t.Fatal("a 3-byte fragment must not decode")
	}
	e, ok := decodeEvent(enc(ev(evKey, btnTouch, 1)))
	if !ok || e.Type != evKey || e.Code != btnTouch || e.Value != 1 {
		t.Fatalf("round trip broken: %+v ok=%v", e, ok)
	}
}

func TestEventDeviceFindsHandlerByName(t *testing.T) {
	listing := `I: Bus=0018 Vendor=056a Product=00e6
N: Name="Wacom I2C Digitizer"
H: Handlers=kbd event0
I: Bus=0019
N: Name="gpio-keys"
H: Handlers=kbd event1
N: Name="cyttsp5_mt"
H: Handlers=event2
`
	if got := eventDeviceFrom(listing, "cyttsp5"); got != "/dev/input/event2" {
		t.Fatalf("touch device = %q, want event2", got)
	}
	if got := eventDeviceFrom(listing, "Wacom"); got != "/dev/input/event0" {
		t.Fatalf("pen device = %q, want event0", got)
	}
	if got := eventDeviceFrom(listing, "missing"); got != "" {
		t.Fatalf("missing device = %q, want empty", got)
	}
}

func TestHoldStillFires(t *testing.T) {
	now := time.Unix(1000, 0)
	g := newGesture(1.5, 250)
	g.now = func() time.Time { return now }

	// Down at origin, one position report each axis, then SYN frames.
	g.step(ev(evKey, btnTouch, 1))
	g.step(ev(evAbs, absMtPositionX, 500))
	g.step(ev(evAbs, absMtPositionY, 300))
	if g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("must not fire before the hold elapses")
	}
	now = now.Add(1600 * time.Millisecond)
	if !g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("a 1.6 s still hold must fire")
	}
	// The same touch never fires twice.
	if g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("must fire exactly once per touch")
	}
}

func TestShortTouchDoesNotFire(t *testing.T) {
	now := time.Unix(1000, 0)
	g := newGesture(1.5, 250)
	g.now = func() time.Time { return now }
	g.step(ev(evKey, btnTouch, 1))
	g.step(ev(evAbs, absMtPositionX, 500))
	g.step(ev(evAbs, absMtPositionY, 300))
	now = now.Add(700 * time.Millisecond)
	if g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("0.7 s must not fire")
	}
	g.step(ev(evKey, btnTouch, 0))
	now = now.Add(5 * time.Second)
	if g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("a released touch must never fire")
	}
}

func TestMovementCancels(t *testing.T) {
	now := time.Unix(1000, 0)
	g := newGesture(1.5, 250)
	g.now = func() time.Time { return now }
	g.step(ev(evKey, btnTouch, 1))
	g.step(ev(evAbs, absMtPositionX, 500))
	g.step(ev(evAbs, absMtPositionY, 300))
	// Slide 400 counts along X: way past the 250 budget.
	g.step(ev(evAbs, absMtPositionX, 900))
	now = now.Add(1600 * time.Millisecond)
	if g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("a moved finger must not fire")
	}
}

func TestSecondFingerCancels(t *testing.T) {
	now := time.Unix(1000, 0)
	g := newGesture(1.5, 250)
	g.now = func() time.Time { return now }
	g.step(ev(evKey, btnTouch, 1))
	g.step(ev(evAbs, absMtPositionX, 500))
	g.step(ev(evAbs, absMtPositionY, 300))
	g.step(ev(evKey, btnTouch, 1)) // second finger
	now = now.Add(1600 * time.Millisecond)
	if g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("two fingers must not fire")
	}
}

func TestPenProximityCancels(t *testing.T) {
	now := time.Unix(1000, 0)
	g := newGesture(1.5, 250)
	g.now = func() time.Time { return now }
	g.step(ev(evKey, btnTouch, 1))
	g.step(ev(evKey, btnToolPen, 1)) // the pen is near: the user is writing
	g.step(ev(evAbs, absMtPositionX, 500))
	g.step(ev(evAbs, absMtPositionY, 300))
	now = now.Add(1600 * time.Millisecond)
	if g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("a pending gesture with the pen near must not fire")
	}
	// Pen away again: a NEW touch can fire.
	g.step(ev(evKey, btnTouch, 0))
	g.step(ev(evKey, btnToolPen, 0))
	g.step(ev(evKey, btnTouch, 1))
	g.step(ev(evAbs, absMtPositionX, 500))
	g.step(ev(evAbs, absMtPositionY, 300))
	now = now.Add(1600 * time.Millisecond)
	if !g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("a clean touch after the pen left must fire")
	}
}

type recRunner struct {
	cmds []string
	fail string
}

func (r *recRunner) run(cmd string) error {
	r.cmds = append(r.cmds, cmd)
	if r.fail != "" && len(r.cmds) == 1 && cmd == r.fail {
		return errFake
	}
	return nil
}

var errFake = &fakeErr{}

type fakeErr struct{}

func (*fakeErr) Error() string { return "fake failure" }

func TestDecide(t *testing.T) {
	if decide(true) != "dashboard" {
		t.Fatal("xochitl active means the dashboard should come up")
	}
	if decide(false) != "notes" {
		t.Fatal("xochitl stopped means notes should come up")
	}
}

func TestApplyNotesStopsUnitsStartsXochitl(t *testing.T) {
	r := &recRunner{}
	if err := apply(r, "notes", "/home/root/tabloid"); err != nil {
		t.Fatalf("apply(notes): %v", err)
	}
	want := []string{
		"systemctl stop tabloid-clock tabloid-sleep",
		"systemctl start xochitl",
		"echo notes > '/home/root/tabloid/mode'",
	}
	if len(r.cmds) != len(want) {
		t.Fatalf("commands = %v, want %v", r.cmds, want)
	}
	for i, w := range want {
		if r.cmds[i] != w {
			t.Fatalf("cmd %d = %q, want %q", i, r.cmds[i], w)
		}
	}
}

func TestApplyDashboardRedrawsThenStartsUnits(t *testing.T) {
	r := &recRunner{}
	if err := apply(r, "dashboard", "/home/root/tabloid"); err != nil {
		t.Fatalf("apply(dashboard): %v", err)
	}
	want := []string{
		"systemctl stop xochitl",
		"'/home/root/tabloid/tabloid-show' '/home/root/tabloid/dashboard.png'",
		"systemctl start tabloid-clock tabloid-sleep",
		"echo dashboard > '/home/root/tabloid/mode'",
	}
	if len(r.cmds) != len(want) {
		t.Fatalf("commands = %v, want %v", r.cmds, want)
	}
	for i, w := range want {
		if r.cmds[i] != w {
			t.Fatalf("cmd %d = %q, want %q", i, r.cmds[i], w)
		}
	}
}

func TestApplyRefusesInvalidAction(t *testing.T) {
	r := &recRunner{}
	if err := apply(r, "reboot-everything", "/home/root/tabloid"); err == nil {
		t.Fatal("an unknown action must be refused, not guessed")
	}
	if len(r.cmds) != 0 {
		t.Fatalf("unknown action ran commands: %v", r.cmds)
	}
}
