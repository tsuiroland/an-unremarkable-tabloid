package main

import (
	"encoding/json"
	"image"
	"image/color"
	"image/png"
	"os"
	"path/filepath"
	"testing"
	"time"

	"tabloid-show/epdc"
)

func TestWaveformByName(t *testing.T) {
	cases := []struct {
		in   string
		want uint32
		err  bool
	}{
		{"A2", epdc.WaveA2, false},
		{"a2", epdc.WaveA2, false},
		{"GL16", epdc.WaveGL16, false},
		{"gl16", epdc.WaveGL16, false},
		{"DU", epdc.WaveDU, false},
		{"du", epdc.WaveDU, false},
		{"GC16", epdc.WaveGC16, false},
		{"A2IN", epdc.WaveA2In, false},
		{"a2in", epdc.WaveA2In, false},
		{"A2OUT", epdc.WaveA2Out, false},
		{"unknown", 0, true},
		{"", 0, true},
	}
	for _, c := range cases {
		got, err := waveformByName(c.in)
		if c.err {
			if err == nil {
				t.Errorf("waveformByName(%q) expected error, got %d", c.in, got)
			}
			continue
		}
		if err != nil {
			t.Errorf("waveformByName(%q) unexpected error: %v", c.in, err)
			continue
		}
		if got != c.want {
			t.Errorf("waveformByName(%q) = %d, want %d", c.in, got, c.want)
		}
	}
}

func TestDigitsLayout(t *testing.T) {
	cases := []struct {
		in   string
		want []int
	}{
		{"17:30", []int{1, 7, 10, 3, 0}},
		{"10:08", []int{1, 0, 10, 0, 8}},
		{"00:00", []int{0, 0, 10, 0, 0}},
		{"23:59", []int{2, 3, 10, 5, 9}},
	}
	for _, c := range cases {
		got := digitsLayout(c.in)
		if len(got) != len(c.want) {
			t.Errorf("digitsLayout(%q) len = %d, want %d", c.in, len(got), len(c.want))
			continue
		}
		for i := range got {
			if got[i] != c.want[i] {
				t.Errorf("digitsLayout(%q)[%d] = %d, want %d", c.in, i, got[i], c.want[i])
			}
		}
	}
}

func TestLocalNow(t *testing.T) {
	utc := time.Date(2026, 12, 8, 9, 30, 0, 0, time.UTC)
	local := localNow(28800, utc)
	if local.Hour() != 17 || local.Minute() != 30 {
		t.Errorf("localNow(28800, 09:30Z) = %02d:%02d, want 17:30", local.Hour(), local.Minute())
	}
}

func TestNextMinute(t *testing.T) {
	in := time.Date(2026, 12, 8, 17, 30, 15, 0, time.UTC)
	want := time.Date(2026, 12, 8, 17, 31, 0, 0, time.UTC)
	got := nextMinute(in)
	if !got.Equal(want) {
		t.Errorf("nextMinute(%v) = %v, want %v", in, got, want)
	}
}

func TestNeedsClean(t *testing.T) {
	base := time.Date(2026, 12, 8, 17, 0, 0, 0, time.UTC)
	if needsClean(base, base.Add(14*time.Minute), 15*time.Minute) {
		t.Errorf("needsClean at 14 min should be false")
	}
	if !needsClean(base, base.Add(15*time.Minute), 15*time.Minute) {
		t.Errorf("needsClean at 15 min should be true")
	}
}

func TestPowerState(t *testing.T) {
	if got := powerState("Discharging\n"); got != "Discharging" {
		t.Errorf("powerState('Discharging\\n') = %q, want 'Discharging'", got)
	}
	if got := powerState("Charging"); got != "Charging" {
		t.Errorf("powerState('Charging') = %q, want 'Charging'", got)
	}
	if got := powerState("Full"); got != "Full" {
		t.Errorf("powerState('Full') = %q, want 'Full'", got)
	}
}

func TestTouchDue(t *testing.T) {
	base := time.Date(2026, 12, 8, 17, 0, 0, 0, time.UTC)
	if touchDue(base, base.Add(29*time.Second)) {
		t.Errorf("touchDue at 29s should be false")
	}
	if !touchDue(base, base.Add(30*time.Second)) {
		t.Errorf("touchDue at 30s should be true")
	}
}

func TestShouldSkip(t *testing.T) {
	if !shouldSkip(4 * time.Minute) {
		t.Errorf("shouldSkip at 4 min should be true")
	}
	if shouldSkip(6 * time.Minute) {
		t.Errorf("shouldSkip at 6 min should be false")
	}
}

