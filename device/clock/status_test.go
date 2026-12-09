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

func TestStatusCellsLayoutAnchorsLeft(t *testing.T) {
	// Page-left = panel-bottom: cell 0 sits at the bottom of the slot, and a
	// short word hangs from the left instead of centring like the clock.
	rect := epdc.Rect{Top: 100, Left: 200, Width: 6, Height: 28}
	cells := statusCellsLayout(rect, 4, 6, 5)
	if int(cells[0].Top) != 124 || int(cells[4].Top) != 108 {
		t.Fatalf("cells[0].Top=%d cells[4].Top=%d, want 124/108", cells[0].Top, cells[4].Top)
	}
	if int(cells[0].Width) != 6 || int(cells[0].Height) != 4 {
		t.Fatalf("cell shape %dx%d, want 6x4 (ch x cw)", cells[0].Width, cells[0].Height)
	}
}

func TestBlitStatusWordAnchoredBottom(t *testing.T) {
	// Atlas of 12 cells of 4x6; only cell 8 ('a') holds ink.
	const cw, ch = 4, 6
	atlas := image.NewGray(image.Rect(0, 0, 12*cw, ch))
	for y := 0; y < ch; y++ {
		for x := 0; x < 12*cw; x++ {
			atlas.SetGray(x, y, color.Gray{255})
		}
	}
	for y := 0; y < ch; y++ {
		for x := 8 * cw; x < 9*cw; x++ {
			atlas.SetGray(x, y, color.Gray{0})
		}
	}
	rect := epdc.Rect{Top: 0, Left: 0, Width: ch, Height: 7 * cw}
	out := blit(rect, cw, ch, "awake", atlas, epdc.WaveA2, statusLayout, statusCellsLayout)
	// "awake" = a w a k e; the two 'a's (chars 0 and 2) carry the ink, and
	// char 0 sits in the lowest band of the slot (page-left = panel-bottom).
	for y := 0; y < 7*cw; y++ {
		wantBlack := y >= 6*cw || (y >= 4*cw && y < 5*cw)
		for x := 0; x < ch; x++ {
			if got := out.GrayAt(x, y).Y < 128; got != wantBlack {
				t.Fatalf("ink at (%d,%d) = %v, want %v", x, y, got, wantBlack)
			}
		}
	}
}
