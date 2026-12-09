package main

import (
	"image"
	"image/png"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func write(path, body string) {
	if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
		panic(err)
	}
}

func TestDecodeEvent(t *testing.T) {
	// 16 bytes: timeval (2 x int32), type u16, code u16, value i32, little endian.
	b := []byte{
		0x60, 0xe3, 0x16, 0x00, // tv_sec
		0x00, 0x00, 0x00, 0x00, // tv_usec
		0x01, 0x00, // type = EV_KEY
		0x74, 0x00, // code = 116 = KEY_POWER
		0x01, 0x00, 0x00, 0x00, // value = 1 (press)
	}
	ev, ok := decodeEvent(b)
	if !ok {
		t.Fatal("a full event must decode")
	}
	if ev.Type != 1 || ev.Code != 116 || ev.Value != 1 {
		t.Fatalf("decoded %+v, want type 1 code 116 value 1", ev)
	}
	if _, ok := decodeEvent(b[:15]); ok {
		t.Fatal("a short buffer must not decode")
	}
	if _, ok := decodeEvent(append(b, 0)); ok {
		t.Fatal("a long buffer must not decode")
	}
}

func TestShouldSleep(t *testing.T) {
	press := evdevEvent{Type: 1, Code: 116, Value: 1}
	release := evdevEvent{Type: 1, Code: 116, Value: 0}
	capture102 := evdevEvent{Type: 1, Code: 102, Value: 1} // what the firmware really sends
	capture106 := evdevEvent{Type: 1, Code: 106, Value: 1}
	rel := evdevEvent{Type: 2, Code: 116, Value: 1} // EV_REL
	for _, c := range []struct {
		ev   evdevEvent
		want bool
	}{{press, true}, {release, false}, {capture102, true}, {capture106, true}, {rel, false}} {
		if got := shouldSleep(c.ev); got != c.want {
			t.Errorf("shouldSleep(%+v) = %v, want %v", c.ev, got, c.want)
		}
	}
}

func TestPowerKeyDevice(t *testing.T) {
	dir := t.TempDir()
	proc := filepath.Join(dir, "input_devices")
	write(proc, `
I: Bus=0019 Vendor=0001 Product=0001 Version=0100
N: Name="gpio-keys"
P: Phys=gpio-keys/input0
S: Sysfs=/devices/soc0/gpio-keys/input/input1
U: Uniq=
H: Handlers=kbd event1
B: PROP=0
B: EV=3
B: KEY=8000 100640 0 0 0

I: Bus=0018 Vendor=2d1f Product=0025 Version=0736
N: Name="Wacom I2C Digitizer"
H: Handlers=event0
`)
	if got := powerKeyDevice(proc); got != "/dev/input/event1" {
		t.Fatalf("powerKeyDevice = %q, want /dev/input/event1", got)
	}
	if got := powerKeyDevice(filepath.Join(dir, "missing")); got != "" {
		t.Fatalf("missing file must give \"\", got %q", got)
	}
	write(proc, "N: Name=\"nothing here\"\nH: Handlers=event0\n")
	if got := powerKeyDevice(proc); got != "" {
		t.Fatalf("no gpio-keys must give \"\", got %q", got)
	}
}

func TestReloadSetsPowerButtonFlag(t *testing.T) {
	dir := t.TempDir()
	af, err := os.Create(filepath.Join(dir, "clock-glyphs.png"))
	if err != nil {
		t.Fatal(err)
	}
	png.Encode(af, image.NewGray(image.Rect(0, 0, 44, 6)))
	af.Close()
	p := filepath.Join(dir, "clock.json")
	write(p, `{"x":1,"y":2,"w":6,"h":20,"size":6,"cw":4,"ch":6,"waveform":"A2","power_button_sleep":true}`)
	d := &daemon{dir: dir}
	d.reload()
	if !d.power.Load() {
		t.Fatal("power_button_sleep not carried into the daemon")
	}
	write(p, `{"x":1,"y":2,"w":6,"h":20,"size":6,"cw":4,"ch":6,"waveform":"A2","power_button_sleep":false}`)
	t2 := time.Now().Add(2 * time.Second)
	os.Chtimes(p, t2, t2)
	d.reload()
	if d.power.Load() {
		t.Fatal("power_button_sleep=false must turn the watcher off")
	}
}