func TestParseClockJSON(t *testing.T) {
	cfg := clockCfg{X: 87, Y: 48, W: 150, H: 600, Size: 150, CW: 105, CH: 150, Waveform: "A2"}
	data, _ := json.Marshal(cfg)
	got, err := parseClockJSON(data)
	if err != nil {
		t.Fatalf("parseClockJSON valid: %v", err)
	}
	if got.X != cfg.X || got.Y != cfg.Y || got.W != cfg.W || got.H != cfg.H ||
		got.Size != cfg.Size || got.CW != cfg.CW || got.CH != cfg.CH || got.Waveform != cfg.Waveform {
		t.Errorf("parseClockJSON round trip mismatch: %+v vs %+v", got, cfg)
	}
	_, err = parseClockJSON([]byte("not json"))
	if err == nil {
		t.Errorf("parseClockJSON corrupt should error")
	}
}

func TestCellsLayout(t *testing.T) {
	// clock.json panel rect (x,y,w,h) = (87,48,150,600) -> epdc.Rect{Top:y, Left:x, Width:w, Height:h}
	rect := epdc.Rect{Top: 48, Left: 87, Width: 150, Height: 600}
	cw, ch, n := 105, 150, 5
	cells := cellsLayout(rect, cw, ch, n)
	if len(cells) != n {
		t.Fatalf("cellsLayout len = %d, want %d", len(cells), n)
	}
	// Collect tops and sort
	topSet := make([]int, n)
	for i, c := range cells {
		topSet[i] = int(c.Top)
	}
	// Sort
	for i := 0; i < n; i++ {
		for j := i + 1; j < n; j++ {
			if topSet[j] < topSet[i] {
				topSet[i], topSet[j] = topSet[j], topSet[i]
			}
		}
	}
	want := []int{85, 190, 295, 400, 505}
	for i := range want {
		if topSet[i] != want[i] {
			t.Errorf("cellsLayout sorted tops[%d] = %d, want %d", i, topSet[i], want[i])
		}
	}
	// Order matters and is not covered by the sorted comparison above:
	// character 0 is the lowest cell, character n-1 the top one.
	for i, top := range []int{505, 400, 295, 190, 85} {
		if int(cells[i].Top) != top {
			t.Errorf("cellsLayout(%d).Top = %d, want %d (character 0 is lowest)", i, cells[i].Top, top)
		}
		if cells[i].Left != 87 || cells[i].Width != 150 || cells[i].Height != 105 {
			t.Errorf("cellsLayout(%d) = %+v, want Left 87, 150 wide, 105 tall", i, cells[i])
		}
	}
}

func TestGlyphPanelPos(t *testing.T) {
	rect := epdc.Rect{Top: 48, Left: 87, Width: 150, Height: 600}
	cw, ch := 105, 150
	// i=0, gx=0, gy=0 -> (87, 609)
	px, py := glyphPanelPos(rect, cw, ch, 5, 0, 0, 0)
	if px != 87 || py != 609 {
		t.Errorf("glyphPanelPos(i=0, gx=0, gy=0) = (%d, %d), want (87, 609)", px, py)
	}
	// i=4, gx=0, gy=0 -> (87, 189)
	px, py = glyphPanelPos(rect, cw, ch, 5, 4, 0, 0)
	if px != 87 || py != 189 {
		t.Errorf("glyphPanelPos(i=4, gx=0, gy=0) = (%d, %d), want (87, 189)", px, py)
	}
	// i=0, gx=104, gy=0 -> (87, 505)
	px, py = glyphPanelPos(rect, cw, ch, 5, 0, 104, 0)
	if px != 87 || py != 505 {
		t.Errorf("glyphPanelPos(i=0, gx=104, gy=0) = (%d, %d), want (87, 505)", px, py)
	}
}

