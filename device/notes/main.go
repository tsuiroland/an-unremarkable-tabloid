// Command tabloid-notes turns the dashboard's middle quadrant into a writing
// surface for the EMR pen while note mode is on, and keeps the strokes across
// page pushes.
//
// The host renders three chips at the bottom of the middle column (draw / undo
// / clear) and pushes their panel-coordinate rects in notes.json; this daemon
// watches the Wacom digitizer: a pen tap on a chip acts on it, a pen touch
// inside the quadrant draws a stroke (pressure-scaled width) with fast DU
// updates, and everything drawn is saved to notes-strokes.json as it is
// finished so a page push or a restart never loses it.
//
// Entering note mode saves the quadrant's pixels (epdc ReadRect) and blanks
// the area to a bordered white surface; leaving restores them, so the
// calendar underneath is never eaten. The mode resets when the host pushes a
// new page (dashboard.png mtime changes) — the pushed page owns the screen.
//
// It runs as a transient unit started by the host after every push, gated by
// [notes] enabled. All writes stay inside /home/root/tabloid.
package main

import (
	"encoding/binary"
	"encoding/json"
	"flag"
	"fmt"
	"image"
	"image/color"
	_ "image/png"
	"log"
	
	"os"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"
	"unsafe"

	"tabloid-show/epdc"
)

// evdev constants (same 16-byte event layout the clock and mode watchers use).
const (
	evSyn = 0x00
	evKey = 0x01
	evAbs = 0x03

	absX        = 0x00
	absY        = 0x01
	absPressure = 0x18 // 24
	absDistance = 0x1a // 26

	btnToolPen = 0x140 // 320 proximity
	btnTouch   = 0x14a // 330 tip contact

	synReport = 0x00
)

type evdevEvent struct {
	Type, Code uint16
	Value      int32
}

func decodeEvent(b []byte) (evdevEvent, bool) {
	if len(b) != 16 {
		return evdevEvent{}, false
	}
	return evdevEvent{
		Type:  binary.LittleEndian.Uint16(b[8:10]),
		Code:  binary.LittleEndian.Uint16(b[10:12]),
		Value: int32(binary.LittleEndian.Uint32(b[12:16])),
	}, true
}

// absinfo is struct input_absinfo (6 x int32).
type absinfo struct {
	Value, Minimum, Maximum, Fuzz, Flat, Resolution int32
}

const iocRead = 2 // _IOC_READ on 32-bit ARM

func ioctlAbs(fd, axis uintptr) (absinfo, error) {
	req := uintptr(iocRead)<<30 | uintptr(24)<<16 | uintptr('E')<<8 | uintptr(0x40+axis)
	var ai absinfo
	if _, _, errno := syscall.Syscall(syscall.SYS_IOCTL, fd, req, uintptr(unsafe.Pointer(&ai))); errno != 0 {
		return absinfo{}, errno
	}
	return ai, nil
}

// eventDeviceFrom parses a /proc/bus/input/devices listing for a device whose
// name contains want.
func eventDeviceFrom(listing, want string) string {
	name := ""
	for _, line := range strings.Split(listing, "\n") {
		line = strings.TrimSpace(line)
		switch {
		case strings.HasPrefix(line, "N: Name="):
			name = strings.Trim(strings.TrimPrefix(line, "N: Name="), "\"")
		case strings.HasPrefix(line, "H: Handlers=") && strings.Contains(name, want):
			for _, f := range strings.Fields(strings.TrimPrefix(line, "H: Handlers=")) {
				if strings.HasPrefix(f, "event") {
					return "/dev/input/" + f
				}
			}
		}
	}
	return ""
}

// ---- geometry ----

type rect struct {
	X int `json:"x"`
	Y int `json:"y"`
	W int `json:"w"`
	H int `json:"h"`
}

func (r rect) contains(x, y int) bool {
	return x >= r.X && x < r.X+r.W && y >= r.Y && y < r.Y+r.H
}

type geometry struct {
	Quadrant rect            `json:"quadrant"`
	Chips    map[string]rect `json:"chips"` // draw / undo / clear
	// NotesBar is the whole "pen writes here" strip (hint + chips). A tap in
	// it that doesn't hit a chip toggles note mode — the natural gesture.
	NotesBar rect `json:"notes_bar"`
}

// ---- strokes ----

type point struct {
	X int `json:"x"`
	Y int `json:"y"`
	W int `json:"w"`
}

type stroke struct {
	Points []point `json:"points"`
}

type strokeFile struct {
	Version int      `json:"version"`
	Strokes []stroke `json:"strokes"`
}

func loadStrokes(path string) ([]stroke, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var sf strokeFile
	if err := json.Unmarshal(data, &sf); err != nil {
		return nil, err
	}
	return sf.Strokes, nil
}

func saveStrokes(path string, strokes []stroke) error {
	sf := strokeFile{Version: 1, Strokes: strokes}
	data, err := json.Marshal(sf)
	if err != nil {
		return err
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, data, 0o644); err != nil {
		return err
	}
	return os.Rename(tmp, path) // atomic: a crash never leaves a half file
}

// ---- capture state machine (pure, unit-tested) ----

