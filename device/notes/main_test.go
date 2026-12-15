package main

import (
	"encoding/json"
	"image"
	"os"
	"path/filepath"
	"testing"
)

func ev(t, c uint16, v int32) evdevEvent { return evdevEvent{Type: t, Code: c, Value: v} }

func testPen() *penState {
	return &penState{
		Quad: rect{X: 100, Y: 100, W: 400, H: 300},
		Chips: map[string]rect{
			"draw":  {X: 60, Y: 420, W: 60, H: 40},
			"undo":  {X: 140, Y: 420, W: 60, H: 40},
			"clear": {X: 220, Y: 420, W: 60, H: 40},
		},
		ScalePX: 0.5, ScalePY: 0.5, // raw Y -> panel X, raw X -> panel Y (swapped frame; zero offsets in unit tests)
		MaxPressure: 2047,
		Writing:     true,
	}
}

// TestCornerCalibrationMapping locks in the 2026-12-15 corner-tap fit the
// daemon uses on real hardware (see the penState comment): panel X =
// (raw Y − 3100) × 1404/10950, panel Y = (raw X − 13750) × 1872/6500. The
// four physical corner taps recorded on the tablet must land at the four
// panel corners.
func TestCornerCalibrationMapping(t *testing.T) {
	p := &penState{
		OffPX: 3100.0, ScalePX: 1404.0 / 10950.0,
		OffPY: 13750.0, ScalePY: 1872.0 / 6500.0,
		MaxPressure: 4095,
	}
	for _, tc := range []struct {
		name       string
		rawX, rawY int
		wantX      int
		wantY      int
	}{
		{"top-left", 20148, 3291, 24, 1842},
		{"top-right", 13973, 3255, 19, 64},
		{"bottom-left", 19982, 14017, 1399, 1794},
		{"bottom-right", 13876, 13742, 1364, 36},
	} {
		p.x, p.y = tc.rawX, tc.rawY
		px, py := p.panel()
		if px != tc.wantX || py != tc.wantY {
			t.Errorf("%s: raw (%d,%d) -> panel (%d,%d), want (%d,%d)",
				tc.name, tc.rawX, tc.rawY, px, py, tc.wantX, tc.wantY)
		}
	}
}

// TestRealGeometryChipTap replays the failure the user hit: tapping the
// ✎ notes chip on the tablet (real pushed geometry + real calibration) must
// resolve to actToggleNotes, and a pen-down in the middle of the quadrant
// must start a stroke.
func TestRealGeometryChipTap(t *testing.T) {
	p := &penState{
		Quad: rect{X: 252, Y: 48, W: 982, H: 592},
		Chips: map[string]rect{
			"draw":  {X: 1250, Y: 508, W: 34, H: 110},
			"undo":  {X: 1250, Y: 399, W: 34, H: 97},
			"clear": {X: 1250, Y: 292, W: 34, H: 95},
		},
		OffPX: 3100.0, ScalePX: 1404.0 / 10950.0,
		OffPY: 13750.0, ScalePY: 1872.0 / 6500.0,
		MaxPressure: 4095,
		Writing:     false,
	}
	// The ✎ draw chip sits at panel (1250..1284, 508..618); its raw tap is
	// (rawX 15694, rawY 12983).
	p.step(ev(evAbs, absX, 15694))
	p.step(ev(evAbs, absY, 12983))
	p.step(ev(evKey, btnToolPen, 1))
	if act, _ := p.step(ev(evKey, btnTouch, 1)); act != actToggleNotes {
		t.Fatalf("chip tap = %v, want actToggleNotes", act)
	}
	// Center of the quadrant: panel (743,344) = raw (14944, 8895).
	p2 := *p
	p2.x, p2.y = 14944, 8895
	p2.step(ev(evKey, btnToolPen, 1))
	act, pt := p2.step(ev(evKey, btnTouch, 1))
	if act != actStrokeStart {
		t.Fatalf("quadrant touch = %v, want actStrokeStart", act)
	}
	if pt.X != 743 || pt.Y != 343 {
		t.Fatalf("start point = (%d,%d), want (743,343)", pt.X, pt.Y)
	}
}