func TestBlitRotationEquivalence(t *testing.T) {
	// Synthetic 11-cell atlas: each cell cw×ch with a deterministic pattern.
	cw, ch := 105, 150
	atlas := image.NewGray(image.Rect(0, 0, 11*cw, ch))
	for cell := 0; cell < 11; cell++ {
		for gx := 0; gx < cw; gx++ {
			for gy := 0; gy < ch; gy++ {
				// Pattern: cell index * 20 + gx + gy, clamped to 0-255
				v := (cell*20 + gx + gy) % 256
				atlas.Set(cell*cw+gx, gy, color.Gray{uint8(v)})
			}
		}
	}

	// Page image: 1872×1404, white. String "10:08" in page rect (1224, 87, 600, 150).
	// 5 cells side by side, each cw×ch, centred: (600-525)/2 = 37 offset.
	pageW, pageH := 1872, 1404
	page := image.NewGray(image.Rect(0, 0, pageW, pageH))
	for y := 0; y < pageH; y++ {
		for x := 0; x < pageW; x++ {
			page.Set(x, y, color.Gray{255})
		}
	}
	s := "10:08"
	digits := digitsLayout(s)
	pageRectX, pageRectY := 1224, 87
	// Left offset 38 (not 37): the contract's yBottom = y + (h + n*cw) div 2 puts the
	// string 37 px from the panel top / 38 px from the panel bottom; page +x maps to
	// panel -y, so the page string must start 38 px into the page box for the rotation
	// to land exactly on the contract's cell tops. Verified: 1872 - 1224 - 610 = 38.
	offsetX := 38
	for i, digit := range digits {
		cellX := pageRectX + offsetX + i*cw
		cellY := pageRectY
		for gx := 0; gx < cw; gx++ {
			for gy := 0; gy < ch; gy++ {
				g := atlas.GrayAt(digit*cw+gx, gy).Y
				page.Set(cellX+gx, cellY+gy, color.Gray{g})
			}
		}
	}

	// Rotate page to panel: page (x,y) -> panel (y, 1872-x-1). Panel is 1404×1872.
	panelW, panelH := 1404, 1872
	panel := image.NewGray(image.Rect(0, 0, panelW, panelH))
	for y := 0; y < pageH; y++ {
		for x := 0; x < pageW; x++ {
			px := y
			py := pageW - x - 1
			if px >= 0 && px < panelW && py >= 0 && py < panelH {
				panel.Set(px, py, page.GrayAt(x, y))
			}
		}
	}

	// Extract panel rect region (87, 48, 150, 600).
	rectX, rectY, rectW, rectH := 87, 48, 150, 600
	expected := image.NewGray(image.Rect(0, 0, rectW, rectH))
	for ry := 0; ry < rectH; ry++ {
		for rx := 0; rx < rectW; rx++ {
			expected.Set(rx, ry, panel.GrayAt(rectX+rx, rectY+ry))
		}
	}

	// Build blit output.
	rect := epdc.Rect{Top: uint32(rectY), Left: uint32(rectX), Width: uint32(rectW), Height: uint32(rectH)}
	blitOut := blit(rect, cw, ch, s, atlas, epdc.WaveA2, digitsLayout, cellsLayout)

	// Compare cell by cell (pixel by pixel within the rect).
	for ry := 0; ry < rectH; ry++ {
		for rx := 0; rx < rectW; rx++ {
			got := blitOut.GrayAt(rx, ry).Y
			want := expected.GrayAt(rx, ry).Y
			// Binary waveform: threshold < 128 -> 0, else 255
			if got < 128 {
				got = 0
			} else {
				got = 255
			}
			if want < 128 {
				want = 0
			} else {
				want = 255
			}
			if got != want {
				t.Errorf("blit mismatch at (%d,%d): got %d, want %d", rx, ry, got, want)
				return
			}
		}
	}
}

func TestBinaryThreshold(t *testing.T) {
	// Grey 127 -> black (0), grey 128 -> white (255) for binary waveform.
	cw, ch := 105, 150
	atlas := image.NewGray(image.Rect(0, 0, 11*cw, ch))
	// Fill cell 0 with grey 127
	for gx := 0; gx < cw; gx++ {
		for gy := 0; gy < ch; gy++ {
			atlas.Set(gx, gy, color.Gray{127})
		}
	}
	// Fill cell 1 with grey 128
	for gx := 0; gx < cw; gx++ {
		for gy := 0; gy < ch; gy++ {
			atlas.Set(cw+gx, gy, color.Gray{128})
		}
	}

	rect := epdc.Rect{Top: 0, Left: 0, Width: 150, Height: 150}
	// n=1: yBottom = 0 + (150 + 105) div 2 = 127; cell rows [22,127), cols [0,150).
	// Blit single character "0" (cell 0, grey 127 -> black)
	s := "0"
	blitOut := blit(rect, cw, ch, s, atlas, epdc.WaveA2, digitsLayout, cellsLayout)
	// Check a pixel in the middle
	got := blitOut.GrayAt(cw/2, ch/2).Y
	if got != 0 {
		t.Errorf("binary threshold: grey 127 should map to black (0), got %d", got)
	}

	// Blit single character "1" (cell 1, grey 128 -> white)
	s = "1"
	blitOut = blit(rect, cw, ch, s, atlas, epdc.WaveA2, digitsLayout, cellsLayout)
	got = blitOut.GrayAt(cw/2, ch/2).Y
	if got != 255 {
		t.Errorf("binary threshold: grey 128 should map to white (255), got %d", got)
	}
}