// penState tracks one digitizer and turns events into drawing actions.
type penState struct {
	Quad     rect
	Chips    map[string]rect
	NotesBar rect
	// The rM1 glass needs a crop+flip per the 2026-12-15 corner-tap
	// calibration: the visible screen is only a sub-rectangle of the raw
	// glass (raw X ~13750..20250, raw Y ~3100..14050), the raw frame is
	// swapped (raw Y runs the panel's X, raw X its Y) AND mirrored on both
	// axes (physical top-left of the glass reads raw (20148, 3291)).
	// CONFIRMED & REFINED 2026-12-15 by tapping the dashboard's own chips and
	// strip border (static, exactly-known fb geometry): fbX = k·rawY (no
	// flip), fbY = k·(Xmax − rawX) — mirrored, full-range, NO crop; k is the
	// ioctl scale 1404/15725 = 1872/20967 ≈ 0.08925. Offsets from a 5-point
	// LSQ on the chip/border taps.
	// panel X = (raw Y − OffPX) × ScalePX, panel Y = (raw X − OffPY) × ScalePY.
	// OffPY/ScalePY carry the fbY mirror (ScalePY < 0).
	OffPX, ScalePX float64
	OffPY, ScalePY float64
	MaxPressure int32
	Writing     bool // note mode on: the quadrant is a writing surface

	// Spike-filter reference: the last accepted ink point of the current
	// stroke (reset at stroke start; haveLast false before the first).
	lastPX, lastPY int
	haveLast       bool

	near     bool // BTN_TOOL_PEN 1: the pen is in range
	touching bool // BTN_TOUCH 1: the tip is on the glass
	x, y     int  // last raw position
	pressure int32
	stroking bool
}

// chipOrder is deterministic: the narrower, destructive chips win before the
// broad toggle zones (draw chip, notes-bar strip).
var chipOrder = []string{"refresh", "clear", "undo", "erase", "draw"}

func (p *penState) panel() (int, int) {
	return int((float64(p.y) - p.OffPX) * p.ScalePX), int((float64(p.x) - p.OffPY) * p.ScalePY)
}

// action is what the painter should do for an event.
type action int

const (
	actNone action = iota
	actToggleNotes
	actUndo
	actClear
	actToggleErase
	actRefresh
	actStrokeStart
	actStrokeMove
	actStrokeEnd
)

// spikeMax is the largest panel-pixel jump accepted between consecutive pen
// samples. The user's genuine fast strokes reach ~75px per sample (measured
// 2026-12-16), so the filter only catches the Wacom's truly wild samples
// (200px+ teleport hooks), not real fast motion.
const spikeMax = 150

// step consumes one event and returns the action plus, for stroke actions,
// the panel-space point and pressure width.
func (p *penState) step(ev evdevEvent) (action, point) {
	switch ev.Type {
	case evKey:
		switch ev.Code {
		case btnToolPen:
			p.near = ev.Value != 0
			if !p.near {
				// Pen left the glass range: end whatever was happening.
				p.touching, p.stroking = false, false
				return actStrokeEnd, point{}
			}
		case btnTouch:
			if ev.Value == 1 && !p.touching {
				p.touching = true
				px, py := p.panel()
				for _, name := range chipOrder {
					if r, ok := p.Chips[name]; ok && r.contains(px, py) {
						act := actToggleNotes
						if name == "undo" {
							act = actUndo
						} else if name == "clear" {
							act = actClear
						} else if name == "erase" {
							act = actToggleErase
						} else if name == "refresh" {
							act = actRefresh
						}
						p.touching = false // a tap, not a stroke
						return act, point{X: px, Y: py}
					}
				}
				if p.NotesBar.contains(px, py) {
					// the hint strip but not the chips: toggle note mode
					p.touching = false
					return actToggleNotes, point{X: px, Y: py}
				}
				if p.Quad.contains(px, py) {
					// The whole quadrant is a writing surface: even with a
					// tapped-not-aimed pen, ink should appear. Note mode turns
					// on in handle().
					p.stroking = true
					p.lastPX, p.lastPY, p.haveLast = px, py, true // spike reference starts at the touch-down
					return actStrokeStart, point{X: px, Y: py, W: p.penWidth()}
				}
			} else if ev.Value == 0 && p.touching {
				p.touching = false
				if p.stroking {
					p.stroking = false
					return actStrokeEnd, point{}
				}
			}
		}
	case evAbs:
		switch ev.Code {
		case absX, absY:
			if ev.Code == absX {
				p.x = int(ev.Value)
			} else {
				p.y = int(ev.Value)
			}
			// NO ink emission here: X and Y arrive as separate events, and
			// emitting on each pairs the fresh axis with the other's stale
			// value — the saved strokes staircase into zigzags instead of
			// handwriting. One complete pen sample = one SYN report.
		case absPressure:
			p.pressure = ev.Value
		}
	case evSyn:
		if ev.Code == synReport && p.stroking && p.touching {
			px, py := p.panel()
			// Spike filter: the Wacom occasionally reports one wild sample
			// (observed: a 74px jump mid-stroke, and hooks at pen-down).
			// A genuine fast flick tops out ~40px per sample on this panel,
			// so anything past spikeMax is dropped WITHOUT moving the
			// reference — the next true sample continues the real path.
			if p.haveLast {
				dx, dy := px-p.lastPX, py-p.lastPY
				if dx*dx+dy*dy > spikeMax*spikeMax {
					return actNone, point{}
				}
			}
			p.lastPX, p.lastPY, p.haveLast = px, py, true
			return actStrokeMove, point{X: px, Y: py, W: p.penWidth()}
		}
	}
	return actNone, point{}
}

