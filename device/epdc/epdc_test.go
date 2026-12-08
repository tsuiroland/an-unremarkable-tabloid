package epdc

import (
	"testing"
	"unsafe"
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

func TestUpdateDataSize(t *testing.T) {
	if s := unsafe.Sizeof(updateData{}); s != 72 {
		t.Fatalf("updateData is %d bytes, want 72", s)
	}
}
