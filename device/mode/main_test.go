package main

import (
	"encoding/binary"
	"os"
	"path/filepath"
	"strings"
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
	g.step(ev(evAbs, absMtTrackingID, 7))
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
	g.step(ev(evAbs, absMtTrackingID, 7))
	g.step(ev(evAbs, absMtPositionX, 500))
	g.step(ev(evAbs, absMtPositionY, 300))
	now = now.Add(700 * time.Millisecond)
	if g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("0.7 s must not fire")
	}
	g.step(ev(evAbs, absMtTrackingID, -1))
	now = now.Add(5 * time.Second)
	if g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("a released touch must never fire")
	}
}

func TestMovementCancels(t *testing.T) {
	now := time.Unix(1000, 0)
	g := newGesture(1.5, 250)
	g.now = func() time.Time { return now }
	g.step(ev(evAbs, absMtTrackingID, 7))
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
	g.step(ev(evAbs, absMtTrackingID, 7))
	g.step(ev(evAbs, absMtPositionX, 500))
	g.step(ev(evAbs, absMtPositionY, 300))
	g.step(ev(evAbs, absMtTrackingID, 7)) // second finger
	now = now.Add(1600 * time.Millisecond)
	if g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("two fingers must not fire")
	}
}

func TestSecondContactCancels(t *testing.T) {
	now := time.Unix(1000, 0)
	g := newGesture(1.5, 250)
	g.now = func() time.Time { return now }
	g.step(ev(evAbs, absMtTrackingID, 7))
	g.step(ev(evAbs, absMtPositionX, 500))
	g.step(ev(evAbs, absMtPositionY, 300))
	now = now.Add(1600 * time.Millisecond)
	fired1 := g.step(ev(evSyn, synReport, 0))
	if !fired1 {
		t.Fatal("single-finger hold must fire")
	}
	// A second finger lands: the pending hold is cancelled and must not fire.
	g.cancel()
	g.started = false
	g.step(ev(evAbs, absMtTrackingID, 7))
	g.step(ev(evAbs, absMtTrackingID, 9)) // second contact
	g.step(ev(evAbs, absMtPositionX, 505))
	g.step(ev(evAbs, absMtPositionY, 305))
	now = now.Add(1600 * time.Millisecond)
	if g.step(ev(evSyn, synReport, 0)) {
		t.Fatal("two-finger touch must not fire")
	}
}

type recRunner struct {
	cmds    []string
	outputs map[string]string // command -> canned output
}

func (r *recRunner) run(cmd string) error {
	_, _ = r.output(cmd)
	return nil
}

func (r *recRunner) output(cmd string) (string, error) {
	r.cmds = append(r.cmds, cmd)
	if out, ok := r.outputs[cmd]; ok {
		return out, nil
	}
	return "", nil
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

func TestApplyNotesSavesUnitsThenStops(t *testing.T) {
	r := &recRunner{outputs: map[string]string{
		"systemctl show -p ExecStart --value tabloid-clock":
			"{ path=/home/root/tabloid/tabloid-clock ; argv[]=/home/root/tabloid/tabloid-clock;-dir;/home/root/tabloid ; ignore_errors=no ; start_time=[Wed 2026-12-09 13:00:00 UTC] }\n",
		"systemctl show -p ExecStart --value tabloid-sleep":
			"{ path=/bin/sh ; argv[]=/bin/sh;/home/root/tabloid/sleep-loop.sh;30;180 ; ignore_errors=no ; start_time=[Wed 2026-12-09 13:00:00 UTC] }\n",
	}}
	dir := t.TempDir()
	if err := apply(r, "notes", dir); err != nil {
		t.Fatalf("apply(notes): %v", err)
	}
	saved, err := os.ReadFile(filepath.Join(dir, "mode-units"))
	if err != nil {
		t.Fatalf("mode-units not saved: %v", err)
	}
	want := "systemd-run --unit=tabloid-clock --collect /home/root/tabloid/tabloid-clock -dir /home/root/tabloid\n" +
		"systemd-run --unit=tabloid-sleep --collect /bin/sh /home/root/tabloid/sleep-loop.sh 30 180\n"
	if string(saved) != want {
		t.Fatalf("saved lines = %q, want %q", saved, want)
	}
	joined := strings.Join(r.cmds, "\n")
	for _, must := range []string{
		"systemctl stop tabloid-clock tabloid-sleep",
		"systemctl start xochitl",
		"echo notes > '" + dir + "/mode'",
	} {
		if !strings.Contains(joined, must) {
			t.Fatalf("apply(notes) missing %q in:\n%s", must, joined)
		}
	}
}

func TestUnitStartLineParsesExecStart(t *testing.T) {
	r := &recRunner{outputs: map[string]string{
		"systemctl show -p ExecStart --value tabloid-clock":
			"{ path=/bin/sh ; argv[]=/bin/sh;/home/root/tabloid/sleep-loop.sh;30;180 ; ignore_errors=no ; }\n",
	}}
	got := unitStartLine(r, "tabloid-clock")
	want := "systemd-run --unit=tabloid-clock --collect /bin/sh /home/root/tabloid/sleep-loop.sh 30 180"
	if got != want {
		t.Fatalf("unitStartLine = %q, want %q", got, want)
	}
	if got := unitStartLine(&recRunner{}, "tabloid-clock"); got != "" {
		t.Fatalf("unloaded unit line = %q, want empty", got)
	}
}

func TestApplyDashboardRerunsSavedUnitLines(t *testing.T) {
	dir := t.TempDir()
	saved := "systemd-run --unit=tabloid-clock --collect /home/root/tabloid/tabloid-clock -dir /home/root/tabloid\n" +
		"systemd-run --unit=tabloid-sleep --collect /bin/sh /home/root/tabloid/sleep-loop.sh 30 180\n"
	if err := os.WriteFile(filepath.Join(dir, "mode-units"), []byte(saved), 0o644); err != nil {
		t.Fatal(err)
	}
	r := &recRunner{}
	if err := apply(r, "dashboard", dir); err != nil {
		t.Fatalf("apply(dashboard): %v", err)
	}
	joined := strings.Join(r.cmds, "\n")
	for _, must := range []string{
		"systemctl stop xochitl",
		"'" + dir + "/tabloid-show' '" + dir + "/dashboard.png'",
		"systemd-run --unit=tabloid-clock --collect /home/root/tabloid/tabloid-clock -dir /home/root/tabloid",
		"systemd-run --unit=tabloid-sleep --collect /bin/sh /home/root/tabloid/sleep-loop.sh 30 180",
		"echo dashboard > '" + dir + "/mode'",
	} {
		if !strings.Contains(joined, must) {
			t.Fatalf("apply(dashboard) missing %q in:\n%s", must, joined)
		}
	}
	if strings.Contains(joined, "systemctl start tabloid-clock") {
		t.Fatal("must not use systemctl start for transient units (they are forgotten once stopped)")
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