// penWidth maps pressure to an ink width. A mechanical-pencil line for the
// small dashboard strip: 1px at light pressure, 2px when pressed hard —
// thin and constant like stock notes' pencil, and pure B/W so DU stays on
// its fast path (gray anti-aliasing was measurably laggier).
func (p *penState) penWidth() int {
	if p.MaxPressure <= 0 {
		return 1
	}
	if float64(p.pressure) < 0.35*float64(p.MaxPressure) {
		return 1
	}
	return 2
}

// ---- painter (fb-backed; faked in tests) ----

const borderPx = 3

// painter owns the quadrant buffer and the framebuffer.
type painter struct {
	fb      *epdc.FB
	quad    rect
	buf     *image.Gray // bounds start at (quad.X, quad.Y): absolute coordinates
	pending image.Rectangle
	lastFl  time.Time
	now     func() time.Time
	// inflight is the marker of the last submitted-but-unwaited update (the
	// flusher keeps one update ahead of its completion wait).
	inflight uint32
	// chipSnaps holds each chip's pristine pixels (captured from the pushed
	// PNG at startup and page change). Highlighting writes a washed copy,
	// un-highlighting the pristine — never transform what is on screen.
	chipSnaps map[string]*image.Gray
	// pristineQuad is the writing quadrant's pixels from the pushed PNG:
	// leaving note mode restores THIS (the old fb save/restore re-saved
	// its own corrupted output and turned the strip permanently black).
	pristineQuad *image.Gray
	// pageImg is the whole pushed page, decoded: the ⌧ refresh button
	// repaints from it (a full GC16 that clears e-ink ghosting).
	pageImg *image.Gray

	// mu guards buf/pending/lastFl: ink dots are painted on the event
	// goroutine while a dedicated flusher goroutine writes buf to the panel,
	// so a slow EPDC completion wait never delays the pen.
	mu sync.Mutex
}

func newPainter(fb *epdc.FB, quad rect) *painter {
	return &painter{
		fb:   fb,
		quad: quad,
		buf:  image.NewGray(image.Rect(quad.X, quad.Y, quad.X+quad.W, quad.Y+quad.H)),
		now:  time.Now,
	}
}

func (pt *painter) clearWhite() {
	pt.mu.Lock()
	pt.clearWhiteLocked()
	pt.mu.Unlock()
}

func (pt *painter) clearWhiteLocked() {
	g := color.Gray{Y: 255}
	for y := pt.quad.Y; y < pt.quad.Y+pt.quad.H; y++ {
		for x := pt.quad.X; x < pt.quad.X+pt.quad.W; x++ {
			pt.buf.SetGray(x, y, g)
		}
	}
	pt.drawBorderLocked()
}

func (pt *painter) drawBorder() {
	pt.mu.Lock()
	pt.drawBorderLocked()
	pt.mu.Unlock()
}

func (pt *painter) drawBorderLocked() {
	c := color.Gray{Y: 90}
	x1, y1 := pt.quad.X+pt.quad.W-1, pt.quad.Y+pt.quad.H-1
	for i := 0; i < borderPx; i++ {
		for x := pt.quad.X + i; x <= x1-i; x++ {
			pt.buf.SetGray(x, pt.quad.Y+i, c)
			pt.buf.SetGray(x, y1-i, c)
		}
		for y := pt.quad.Y + i; y <= y1-i; y++ {
			pt.buf.SetGray(pt.quad.X+i, y, c)
			pt.buf.SetGray(x1-i, y, c)
		}
	}
}

// paintDot stamps one ink dot (a w x w square centred on the point).
func (pt *painter) paintDot(x, y, w int) {
	pt.mu.Lock()
	pt.paintDotLocked(x, y, w)
	pt.mu.Unlock()
}

func (pt *painter) paintDotLocked(x, y, w int) {
	// Round HARD-edged brush: a distance test instead of a square, but pure
	// black/white only — the anti-aliased gray edge forced DU onto its slow
	// grayscale path (visibly laggier); pure B/W keeps the fast pass while
	// the roundness still removes the square-dot jaggies.
	r := float64(w)/2 + 0.5
	for dy := -int(r); dy <= int(r); dy++ {
		for dx := -int(r); dx <= int(r); dx++ {
			if dx*dx+dy*dy > int(r*r) {
				continue
			}
			px, py := x+dx, y+dy
			if px < pt.quad.X+borderPx || px >= pt.quad.X+pt.quad.W-borderPx ||
				py < pt.quad.Y+borderPx || py >= pt.quad.Y+pt.quad.H-borderPx {
				continue // keep the border and never bleed outside the quadrant
			}
			pt.buf.SetGray(px, py, color.Gray{Y: 0}) // pure black 1px: thin gray lines get dithered away by the panel (invisible)
			if pt.pending.Empty() {
				pt.pending = image.Rect(px, py, px+1, py+1)
			} else {
				pt.pending = pt.pending.Union(image.Rect(px, py, px+1, py+1))
			}
		}
	}
}

// segment paints a line from a to b (Bresenham steps with ink dots).
func (pt *painter) segment(a, b point, w int) {
	pt.mu.Lock()
	pt.segmentLocked(a, b, w)
	pt.mu.Unlock()
}

func (pt *painter) segmentLocked(a, b point, w int) {
	dx, dy := abs(b.X-a.X), abs(b.Y-a.Y)
	steps := max(dx, dy)
	if steps == 0 {
		pt.paintDotLocked(a.X, a.Y, w)
		return
	}
	for i := 0; i <= steps; i++ {
		x := a.X + (b.X-a.X)*i/steps
		y := a.Y + (b.Y-a.Y)*i/steps
		pt.paintDotLocked(x, y, w)
	}
}