func TestTickPolicy(t *testing.T) {
	// On mains the clock ticks and the tablet stays awake (hold). On battery the
	// user's ruling: tick too (hold), unless the policy says idle (no hold, the
	// sleep loop owns the tablet). An unreadable power file is treated as idle.
	cases := []struct {
		state string
		tick  bool
		idle  bool
		hold  bool
	}{
		{"Charging", false, false, true},
		{"Charging", true, false, true},
		{"Full", false, false, true},
		{"Not charging", false, false, true},
		{"Discharging", true, false, true},
		{"Discharging", false, true, false},
		{"", true, true, false},
		{"Whatever", true, true, false},
	}
	for _, c := range cases {
		idle, hold := tickPolicy(c.state, c.tick)
		if idle != c.idle || hold != c.hold {
			t.Errorf("tickPolicy(%q, tickOnBattery=%v) = (%v, %v), want (%v, %v)",
				c.state, c.tick, idle, hold, c.idle, c.hold)
		}
	}
}

func TestParseClockJSONCarriesTickOnBattery(t *testing.T) {
	c, err := parseClockJSON([]byte(`{"x":1,"y":2,"w":6,"h":20,"size":6,"cw":4,"ch":6,"waveform":"A2","tick_on_battery":true}`))
	if err != nil {
		t.Fatal(err)
	}
	if !c.TickOnBattery {
		t.Error("tick_on_battery not parsed")
	}
	// An old clock.json without the key keeps the old (mains-only) behaviour.
	c, err = parseClockJSON([]byte(`{"x":1,"y":2,"w":6,"h":20,"size":6,"cw":4,"ch":6,"waveform":"A2"}`))
	if err != nil {
		t.Fatal(err)
	}
	if c.TickOnBattery {
		t.Error("a missing tick_on_battery must default to false")
	}
}

func TestReloadRetriesAfterABadClockJSON(t *testing.T) {
	dir := t.TempDir()
	// A tiny valid atlas: 11 cells of 4x6 white pixels.
	af, err := os.Create(filepath.Join(dir, "clock-glyphs.png"))
	if err != nil {
		t.Fatal(err)
	}
	if err := png.Encode(af, image.NewGray(image.Rect(0, 0, 44, 6))); err != nil {
		t.Fatal(err)
	}
	af.Close()

	d := &daemon{dir: dir} // no framebuffer: reload() falls back to the rM1 screen size
	write := func(body string, mtime time.Time) {
		p := filepath.Join(dir, "clock.json")
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
		if err := os.Chtimes(p, mtime, mtime); err != nil {
			t.Fatal(err)
		}
	}
	valid := `{"x":1,"y":2,"w":6,"h":20,"size":6,"cw":4,"ch":6,"waveform":"A2"}`
	t0 := time.Now().Add(-time.Hour)
	write(valid, t0)
	d.reload()
	if d.cfg.Waveform != "A2" {
		t.Fatalf("valid clock.json not loaded: %+v", d.cfg)
	}

	// A corrupt file with a new mtime: a push that died between uploading
	// clock.json and the atlas, or a truncated write.
	write(`{"x":1,`, t0.Add(2*time.Second))
	d.reload()
	if d.cfg != (clockCfg{}) {
		t.Fatalf("a corrupt clock.json must drop the clock, got %+v", d.cfg)
	}
	if !time.Now().Before(d.retryAt) {
		t.Fatal("a failed load must schedule a retry")
	}
	write(valid, t0.Add(4*time.Second))
	d.reload() // too soon: not retried yet
	if d.cfg != (clockCfg{}) {
		t.Fatalf("retried before retryAt: %+v", d.cfg)
	}
	d.retryAt = time.Time{}
	d.reload()
	if d.cfg.Waveform != "A2" {
		t.Fatalf("no retry after a transiently corrupt clock.json: %+v", d.cfg)
	}
	if d.retryW != 0 {
		t.Fatalf("a successful load must reset the backoff, got %v", d.retryW)
	}
}