func TestRawCoordinatesScaleToPanel(t *testing.T) {
	p := testPen()
	p.step(ev(evAbs, absX, 400)) // 400 * 0.5 = 200
	p.step(ev(evAbs, absY, 600)) // raw Y -> panel X
	p.step(ev(evKey, btnToolPen, 1))
	if act, _ := p.step(ev(evKey, btnToolPen, 1)); act != actNone {
		t.Fatalf("repeated proximity = %v, want none", act)
	}
	if p.x != 400 || p.y != 600 {
		t.Fatalf("raw pos lost: %d,%d", p.x, p.y)
	}
	// raw (400,600) lands at the swapped panel point (300,200).
	act, startPt := p.step(ev(evKey, btnTouch, 1))
	if act != actStrokeStart {
		t.Fatalf("touch = %v, want actStrokeStart", act)
	}
	if startPt.X != 300 || startPt.Y != 200 {
		t.Fatalf("start point = (%d,%d), want (300,200)", startPt.X, startPt.Y)
	}
	if !p.stroking {
		t.Fatal("pen touch inside the quadrant while writing must start a stroke")
	}
}

func TestChipTapReturnsAction(t *testing.T) {
	p := testPen()
	p.step(ev(evAbs, absY, 180)) // raw Y 180 -> panel X 90: inside the draw chip (60..120)
	p.step(ev(evAbs, absX, 880)) // raw X 880 -> panel Y 440: chip band 420..460
	p.step(ev(evKey, btnToolPen, 1))
	act, _ := p.step(ev(evKey, btnTouch, 1))
	if act != actToggleNotes {
		t.Fatalf("draw chip tap action = %v, want actToggleNotes", act)
	}
	if p.touching {
		t.Fatal("a chip tap must not be tracked as a touch")
	}
}

func TestChipTapReportedRegardlessOfMode(t *testing.T) {
	// The machine maps input; the POLICY (note mode must be on for undo/clear)
	// lives in handle() — see notesDaemon.handle.
	p := testPen()
	p.Writing = false
	p.step(ev(evAbs, absY, 320)) // raw Y 320 -> panel X 160: undo chip
	p.step(ev(evAbs, absX, 880)) // raw X 880 -> panel Y 440
	p.step(ev(evKey, btnToolPen, 1))
	act, _ := p.step(ev(evKey, btnTouch, 1))
	if act != actUndo {
		t.Fatalf("undo chip tap = %v, want actUndo (handle() gates the mode)", act)
	}
}

func TestStrokeLifecycle(t *testing.T) {
	p := testPen()
	p.step(ev(evAbs, absX, 400))
	p.step(ev(evAbs, absY, 600))
	p.step(ev(evKey, btnToolPen, 1))
	act, startPt := p.step(ev(evKey, btnTouch, 1)) // the machine emits the start on the touch itself
	if act != actStrokeStart {
		t.Fatalf("touch-down inside the quadrant = %v, want actStrokeStart", act)
	}
	if startPt.X != 300 || startPt.Y != 200 || startPt.W != 1 {
		t.Fatalf("stroke start = %v, want (300,200) w=1 (pressure still 0)", startPt)
	}
	if act, _ := p.step(ev(evSyn, synReport, 0)); act != actNone {
		t.Fatalf("syn after the start = %v, want actNone", act)
	}
	p.step(ev(evAbs, absPressure, 1024)) // mid-stroke pressure change
	act, pt := p.step(ev(evAbs, absX, 500))
	if act != actStrokeMove {
		t.Fatalf("move while stroking = %v, want actStrokeMove", act)
	}
	if pt.X != 300 || pt.Y != 250 { // raw X 500 -> panel Y 250; raw Y 600 -> panel X 300
		t.Fatalf("move point = (%d,%d), want (300,250)", pt.X, pt.Y)
	}
	if pt.W != 2 { // 1 + 3*1024/2047 = 2.5 -> 2 (int truncation)
		t.Fatalf("pressure width = %d, want 2", pt.W)
	}
	if act, _ := p.step(ev(evKey, btnTouch, 0)); act != actStrokeEnd {
		t.Fatalf("lift = %v, want actStrokeEnd", act)
	}
	if p.stroking {
		t.Fatal("stroke must be closed after the lift")
	}
}