// flush writes the accumulated dirty bbox to the framebuffer and asks the
// EPDC for a fast partial update, but never more often than minInterval.
// Safe to call from the flusher goroutine while the event loop paints: the
// state is taken under the mutex, the EPDC wait happens outside it.
func (pt *painter) flush(minInterval time.Duration) error {
	pt.mu.Lock()
	if pt.pending.Empty() {
		pt.mu.Unlock()
		return nil
	}
	if pt.now().Sub(pt.lastFl) < minInterval {
		pt.mu.Unlock()
		return nil // the bbox keeps accumulating; the next event flushes it
	}
	// a little bleed around the ink for the partial update's edges
	r := image.Rect(pt.pending.Min.X-2, pt.pending.Min.Y-2, pt.pending.Max.X+3, pt.pending.Max.Y+3)
	r = r.Intersect(pt.buf.Bounds())
	// COPY the region under the mutex: the event loop keeps painting into
	// buf the moment we release it, and WriteRect on a live view would read
	// torn rows (half-painted ink).
	sub := image.NewGray(r)
	for y := r.Min.Y; y < r.Max.Y; y++ {
		for x := r.Min.X; x < r.Max.X; x++ {
			sub.SetGray(x, y, pt.buf.GrayAt(x, y))
		}
	}
	pt.pending = image.Rectangle{}
	pt.lastFl = pt.now()
	pt.mu.Unlock()
	if err := pt.fb.WriteRect(sub, r.Min.Y, r.Min.X); err != nil {
		return err
	}
	// PIPELINED UPDATES: submit this one, then wait only for the PREVIOUS
	// one. Two updates in flight keep the panel busy back-to-back instead of
	// idling between them — the ink trail stays closer to fast strokes.
	m, err := pt.fb.Submit(epdc.Rect{
		Top: uint32(r.Min.Y), Left: uint32(r.Min.X),
		Width: uint32(r.Dx()), Height: uint32(r.Dy()),
		// DU (direct update): reliable for thin ink. A2 was tried and drops
		// parts of compact letters ("the s is missing") — its black/white
		// threshold eats 2-3px strokes.
	}, epdc.WaveDU, epdc.ModePartial)
	if err != nil {
		return err
	}
	pt.fb.Wait(pt.inflight)
	pt.inflight = m
	return nil
}

// repaint rewrites the whole quadrant (white, border, all strokes) with one
// grey-keeping GC16 update: used on enter, undo and clear.
func (pt *painter) repaint(quad rect, strokes []stroke) error {
	pt.mu.Lock()
	defer pt.mu.Unlock()
	pt.pending = image.Rectangle{} // stale ink bbox from before must not resurrect
	pt.clearWhiteLocked()
	for _, s := range strokes {
		for i := 1; i < len(s.Points); i++ {
			pt.segmentLocked(s.Points[i-1], s.Points[i], s.Points[i].W)
		}
		if len(s.Points) == 1 {
			pt.paintDotLocked(s.Points[0].X, s.Points[0].Y, s.Points[0].W)
		}
	}
	if err := pt.fb.WriteRect(pt.buf, quad.Y, quad.X); err != nil {
		return err
	}
	return pt.fb.Update(epdc.Rect{
		Top: uint32(quad.Y), Left: uint32(quad.X),
		Width: uint32(quad.W), Height: uint32(quad.H),
	}, epdc.WaveGC16, epdc.ModePartial)
}

// restoreQuad puts the PRISTINE (pushed-PNG) quadrant pixels back when
// leaving note mode. There is no save step anymore: the PNG is the source
// of truth, so a corrupted screen can never propagate into the next restore.
func (pt *painter) restoreQuad() error {
	pt.mu.Lock()
	g := pt.pristineQuad
	pt.mu.Unlock()
	if g == nil {
		return fmt.Errorf("no pristine quad snapshot (page not pushed?)")
	}
	if err := pt.fb.WriteRect(g, pt.quad.Y, pt.quad.X); err != nil {
		return err
	}
	return pt.fb.Update(epdc.Rect{
		Top: uint32(pt.quad.Y), Left: uint32(pt.quad.X),
		Width: uint32(pt.quad.W), Height: uint32(pt.quad.H),
	}, epdc.WaveGC16, epdc.ModePartial)
}

// snapshotPage captures the pristine pixels for the chips AND the writing
// quadrant FROM THE PUSHED PNG — never from the framebuffer, whose state
// depends on timing (fb captures raced the push's paint and twice
// snapshotted black/already-highlighted pixels; a poisoned strip restore
// then re-saved itself black forever).
func (pt *painter) snapshotPage(chips map[string]rect, quad rect, pngPath string) {
	f, err := os.Open(pngPath)
	if err != nil {
		log.Printf("notes: page snapshot unavailable (%v)", err)
		return
	}
	img, _, err := image.Decode(f)
	f.Close()
	if err != nil {
		log.Printf("notes: page snapshot unavailable: decode %s: %v", pngPath, err)
		return
	}
	b := img.Bounds()
	full := image.NewGray(b)
	for y := b.Min.Y; y < b.Max.Y; y++ {
		for x := b.Min.X; x < b.Max.X; x++ {
			full.SetGray(x, y, color.GrayModel.Convert(img.At(x, y)).(color.Gray))
		}
	}
	crop := func(r rect) *image.Gray {
		g := image.NewGray(image.Rect(r.X, r.Y, r.X+r.W, r.Y+r.H))
		for y := r.Y; y < r.Y+r.H; y++ {
			for x := r.X; x < r.X+r.W; x++ {
				if image.Pt(x, y).In(b) {
					g.SetGray(x, y, full.GrayAt(x, y))
				}
			}
		}
		return g
	}
	snaps := map[string]*image.Gray{}
	for name, r := range chips {
		snaps[name] = crop(r)
	}
	pt.mu.Lock()
	pt.chipSnaps = snaps
	pt.pristineQuad = crop(quad)
	pt.pageImg = full
	pt.mu.Unlock()
}

