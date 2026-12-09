package epdc

import (
	"image"
	"strings"
	"testing"
)

func TestGray565(t *testing.T) {
	cases := []struct {
		in   uint8
		want uint16
	}{
		{0, 0x0000},
		{255, 0xFFFF},
		{128, 0x7BEF},
	}
	for _, c := range cases {
		if got := Gray565(c.in); got != c.want {
			t.Errorf("Gray565(%d) = %#04x, want %#04x", c.in, got, c.want)
		}
	}
}

// The 72-byte updateData layout is asserted once, in size_check_test.go
// (TestStructSizes, moved from the tabloid-show package).

// WriteRect indexes its image with absolute panel coordinates, so an image
// whose bounds do not start at (left, top) must be rejected before anything
// is written — otherwise it would read zeros (black) or panic.
func TestWriteRectRejectsUncoveredBounds(t *testing.T) {
	fb := &FB{screen: Screen{Xres: 1404, Yres: 1872, XresVirtual: 1408, Bpp: 16, LineLength: 2816}}

	// A rect-sized image with bounds at the origin, written at (87, 48): wrong.
	origin := image.NewGray(image.Rect(0, 0, 150, 600))
	err := fb.WriteRect(origin, 48, 87)
	if err == nil || !strings.Contains(err.Error(), "do not cover") {
		t.Fatalf("origin-bounds image at (87,48) should be rejected, got %v", err)
	}

	// Partly covering bounds: still rejected.
	partial := image.NewGray(image.Rect(100, 48, 250, 648))
	err = fb.WriteRect(partial, 48, 87)
	if err == nil || !strings.Contains(err.Error(), "do not cover") {
		t.Fatalf("partly covering image should be rejected, got %v", err)
	}

	// Outside the screen.
	err = fb.WriteRect(image.NewGray(image.Rect(0, 0, 1404, 1872)), 100, 0)
	if err == nil || !strings.Contains(err.Error(), "outside") {
		t.Fatalf("image hanging off the screen should be rejected, got %v", err)
	}
}
