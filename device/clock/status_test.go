package main

import (
	"image"
	"image/color"
	"testing"

	"tabloid-show/epdc"
)

func TestStatusLayout(t *testing.T) {
	// "sleepingawke": s0 l1 e2 e3 p4 i5 n6 g7 a8 w9 k10 e11; IndexRune finds the
	// first occurrence, so the duplicated e cells stay unused.
	got := statusLayout("awake")
	want := []int{8, 9, 8, 10, 2}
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
	atlas := atlasWithInkCell(adv, 6, 8) // 'a'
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
		for x := 0; x < 4; x++ {
			atlas.SetGray(x, y, color.Gray{58})
		}
		for x := 4; x < 8; x++ {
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