// repaintFull rewrites the whole screen from the pushed page with one full
// GC16 — the ⌧ refresh button: clears e-ink ghosting and any stray state.
func (pt *painter) repaintFull() error {
	pt.mu.Lock()
	img := pt.pageImg
	pt.mu.Unlock()
	if img == nil {
		return fmt.Errorf("no page image (page not pushed?)")
	}
	if err := pt.fb.WriteRect(img, 0, 0); err != nil {
		return err
	}
	s := pt.fb.Info()
	return pt.fb.Update(epdc.Rect{Width: s.Xres, Height: s.Yres}, epdc.WaveGC16, epdc.ModeFull)
}

// setChip shows the chip name active (a light gray wash behind it — the
// text stays black and readable; a full pixel inversion was harsh and
// illegible at this size) or normal (its pristine pixels).
func (pt *painter) setChip(name string, r rect, active bool) error {
	g, ok := pt.chipSnaps[name]
	if !ok || g == nil {
		return fmt.Errorf("no pristine snapshot for chip %q", name)
	}
	out := g
	if active {
		out = image.NewGray(g.Bounds())
		for y := g.Bounds().Min.Y; y < g.Bounds().Max.Y; y++ {
			for x := g.Bounds().Min.X; x < g.Bounds().Max.X; x++ {
				v := g.GrayAt(x, y).Y
				if v > 200 {
					v = 208 // light gray wash; darker pixels (the glyph) pass through
				}
				out.SetGray(x, y, color.Gray{Y: v})
			}
		}
	}
	if err := pt.fb.WriteRect(out, r.Y, r.X); err != nil {
		return err
	}
	return pt.fb.Update(epdc.Rect{
		Top: uint32(r.Y), Left: uint32(r.X),
		Width: uint32(r.W), Height: uint32(r.H),
	}, epdc.WaveGL16, epdc.ModePartial)
}

func abs(v int) int {
	if v < 0 {
		return -v
	}
	return v
}

func min(a, b int) int {
	if a < b {
		return a
	}
	return b
}

func max(a, b int) int {
	if a > b {
		return a
	}
	return b
}

// ---- daemon ----

type notesDaemon struct {
	dir         string
	fbPath      string
	input       string // digitizer device; auto-detected when empty
	hold        time.Duration
	geometry    geometry
	strokes     []stroke
	strokesPath string
	painter     *painter
	writing     bool
	erasing     bool // erase mode: pen touches delete strokes instead of inking
	pageMod     time.Time
	geomMod     time.Time
	repaint     chan struct{} // full repaints run on the flusher, never the pen loop
	refresh     chan struct{} // ⌧ full-screen GC16 (ghost clearing), also on the flusher
	eraseDirty  bool          // an eraser sweep changed strokes; saved at sweep end
}

// requestRepaint asks the flusher to redraw the whole quadrant; never blocks
// and never delays pen events (a pending request is enough).
func (d *notesDaemon) requestRepaint() {
	select {
	case d.repaint <- struct{}{}:
	default:
	}
}

func (d *notesDaemon) path(name string) string { return filepath.Join(d.dir, name) }

func (d *notesDaemon) busy() bool {
	_, err := os.Stat(d.path("busy"))
	return err == nil
}

// pageChanged reloads strokes/geometry and leaves note mode when the host
// pushed a new page: the pushed page owns the quadrant.
func (d *notesDaemon) pageChanged() {
	if st, err := os.Stat(d.path("dashboard.png")); err == nil {
		if !st.ModTime().Equal(d.pageMod) {
			d.pageMod = st.ModTime()
			d.painter.snapshotPage(d.geometry.Chips, d.geometry.Quadrant, d.path("dashboard.png")) // fresh page: pristine chips + quad
			d.painter.inflight = 0                    // the panel was fully repainted by the push
			if d.writing {
				d.writing = false
				d.erasing = false
				log.Printf("notes: page pushed; note mode reset (strokes kept on disk)")
			}
		}
	}
	if st, err := os.Stat(d.path("notes.json")); err == nil {
		if !st.ModTime().Equal(d.geomMod) {
			d.geomMod = st.ModTime()
			if data, err := os.ReadFile(d.path("notes.json")); err == nil {
				if err := json.Unmarshal(data, &d.geometry); err != nil {
					log.Printf("notes: bad notes.json: %v", err)
				} else {
					d.painter.quad = d.geometry.Quadrant
					log.Printf("notes: geometry reloaded (quadrant %v)", d.geometry.Quadrant)
				}
			}
		}
	}
}

// toggle switches note mode on/off.
func (d *notesDaemon) toggle() {
	if d.writing {
		d.writing = false
		d.setWritingMarker(false)
		// Un-invert only the ACTIVE chip: exactly one is inverted at a time
		// (draw when drawing, erase when erasing).
		if d.erasing {
			d.erasing = false
			if r, ok := d.geometry.Chips["erase"]; ok {
				_ = d.painter.setChip("erase", r, false)
			}
		} else if r, ok := d.geometry.Chips["draw"]; ok {
			_ = d.painter.setChip("draw", r, false)
		}
		if err := d.painter.restoreQuad(); err != nil {
			log.Printf("notes: restore failed: %v", err)
		}
		log.Printf("notes: note mode off")
		return
	}
	d.writing = true
	d.setWritingMarker(true)
	d.requestRepaint()
	if r, ok := d.geometry.Chips["draw"]; ok {
		_ = d.painter.setChip("draw", r, true)
	}
	log.Printf("notes: note mode on (%d strokes on disk)", len(d.strokes))
}