func TestPenLeavingRangeEndsStroke(t *testing.T) {
	p := testPen()
	p.step(ev(evAbs, absX, 400))
	p.step(ev(evAbs, absY, 600))
	p.step(ev(evKey, btnToolPen, 1))
	p.step(ev(evKey, btnTouch, 1))
	p.step(ev(evKey, btnToolPen, 0)) // pen pulled away mid-stroke
	if p.stroking || p.touching {
		t.Fatal("pen leaving range must close the stroke")
	}
}

func TestSecondTapWhileStrokingIsIgnored(t *testing.T) {
	p := testPen()
	p.step(ev(evAbs, absX, 400))
	p.step(ev(evAbs, absY, 600))
	p.step(ev(evKey, btnToolPen, 1))
	p.step(ev(evKey, btnTouch, 1))
	act, pt := p.step(ev(evAbs, absX, 60)) // move over the undo chip while the tip is down
	if act != actStrokeMove {
		t.Fatalf("mid-stroke move = %v, want actStrokeMove", act)
	}
	// the point is mid-quadrant ink, not a chip action: taps fire on touch-down only
	if pt.X != 300 || pt.Y != 30 { // raw (60,600) -> panel (300,30)
		t.Fatalf("move point = (%d,%d), want (300,30)", pt.X, pt.Y)
	}
	act, _ = p.step(ev(evAbs, absY, 880))
	if act != actStrokeMove {
		t.Fatalf("second axis mid-stroke = %v, want actStrokeMove", act)
	}
}

func TestStrokesRoundTrip(t *testing.T) {
	path := filepath.Join(t.TempDir(), "notes-strokes.json")
	if _, err := loadStrokes(path); err == nil {
		t.Fatal("missing file must error, not return strokes")
	}
	in := []stroke{{Points: []point{{X: 1, Y: 2, W: 3}, {X: 4, Y: 5, W: 1}}}}
	if err := saveStrokes(path, in); err != nil {
		t.Fatalf("save: %v", err)
	}
	out, err := loadStrokes(path)
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if len(out) != 1 || len(out[0].Points) != 2 || out[0].Points[1] != (point{X: 4, Y: 5, W: 1}) {
		t.Fatalf("round trip broken: %+v", out)
	}
	// corrupt file -> clean error, not a crash
	os.WriteFile(path, []byte("{broken"), 0o644)
	if _, err := loadStrokes(path); err == nil {
		t.Fatal("a corrupt strokes file must error")
	}
	data, _ := json.Marshal(strokeFile{Version: 1})
	if len(data) == 0 {
		t.Fatal("marshal broken")
	}
}

func TestPaintDotClipsToQuadrant(t *testing.T) {
	quad := rect{X: 100, Y: 100, W: 200, H: 100}
	pt := newPainter(nil, quad)
	pt.clearWhite()
	// A dot at the quadrant edge must not bleed outside the border.
	pt.paintDot(quad.X+borderPx, quad.Y+borderPx, 8)
	b := pt.buf.Bounds()
	if b.Min.X != quad.X || b.Min.Y != quad.Y || b.Max.X != quad.X+quad.W || b.Max.Y != quad.Y+quad.H {
		t.Fatalf("painter buffer bounds = %v, want the quadrant", b)
	}
	// border pixels stay border-grey after the dot
	if got := pt.buf.GrayAt(quad.X+1, quad.Y+1).Y; got != 90 {
		t.Fatalf("border pixel overwritten by ink: %d", got)
	}
	// ink landed at the requested point
	if got := pt.buf.GrayAt(quad.X+borderPx+2, quad.Y+borderPx+2).Y; got != 0 {
		t.Fatalf("ink did not land: %d", got)
	}
}

