package main

import (
	"image"
	"image/color"
	"os"
	"path/filepath"
	"testing"

	"tabloid-show/epdc"
)

func TestStatusLayout(t *testing.T) {
	// atlas order: a0 s1 l2 e3 p4 w5 k6 n7 u8 b9 t10 r11 y12 ·13 %14 space15 016-9?...
	// IndexRune finds the first occurrence.
	got := statusLayout("awake")
	want := []int{0, 5, 0, 6, 3}
	if len(got) != len(want) {
		t.Fatalf("statusLayout(\"awake\") = %v, want %v", got, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Fatalf("statusLayout(\"awake\") = %v, want %v", got, want)
		}
	}
	if statusLayout("?")[0] != -1 {
		t.Fatal("unknown char must map to -1 (blank cell)")
	}
}

// atlasWithInkCell builds an atlas whose cells are adv[] wide and paints cell
// `ink` black, everything else white.
func atlasWithInkCell(adv []int, ch, ink int) *image.Gray {
	total := 0
	for _, a := range adv {
		total += a
	}
	atlas := image.NewGray(image.Rect(0, 0, total, ch))
	for y := 0; y < ch; y++ {
		for x := 0; x < total; x++ {
			atlas.SetGray(x, y, color.Gray{255})
		}
	}
	cum := 0
	for i, a := range adv {
		if i == ink {
			for y := 0; y < ch; y++ {
				for x := cum; x < cum+a; x++ {
					atlas.SetGray(x, y, color.Gray{0})
				}
			}
		}
		cum += a
	}
	return atlas
}

func TestBlitWordUniformAnchoredBottom(t *testing.T) {
	adv := []int{4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4}
	atlas := atlasWithInkCell(adv, 6, 0) // 'a' — first atlas cell
	rect := epdc.Rect{Top: 0, Left: 0, Width: 6, Height: 28}
	out := blit(rect, 4, 6, "awake", atlas, epdc.WaveGC16, statusLayout, statusCellsLayout)
	// The two 'a's are word positions 0 and 2: the lowest band and the third.
	for y := 0; y < 28; y++ {
		wantBlack := y >= 24 || (y >= 16 && y < 20)
		for x := 0; x < 6; x++ {
			if got := out.GrayAt(x, y).Y < 128; got != wantBlack {
				t.Fatalf("ink at (%d,%d) = %v, want %v", x, y, got, wantBlack)
			}
		}
	}
}

func TestBlitSnapsGreyToPageGrid(t *testing.T) {
	// Cell 0 grey 58 (off-grid), cell 1 grey 85 (on-grid): "sl" puts cell 0 in
	// the lowest band and cell 1 above it.
	adv := []int{4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4}
	atlas := atlasWithInkCell(adv, 6, 0)
	for y := 0; y < 6; y++ {
		for x := 4; x < 8; x++ {
			atlas.SetGray(x, y, color.Gray{58})
		}
		for x := 8; x < 12; x++ {
			atlas.SetGray(x, y, color.Gray{85})
		}
	}
	rect := epdc.Rect{Top: 0, Left: 0, Width: 6, Height: 8}
	out := blit(rect, 4, 6, "sl", atlas, epdc.WaveGC16, statusLayout, statusCellsLayout)
	if got := out.GrayAt(0, 7).Y; got != 51 {
		t.Fatalf("grey 58 snapped to %d, want 51", got)
	}
	if got := out.GrayAt(0, 0).Y; got != 85 {
		t.Fatalf("grey 85 kept as %d, want 85", got)
	}
}

func TestReadPowerFrom(t *testing.T) {
	dir := t.TempDir()
	// no capacity -> nothing found
	if lvl, ch, ok := readPowerFrom(dir); ok {
		t.Fatalf("empty supply dir read as %d %v", lvl, ch)
	}
	batt := filepath.Join(dir, "bq27441-0")
	os.MkdirAll(batt, 0o755)
	os.WriteFile(filepath.Join(batt, "capacity"), []byte("87\n"), 0o644)
	os.WriteFile(filepath.Join(batt, "status"), []byte("Charging\n"), 0o644)
	if lvl, ch, ok := readPowerFrom(dir); !ok || lvl != 87 || !ch {
		t.Fatalf("charging read = %d %v %v, want 87 charging ok", lvl, ch, ok)
	}
	os.WriteFile(filepath.Join(batt, "status"), []byte("Discharging\n"), 0o644)
	if lvl, ch, ok := readPowerFrom(dir); !ok || lvl != 87 || ch {
		t.Fatalf("discharging read = %d %v %v, want 87 on battery ok", lvl, ch, ok)
	}
	// Full counts as charging (mains)
	os.WriteFile(filepath.Join(batt, "status"), []byte("Full\n"), 0o644)
	if _, ch, ok := readPowerFrom(dir); !ok || !ch {
		t.Fatal("Full should read as charging")
	}
}

func TestPowerWordComposition(t *testing.T) {
	d := &daemon{powerSupplyDir: ""} // unreachable; the direct writer is tested separately
	if _, _, ok := readPowerFrom(""); ok {
		t.Fatal("unreadable dir must fail closed")
	}
	_ = d
	tmp := t.TempDir()
	batt := filepath.Join(tmp, "bq27441-0")
	os.MkdirAll(batt, 0o755)
	os.WriteFile(filepath.Join(batt, "capacity"), []byte("42\n"), 0o644)
	os.WriteFile(filepath.Join(batt, "status"), []byte("Discharging\n"), 0o644)
	d2 := &daemon{powerSupplyDir: tmp}
	if w := d2.powerWord(); w != "battery · 42%" {
		t.Fatalf("powerWord = %q, want %q", w, "battery · 42%")
	}
	os.WriteFile(filepath.Join(batt, "status"), []byte("Charging\n"), 0o644)
	if w := d2.powerWord(); w != "usb · 42%" {
		t.Fatalf("powerWord = %q, want %q", w, "usb · 42%")
	}
}