// maxStrokes caps the on-disk stroke list: the repaint cost grows with the
// stroke count, and months of daily scribbles would eventually slow every
// enter/undo/clear. The OLDEST strokes go (the newest notes are the ones
// being read); 200 is far beyond a strip's worth of active scribbles.
const maxStrokes = 200

// trimStrokes keeps the newest maxStrokes strokes. Returns how many dropped.
func trimStrokes(strokes []stroke) ([]stroke, int) {
	if len(strokes) <= maxStrokes {
		return strokes, 0
	}
	return strokes[len(strokes)-maxStrokes:], len(strokes) - maxStrokes
}

// setWritingMarker maintains $DIR/writing while note mode is on: the host's
// scheduled pushes check it (like the busy marker) and defer themselves, so
// a refresh never repaints the screen or restarts units mid-stroke. The
// page ticker re-touches it so it can never go stale during long sessions.
func (d *notesDaemon) setWritingMarker(on bool) {
	p := d.path("writing")
	if on {
		_ = os.Chtimes(p, time.Time{}, time.Now())
		if _, err := os.Stat(p); os.IsNotExist(err) {
			_ = os.WriteFile(p, []byte("note mode on\n"), 0o644)
		}
	} else {
		_ = os.Remove(p)
	}
}

// eraseRadiusPx is the pixel eraser's radius: every stroke point within it
// of the pen is removed, splitting strokes where a middle portion is erased.
const eraseRadiusPx = 12

// erasePixels removes every stroke point within eraseRadiusPx of pt. A
// stroke crossing the eraser circle is split into its surviving pieces
// (each becomes its own stroke — undo then removes one piece at a time).
// Called per pen sample while erase mode is on, so the pen sweeps a path.
// Returns true if anything changed.
func (d *notesDaemon) erasePixels(pt point) bool {
	r2 := eraseRadiusPx * eraseRadiusPx
	changed := false
	out := d.strokes[:0]
	for _, s := range d.strokes {
		var cur []point
		for _, p := range s.Points {
			dx, dy := p.X-pt.X, p.Y-pt.Y
			if dx*dx+dy*dy <= r2 {
				if len(cur) > 0 {
					out = append(out, stroke{Points: cur})
					cur = nil
				}
				changed = true
			} else {
				cur = append(cur, p)
			}
		}
		if len(cur) > 0 {
			out = append(out, stroke{Points: cur})
		}
	}
	if changed {
		d.strokes = out
	}
	return changed
}

func (d *notesDaemon) handle(act action, pt point) {
	switch act {
	case actToggleNotes:
		d.toggle()
	case actToggleErase:
		if !d.writing {
			d.toggle() // erasing implies note mode
			if !d.writing {
				return
			}
		}
		d.erasing = !d.erasing
		if r, ok := d.geometry.Chips["erase"]; ok {
			_ = d.painter.setChip("erase", r, d.erasing)
		}
		// The draw chip doubles as the "note mode on" indicator: while erase
		// is the active mode it must step back (only ONE active chip at a
		// time — two inverted chips read as "stuck").
		if r, ok := d.geometry.Chips["draw"]; ok {
			_ = d.painter.setChip("draw", r, !d.erasing)
		}
		log.Printf("notes: erase mode %v", d.erasing)
	case actRefresh:
		// ⌧ full-screen GC16 from the pushed page: clears ghosting.
		// Note mode ends (the full repaint includes the pristine strip);
		// strokes stay on disk.
		d.writing = false
		d.erasing = false
		d.setWritingMarker(false)
		select {
		case d.refresh <- struct{}{}:
		default:
		}
		log.Printf("notes: full refresh requested")
	case actUndo:
		if !d.writing || len(d.strokes) == 0 {
			return
		}
		d.strokes = d.strokes[:len(d.strokes)-1]
		if err := saveStrokes(d.strokesPath, d.strokes); err != nil {
			log.Printf("notes: save failed: %v", err)
		}
		d.requestRepaint()
		log.Printf("notes: undo (%d strokes left)", len(d.strokes))
	case actClear:
		if !d.writing {
			return
		}
		d.strokes = nil
		if err := saveStrokes(d.strokesPath, d.strokes); err != nil {
			log.Printf("notes: save failed: %v", err)
		}
		d.requestRepaint()
		log.Printf("notes: cleared")
	case actStrokeStart:
		if d.erasing {
			if d.erasePixels(pt) {
				d.eraseDirty = true
				d.requestRepaint()
			}
			return
		}
		if !d.writing {
			// The pen landed on the writing area: turn note mode on in place.
			d.toggle()
			if !d.writing {
				return // note mode could not turn on
			}
			log.Printf("notes: writing on (stroke in quadrant)")
		}
		d.strokes = append(d.strokes, stroke{Points: []point{pt}})
		d.painter.paintDot(pt.X, pt.Y, pt.W)
	case actStrokeMove:
		if d.erasing {
			if d.erasePixels(pt) {
				d.eraseDirty = true
				d.requestRepaint()
			}
			return
		}
		if !d.writing || len(d.strokes) == 0 {
			return
		}
		cur := &d.strokes[len(d.strokes)-1]
		prev := cur.Points[len(cur.Points)-1]
		if prev.X == pt.X && prev.Y == pt.Y {
			return
		}
		cur.Points = append(cur.Points, pt)
		d.painter.segment(prev, pt, pt.W)
	case actStrokeEnd:
		if d.erasing {
			// one save per eraser sweep, not per sample
			if d.eraseDirty {
				if err := saveStrokes(d.strokesPath, d.strokes); err != nil {
					log.Printf("notes: save failed: %v", err)
				}
				d.eraseDirty = false
			}
			return
		}
		if !d.writing || len(d.strokes) == 0 {
			return
		}
		if trimmed, dropped := trimStrokes(d.strokes); dropped > 0 {
			d.strokes = trimmed
			log.Printf("notes: stroke cap reached, dropped the %d oldest (keeping %d)", dropped, maxStrokes)
		}
		if err := saveStrokes(d.strokesPath, d.strokes); err != nil {
			log.Printf("notes: save failed: %v", err)
			return
		}
		// flush any pending ink right away
		if err := d.painter.flush(0); err != nil {
			log.Printf("notes: flush failed: %v", err)
		}
		log.Printf("notes: stroke %d saved (%d points)", len(d.strokes), len(d.strokes[len(d.strokes)-1].Points))
	}
}