func TestFlushEmitsNothingWhenClean(t *testing.T) {
	pt := newPainter(nil, rect{X: 0, Y: 0, W: 10, H: 10})
	if err := pt.flush(0); err != nil {
		t.Fatalf("flush with no pending ink must be a no-op, got %v", err)
	}
}

func TestGeometryUnmarshal(t *testing.T) {
	data := `{"quadrant": {"x": 10, "y": 20, "w": 30, "h": 40},
	          "chips": {"draw": {"x": 1, "y": 2, "w": 3, "h": 4}}}`
	var g geometry
	if err := json.Unmarshal([]byte(data), &g); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	if g.Quadrant != (rect{X: 10, Y: 20, W: 30, H: 40}) {
		t.Fatalf("quadrant = %+v", g.Quadrant)
	}
	if !g.Chips["draw"].contains(2, 3) || g.Chips["draw"].contains(5, 3) {
		t.Fatal("chip rect contains() broken")
	}
}

func TestEventDeviceFromListing(t *testing.T) {
	listing := "N: Name=\"cyttsp5_mt\"\nH: Handlers=event2\nN: Name=\"Wacom I2C Digitizer\"\nH: Handlers=kbd event0\n"
	if got := eventDeviceFrom(listing, "Wacom"); got != "/dev/input/event0" {
		t.Fatalf("digitizer = %q", got)
	}
}

func TestImageRectUnionAccumulates(t *testing.T) {
	r := image.Rectangle{}
	r = r.Union(image.Rect(5, 5, 6, 6))
	r = r.Union(image.Rect(20, 30, 21, 31))
	if r.Min.X != 5 || r.Min.Y != 5 || r.Max.X != 21 || r.Max.Y != 31 {
		t.Fatalf("dirty bbox = %v", r)
	}
}


func TestStrokeStartInQuadrantRegardlessOfWriting(t *testing.T) {
	// The quadrant is the writing surface: a touch there must start a stroke
	// even if note mode has not been turned on yet — handle() turns it on.
	p := testPen()
	p.Writing = false
	p.step(ev(evKey, btnToolPen, 1))
	p.step(ev(evAbs, absX, 640)) // raw X -> panel Y
	p.step(ev(evAbs, absY, 800)) // raw Y -> panel X
	act, _ := p.step(ev(evKey, btnTouch, 1))
	if act != actStrokeStart {
		t.Fatalf("quadrant touch while writing=off = %v, want actStrokeStart", act)
	}
}

func TestStripTapTogglesNoteMode(t *testing.T) {
	p := testPen()
	p.NotesBar = rect{X: 1000, Y: 100, W: 200, H: 500} // covers panel (1100, 300)
	p.step(ev(evKey, btnToolPen, 1))
	p.step(ev(evAbs, absY, 2200)) // raw Y -> panel X = 1100 (inside the strip)
	p.step(ev(evAbs, absX, 600))  // raw X -> panel Y = 300 (clear of chips)
	act, _ := p.step(ev(evKey, btnTouch, 1))
	if act != actToggleNotes {
		t.Fatalf("strip tap (outside chips) = %v, want actToggleNotes", act)
	}
}

func TestStripTapWithChipWins(t *testing.T) {
	p := testPen()
	p.NotesBar = rect{X: 1000, Y: 100, W: 200, H: 500}
	p.Chips["undo"] = rect{X: 1100, Y: 300, W: 100, H: 80} // inside the strip
	p.step(ev(evKey, btnToolPen, 1))
	p.step(ev(evAbs, absY, 2200)) // panel X 1100
	p.step(ev(evAbs, absX, 600))  // panel Y 300
	act, _ := p.step(ev(evKey, btnTouch, 1))
	if act != actUndo {
		t.Fatalf("chip tap inside the strip = %v, want actUndo", act)
	}
}