// ---- probe ----

// runProbe prints the digitizer's axis ranges and any live tool events for
// duration — the spike evidence for coordinate scaling and pressure.
func runProbe(input string, duration time.Duration) error {
	f, err := os.Open(input)
	if err != nil {
		return err
	}
	defer f.Close()
	for _, axis := range []struct {
		name string
		id   uintptr
	}{{"ABS_X", absX}, {"ABS_Y", absY}, {"ABS_PRESSURE", absPressure}, {"ABS_DISTANCE", absDistance}} {
		ai, err := ioctlAbs(f.Fd(), axis.id)
		if err != nil {
			log.Printf("probe: %s: ioctl failed: %v", axis.name, err)
			continue
		}
		log.Printf("probe: %-13s min=%d max=%d fuzz=%d flat=%d", axis.name, ai.Minimum, ai.Maximum, ai.Fuzz, ai.Flat)
	}
	log.Printf("probe: watching events for %s (write with the pen to see tool/touch/pressure)", duration)
	// The digitizer is silent when the pen is off-glass, so a blocking read
	// would hang the whole probe: bound every read to the deadline instead.
	if err := f.SetReadDeadline(time.Now().Add(duration)); err != nil {
		log.Printf("probe: read deadlines unsupported (%v); probe may wait for pen events", err)
	}
	buf := make([]byte, 16)
	for {
		if n, err := f.Read(buf); err == nil && n == 16 {
			if ev, ok := decodeEvent(buf); ok {
				switch {
				case ev.Type == evKey && ev.Code == btnToolPen:
					log.Printf("probe: BTN_TOOL_PEN=%d (proximity)", ev.Value)
				case ev.Type == evKey && ev.Code == btnTouch:
					log.Printf("probe: BTN_TOUCH=%d (tip)", ev.Value)
				case ev.Type == evAbs && ev.Code == absPressure && ev.Value > 0:
					log.Printf("probe: pressure=%d", ev.Value)
				case ev.Type == evAbs && (ev.Code == absX || ev.Code == absY):
					log.Printf("probe: %s=%d", map[uint16]string{absX: "X", absY: "Y"}[ev.Code], ev.Value)
				}
			}
		} else if os.IsTimeout(err) {
			break
		} else if err != nil {
			return err
		}
	}
	return nil
}

func main() {
	dir := flag.String("dir", "/home/root/tabloid", "state directory")
	fbPath := flag.String("fb", "/dev/fb0", "framebuffer device")
	input := flag.String("input", "", "digitizer device (default: auto from /proc/bus/input/devices)")
	probe := flag.Bool("probe", false, "print digitizer axis ranges and watch events for 5s, then exit")
	probeFor := flag.Duration("probe-for", 5*time.Second, "how long -probe watches events")
	flushEvery := flag.Duration("flush", 45*time.Millisecond, "minimum interval between EPDC ink updates")
	flag.Parse()

	listing, err := os.ReadFile("/proc/bus/input/devices")
	if err != nil {
		log.Fatalf("notes: cannot read input devices: %v", err)
	}
	dev := *input
	if dev == "" {
		dev = eventDeviceFrom(string(listing), "Wacom")
	}
	if dev == "" {
		log.Fatal("notes: no Wacom digitizer in /proc/bus/input/devices")
	}
	if *probe {
		if err := runProbe(dev, *probeFor); err != nil {
			log.Fatalf("notes: probe failed: %v", err)
		}
		return
	}

	geomData, err := os.ReadFile(filepath.Join(*dir, "notes.json"))
	if err != nil {
		log.Fatalf("notes: no notes.json (the host pushes it before starting the daemon): %v", err)
	}
	var geom geometry
	if err := json.Unmarshal(geomData, &geom); err != nil {
		log.Fatalf("notes: bad notes.json: %v", err)
	}
	fb, err := epdc.Open(*fbPath)
	if err != nil {
		log.Fatalf("notes: cannot open %s: %v", *fbPath, err)
	}
	defer fb.Close()

	// Digitizer calibration (dashboard-tap fit 2026-12-15): fbX runs with raw
	// Y (no flip) and fbY is MIRRORED against raw X: fbY = k·(Xmax − rawX).
	// No crop — the scales are exactly the ioctl geometry 1404/15725 =
	// 1872/20967 ≈ 0.08925; only the small offsets were fitted (5-point LSQ
	// on the dashboard's chips + strip border taps, residuals ≤ 18px).
	const (
		mapScalePX = 0.08925 // fbX per raw Y unit (= 1404/15725)
		mapOffPX   = -34.0   // fbX = mapScalePX × (rawY − mapOffPX)
		mapScalePY = -0.08925 // fbY per raw X unit, MIRRORED (= -1872/20967)
		mapOffPY   = 20977.0  // fbY = mapScalePY × (rawX − mapOffPY)
	)
	scalePX, scalePY := mapScalePX, mapScalePY
	maxPressure := int32(0)
	if f, err := os.Open(dev); err == nil {
		if ai, err := ioctlAbs(f.Fd(), absPressure); err == nil {
			maxPressure = ai.Maximum
		}
		f.Close()
	}

	strokes, _ := loadStrokes(filepath.Join(*dir, "notes-strokes.json"))

	d := &notesDaemon{
		dir:         *dir,
		fbPath:      *fbPath,
		geometry:    geom,
		strokes:     strokes,
		strokesPath: filepath.Join(*dir, "notes-strokes.json"),
		writing:     false,
		painter:     newPainter(fb, geom.Quadrant),
	}
	d.painter.lastFl = time.Now().Add(-*flushEvery)
	if st, err := os.Stat(d.path("dashboard.png")); err == nil {
		d.pageMod = st.ModTime()
	}
	if st, err := os.Stat(d.path("notes.json")); err == nil {
		d.geomMod = st.ModTime()
	}

	pen := &penState{
		Quad: geom.Quadrant, Chips: geom.Chips, NotesBar: geom.NotesBar,
		OffPX: mapOffPX, ScalePX: scalePX, OffPY: mapOffPY, ScalePY: scalePY,
		MaxPressure: maxPressure, Writing: false,
	}
	// Capture the chips' pristine pixels NOW: the push painted the page just
	// before starting this daemon, so the chips are un-highlighted. Never
	// snapshot lazily during use — the screen may hold a highlighted chip.
	d.painter.snapshotPage(geom.Chips, geom.Quadrant, d.path("dashboard.png"))

	inf, err := os.Open(dev)
	if err != nil {
		log.Fatalf("notes: cannot open %s: %v", dev, err)
	}
	defer inf.Close()
	log.Printf("notes: watching %s (map X=%.5f*(rawY%+.0f) Y=%.5f*(rawX-%.0f), max pressure %d), quadrant %+v, %d strokes on disk",
		dev, scalePX, mapOffPX, scalePY, mapOffPY, maxPressure, geom.Quadrant, len(d.strokes))

	events := make(chan evdevEvent, 1024)
	go func() {
		buf := make([]byte, 16)
		for {
			n, err := inf.Read(buf)
			if err != nil || n != 16 {
				log.Printf("notes: digitizer read failed, watcher stopped: %v", err)
				close(events)
				return
			}
			if ev, ok := decodeEvent(buf); ok {
				events <- ev
			}
		}
	}()

	pageTicker := time.NewTicker(2 * time.Second)
	defer pageTicker.Stop()
	// Dedicated flusher: paces ink updates to the panel (each Update
	// waits for its completion marker) without ever blocking the pen.
	// Full repaints (enter/undo/clear) are routed here too: their GC16
	// completion wait is ~0.5s, and on the event loop that delay overflowed
	// the pen channel and dropped the first strokes written right after.
	repaintReq := make(chan struct{}, 1)
	d.repaint = repaintReq
	refreshReq := make(chan struct{}, 1)
	d.refresh = refreshReq
	go func() {
		t := time.NewTicker(20 * time.Millisecond)
		defer t.Stop()
		for {
			select {
			case <-t.C:
				if !d.writing {
					continue
				}
				// The ink gate, tuned by feel on 2026-12-16 across the ladder
				// 100/120/140/150/160/180ms: 100-120 read as choppy (more,
				// smaller updates), 180 as chunkier with a longer trail; 150ms
				// sits just under the panel's ~165ms update rhythm and is the
				// user's pick. (The very first 20-45ms gates carried only
				// 2-4 dots per update = the display fell 5x behind the pen.)
				if err := d.painter.flush(150 * time.Millisecond); err != nil {
					log.Printf("notes: flush failed: %v", err)
				}
			case <-repaintReq:
				if err := d.painter.repaint(d.geometry.Quadrant, d.strokes); err != nil {
					log.Printf("notes: repaint failed: %v", err)
				}
			case <-refreshReq:
				if err := d.painter.repaintFull(); err != nil {
					log.Printf("notes: full refresh failed: %v", err)
				} else {
					log.Printf("notes: full refresh done")
				}
			}
		}
	}()
	for {
		select {
		case ev, ok := <-events:
			if !ok {
				return
			}
			if d.busy() {
				continue // a push is uploading; do not scribble over it
			}
			act, pt := pen.step(ev)
			if act != actNone {
				d.handle(act, pt)
			}
		case <-pageTicker.C:
			if d.writing {
				d.setWritingMarker(true) // keep the push-deferral marker fresh
			}
			d.pageChanged()
			// keep the machine honest with the fresh geometry
			pen.Chips = d.geometry.Chips
			pen.Quad = d.geometry.Quadrant
			pen.NotesBar = d.geometry.NotesBar
		}
	}
}
