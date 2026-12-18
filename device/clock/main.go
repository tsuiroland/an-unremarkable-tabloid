// Command tabloid-clock draws the per-minute clock on top of the dashboard
// page held in the reMarkable 1 framebuffer, through the EPDC ioctl interface.
//
// It runs as a transient systemd unit on the tablet (started by the host after
// every push), reads its geometry from clock.json and its glyphs from
// clock-glyphs.png in -dir, and follows the loop in docs/flow.md §3: on USB
// power it keeps the tablet awake with the hold file and blits HH:MM at every
// minute boundary; on battery it stays off the framebuffer and lets the sleep
// loop own the tablet.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"image"
	"image/color"
	"image/png"
	"log"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"sync/atomic"
	"syscall"
	"time"
	"unicode/utf8"

	"tabloid-show/epdc"
)

const defaultPowerPath = "/sys/class/power_supply/bq27441-0/status"

type clockCfg struct {
	X             int    `json:"x"`
	Y             int    `json:"y"`
	W             int    `json:"w"`
	H             int    `json:"h"`
	Size          int    `json:"size"` // font px; informational — the atlas already encodes it
	CW            int    `json:"cw"`
	CH            int    `json:"ch"`
	Waveform      string `json:"waveform"`
	TickOnBattery bool   `json:"tick_on_battery"` // legacy bool: true = tick every minute

	// PowerButtonSleep restores the power button in dashboard mode: a short
	// press suspends the tablet (xochitl, the stock handler, is stopped while
	// the page is up). User ruling 2026-12-09 after the A5 test.
	PowerButtonSleep bool `json:"power_button_sleep"`

	// BatteryTickMinutes: on battery the daemon draws the clock at every
	// N-minute boundary (0 = never). The legacy "tick_on_battery" bool is
	// the same policy in disguise (true = 1, false = 0).
	BatteryTickMinutes int `json:"tick_battery_minutes"`

	// Status: the footer slot where the daemon draws the awake/sleeping word,
	// measured from the #status span right after the power phrase (2026-12-09).
	// Uniform 1ch cells in the footer's own face/colour; proportional advances
	// are a v2.0 follow-up (docs/specs/2026-12-09-rm1-dashboard-v2.md).
	Status   statusRect `json:"status"`
	StatusCW int        `json:"status_cw"`
	StatusCH int        `json:"status_ch"`

	// Footer: the v3.0 power segment's slot from clock.json. Tolerate a
	// missing block (page predating the footer): the daemon degrades to
	// status-only.
	Footer footerCfg `json:"footer"`
}

type statusRect struct {
	X int `json:"x"`
	Y int `json:"y"`
	W int `json:"w"`
	H int `json:"h"`
}

// footerCfg is the v3.0 footer block from clock.json: the power segment's
// slot plus its cell size.
type footerCfg struct {
	PowerRect []int `json:"power_rect"` // [x, y, w, h]
	CW        int   `json:"cw"`
	CH        int   `json:"ch"`
	Cols      int   `json:"cols"`
}

func (f footerCfg) valid() bool {
	return len(f.PowerRect) == 4 && f.PowerRect[2] > 0 && f.PowerRect[3] > 0 && f.CW > 0
}

// powerWord composes the footer power segment the same way device.py does
// ("USB · NN%" while on mains power, "Battery · NN%" otherwise). Lowercase
// matches the status word's style ("awake").
func (d *daemon) powerWord() string {
	level, charging, ok := readPowerFrom(d.powerSupplyDir)
	if !ok {
		return ""
	}
	if charging {
		return fmt.Sprintf("usb · %d%%", level)
	}
	return fmt.Sprintf("battery · %d%%", level)
}

// readPowerFrom mirrors device.py::battery(): the first power_supply device
// carrying capacity wins. ok=false means no readable reading at all.
func readPowerFrom(dir string) (level int, charging bool, ok bool) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return 0, false, false
	}
	for _, e := range entries {
		dirPath := filepath.Join(dir, e.Name())
		capB, err := os.ReadFile(filepath.Join(dirPath, "capacity"))
		if err != nil {
			continue
		}
		lvl, err := strconv.Atoi(strings.TrimSpace(string(capB)))
		if err != nil {
			continue
		}
		statusB, _ := os.ReadFile(filepath.Join(dirPath, "status"))
		status := strings.TrimSpace(string(statusB))
		return lvl, status == "Charging" || status == "Full", true
	}
	return 0, false, false
}

// batteryInWindow reports whether local time falls on an N-minute boundary
// (the battery-refresh window).
func batteryInWindow(local time.Time, minutes int) bool {
	return minutes > 0 && local.Minute()%minutes == 0
}

// batteryTickMinutes is the effective policy in minutes (0 = never on battery).
// Explicit tick_battery_minutes wins; the legacy tick_on_battery bool maps
// to 1 (on) / 0 (off).
func (c clockCfg) batteryTickMinutes() int {
	if c.BatteryTickMinutes > 0 {
		return c.BatteryTickMinutes
	}
	if c.TickOnBattery {
		return 1
	}
	return 0
}

// rect is the clock box in panel coordinates.
func (c clockCfg) rect() epdc.Rect {
	return epdc.Rect{Top: uint32(c.Y), Left: uint32(c.X), Width: uint32(c.W), Height: uint32(c.H)}
}

func parseClockJSON(data []byte) (clockCfg, error) {
	var c clockCfg
	if err := json.Unmarshal(data, &c); err != nil {
		return clockCfg{}, fmt.Errorf("clock.json: %w", err)
	}
	if c.X < 0 || c.Y < 0 || c.W <= 0 || c.H <= 0 || c.CW <= 0 || c.CH <= 0 {
		return clockCfg{}, fmt.Errorf("clock.json: bad geometry x=%d y=%d w=%d h=%d cw=%d ch=%d",
			c.X, c.Y, c.W, c.H, c.CW, c.CH)
	}
	if _, err := waveformByName(c.Waveform); err != nil {
		return clockCfg{}, fmt.Errorf("clock.json: %w", err)
	}
	return c, nil
}

func waveformByName(name string) (uint32, error) {
	switch strings.ToUpper(strings.TrimSpace(name)) {
	case "DU":
		return epdc.WaveDU, nil
	case "GC16":
		return epdc.WaveGC16, nil
	case "GL16":
		return epdc.WaveGL16, nil
	case "A2":
		return epdc.WaveA2, nil
	case "A2IN":
		return epdc.WaveA2In, nil
	case "A2OUT":
		return epdc.WaveA2Out, nil
	}
	return 0, fmt.Errorf("unknown waveform %q", name)
}

// isBinary reports whether the waveform is a 1-bit mode: the atlas grey is
// then thresholded at 128 instead of being passed through.
func isBinary(waveform uint32) bool {
	switch waveform {
	case epdc.WaveDU, epdc.WaveA2, epdc.WaveA2In, epdc.WaveA2Out:
		return true
	}
	return false
}

// localNow applies the host's UTC offset in seconds (from the offset file) and
// keeps the input's location (UTC on the tablet). Minute boundaries are exact
// because real offsets are whole minutes.
func localNow(offsetSec int, t time.Time) time.Time {
	return t.Add(time.Duration(offsetSec) * time.Second)
}

// nextMinute returns the first instant strictly after t with a zero second.
func nextMinute(t time.Time) time.Time {
	t = t.Add(time.Minute)
	return time.Date(t.Year(), t.Month(), t.Day(), t.Hour(), t.Minute(), 0, 0, t.Location())
}

func needsClean(last, now time.Time, every time.Duration) bool {
	return now.Sub(last) >= every
}

// digitsLayout maps a time string to atlas cells: digits to 0-9, ':' to 10,
// anything else to -1 (a blank cell).
func digitsLayout(s string) []int {
	out := make([]int, 0, len(s))
	for _, r := range s {
		switch {
		case r >= '0' && r <= '9':
			out = append(out, int(r-'0'))
		case r == ':':
			out = append(out, 10)
		default:
			out = append(out, -1)
		}
	}
	return out
}

func powerState(s string) string { return strings.TrimSpace(s) }

// statusChars are the atlas cells of the status word, in atlas order: the two
// words the daemon draws are "asleep" and "awake" ("sleeping" is 8 cells and
// overflows the 133px footer slot — rejected at draw time), and these ten letters
// cover both (the repeated letters reuse one cell).
const statusChars = "aslepwkenubtry·% 0123456789"

// statusLayout maps a status word to status-atlas cells; unknown chars to -1.
func statusLayout(s string) []int {
	out := make([]int, 0, len(s))
	for _, r := range s {
		out = append(out, strings.IndexRune(statusChars, r))
	}
	return out
}

// isZeroCfg: no usable clock.json was parsed yet (a slice field makes the
// struct incomparable, so the zero test is explicit).
func isZeroCfg(c clockCfg) bool {
	return c.X == 0 && c.Y == 0 && c.W == 0 && c.H == 0 && c.Size == 0 &&
		c.CW == 0 && c.CH == 0 && c.Status.W == 0 && c.StatusCW == 0
}

func sumInts(xs []int) int {
	t := 0
	for _, x := range xs {
		t += x
	}
	return t
}

// statusCellsLayout anchors the word to the page's left edge (= the panel's
// bottom): cell 0 is the lowest cell, and a short word ("awake") hangs from
// the left of the slot like text instead of centring like the clock.
func statusCellsLayout(rect epdc.Rect, cw, ch, n int) []epdc.Rect {
	cells := make([]epdc.Rect, n)
	for i := range cells {
		cells[i] = epdc.Rect{
			Top:    uint32(int(rect.Top) + int(rect.Height) - (i+1)*cw),
			Left:   rect.Left,
			Width:  uint32(ch),
			Height: uint32(cw),
		}
	}
	return cells
}

// tickPolicy decides, for a power-state string and the tick_on_battery policy,
// whether this iteration draws (idle == false) and whether the tablet is kept
// awake (hold == true). Mains always ticks and holds. On battery the user's
// ruling ticks too — at the cost of ~13 %/h — unless the policy says otherwise,
// in which case the sleep loop owns the tablet. An unreadable power file is
// treated as idle with no hold, so a broken sensor can never keep the tablet
// awake forever.
func tickPolicy(state string, tickOnBattery bool) (idle, hold bool) {
	switch state {
	case "Charging", "Full", "Not charging": // mains: tick and stay awake
		return false, true
	case "Discharging":
		if tickOnBattery {
			return false, true
		}
		return true, false
	}
	// Unknown or unreadable: idle with no hold — a broken sensor must never
	// keep the tablet awake forever.
	return true, false
}

// touchDue: the hold file is re-touched every 30 s while on USB power.
func touchDue(last, now time.Time) bool { return now.Sub(last) >= 30*time.Second }

// shouldSkip: a busy file younger than 5 min means a push is drawing.
func shouldSkip(busyAge time.Duration) bool { return busyAge < 5*time.Minute }

// cellsLayout returns the panel cells of an n-character string centred in
// rect. The page is rotated 90° counter-clockwise onto the panel (page +x
// maps to panel -y), so character 0 is the lowest cell and character n-1 the
// top one. Each cell is ch wide (the glyph height) and cw tall.
func cellsLayout(rect epdc.Rect, cw, ch, n int) []epdc.Rect {
	yBottom := int(rect.Top) + (int(rect.Height)+n*cw)/2
	cells := make([]epdc.Rect, n)
	for i := range cells {
		cells[i] = epdc.Rect{
			Top:    uint32(yBottom - (i+1)*cw),
			Left:   rect.Left,
			Width:  uint32(ch),
			Height: uint32(cw),
		}
	}
	return cells
}

// glyphPanelPos maps atlas pixel (gx, gy) of character i to panel coordinates.
// It is the reference formula for the cell layout; blit() evaluates the same
// mapping from cellsLayout().
func glyphPanelPos(rect epdc.Rect, cw, ch, n, i, gx, gy int) (int, int) {
	top := int(rect.Top) + (int(rect.Height)+n*cw)/2 - (i+1)*cw
	return int(rect.Left) + gy, top + (cw - 1 - gx)
}

// blit renders s into a white, rect-sized image whose bounds start at the
// origin. Binary waveforms threshold the atlas at 128; grey waveforms keep the
// atlas grey. Atlas pixels outside the rect or the atlas are skipped.
func blit(rect epdc.Rect, cw, ch int, s string, atlas *image.Gray, waveform uint32,
	layout func(string) []int, cellsFn func(epdc.Rect, int, int, int) []epdc.Rect) *image.Gray {
	w, h := int(rect.Width), int(rect.Height)
	out := image.NewGray(image.Rect(0, 0, w, h))
	for y := 0; y < h; y++ {
		for x := 0; x < w; x++ {
			out.SetGray(x, y, color.Gray{255})
		}
	}
	digits := layout(s)
	if len(digits)*cw > h || ch > w {
		return out
	}
	binary := isBinary(waveform)
	ab := atlas.Bounds()
	cells := cellsFn(rect, cw, ch, len(digits))
	for i, cell := range digits {
		if cell < 0 {
			continue
		}
		for gx := 0; gx < cw; gx++ {
			for gy := 0; gy < ch; gy++ {
				// Same mapping as glyphPanelPos, from the shared cell layout.
				rx, ry := gy, int(cells[i].Top)-int(rect.Top)+(cw-1-gx)
				sx, sy := cell*cw+gx, gy
				if rx < 0 || rx >= w || ry < 0 || ry >= h ||
					sx < ab.Min.X || sx >= ab.Max.X || sy < ab.Min.Y || sy >= ab.Max.Y {
					continue
				}
				g := atlas.GrayAt(sx, sy).Y
				if binary {
					if g < 128 {
						g = 0
					} else {
						g = 255
					}
				} else {
					// Snap to the 17-level grid the page pipeline uses, in int
					// width: color.Gray.Y is uint8 and g+8 would overflow.
					g = uint8(((int(g) + 8) / 17) * 17)
				}
				out.SetGray(rx, ry, color.Gray{g})
			}
		}
	}
	return out
}

// loadAtlas reads the 8-bit greyscale glyph atlas.
func loadAtlas(path string) (*image.Gray, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	img, err := png.Decode(f)
	if err != nil {
		return nil, err
	}
	if g, ok := img.(*image.Gray); ok {
		return g, nil
	}
	b := img.Bounds()
	g := image.NewGray(b)
	for y := b.Min.Y; y < b.Max.Y; y++ {
		for x := b.Min.X; x < b.Max.X; x++ {
			g.Set(x, y, color.GrayModel.Convert(img.At(x, y)))
		}
	}
	return g, nil
}

type daemon struct {
	dir       string
	fbPath    string
	powerPath string
	poll      time.Duration
	cleanEver time.Duration

	fb          *epdc.FB
	cfg         clockCfg
	atlas       *image.Gray
	statusAtlas *image.Gray // optional; a missing file leaves the word undrawn
	statusWord  string      // "awake" by default, "asleep" after a button press
	powerSupplyDir string   // /sys/class/power_supply
	powerWordLast string    // last drawn footer word (redraw on change only)
	offset      int
	cfgMod      time.Time     // mtime of the clock.json loaded
	drawn       time.Time     // local minute last drawn
	touched     time.Time     // last hold touch
	cleaned     time.Time     // last GC16 clean
	retryAt     time.Time     // a failed load is not retried before this instant
	retryW      time.Duration // backoff between failed loads (doubles to 10 min)
	power       atomic.Bool   // power_button_sleep, read by the button watcher
}

// screen is the framebuffer geometry; without one (tests) the rM1 panel.
func (d *daemon) screen() epdc.Screen {
	if d.fb != nil {
		return d.fb.Info()
	}
	return epdc.Screen{Xres: 1404, Yres: 1872, XresVirtual: 1408, Bpp: 16, LineLength: 2816}
}

func (d *daemon) path(name string) string { return filepath.Join(d.dir, name) }

func readPower(path string) (string, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	return powerState(string(data)), nil
}

func fileAge(path string) (time.Duration, bool) {
	st, err := os.Stat(path)
	if err != nil {
		return 0, false
	}
	return time.Since(st.ModTime()), true
}

func fileMtime(path string) time.Time {
	st, err := os.Stat(path)
	if err != nil {
		return time.Time{}
	}
	return st.ModTime()
}

func readOffset(path string) (int, bool) {
	data, err := os.ReadFile(path)
	if err != nil {
		return 0, false
	}
	n, err := strconv.Atoi(strings.TrimSpace(string(data)))
	if err != nil {
		return 0, false
	}
	return n, true
}

// reload loads clock.json and the atlas when clock.json's mtime changes. A
// broken file drops the clock and is retried with backoff (10 s, doubling up
// to 10 min): a push that died between uploading clock.json and the atlas must
// not leave the tablet without a clock until the next push.
func (d *daemon) reload() {
	now := time.Now()
	if now.Before(d.retryAt) {
		return
	}
	path := d.path("clock.json")
	mod := fileMtime(path)
	if mod.IsZero() || mod.Equal(d.cfgMod) {
		return
	}
	d.cfgMod = mod
	var ok bool
	if d.offset, ok = readOffset(d.path("offset")); !ok {
		d.offset = 0
		log.Printf("offset file missing or unreadable: showing UTC until the next push")
	}
	cfg, err := parseClockJSON(readFileOr(path))
	if err == nil {
		var atlas *image.Gray
		atlas, err = loadAtlas(d.path("clock-glyphs.png"))
		if err == nil && (atlas.Bounds().Dx() < 11*cfg.CW || atlas.Bounds().Dy() < cfg.CH) {
			err = fmt.Errorf("atlas %dx%d smaller than 11 cells of %dx%d",
				atlas.Bounds().Dx(), atlas.Bounds().Dy(), cfg.CW, cfg.CH)
		}
		if err == nil {
			scr := d.screen()
			if cfg.X+cfg.W > int(scr.Xres) || cfg.Y+cfg.H > int(scr.Yres) {
				err = fmt.Errorf("rect %d,%d %dx%d outside the %dx%d screen",
					cfg.X, cfg.Y, cfg.W, cfg.H, scr.Xres, scr.Yres)
			}
		}
		if err == nil {
			d.cfg, d.atlas = cfg, atlas
			d.drawn = time.Time{} // force a redraw with the new geometry
			d.power.Store(cfg.PowerButtonSleep)
			if d.statusWord == "" {
				d.statusWord = "awake"
			}
			if sa, serr := loadAtlas(d.path("status-glyphs.png")); serr != nil {
				d.statusAtlas = nil
			} else if sa.Bounds().Dx() < utf8.RuneCountInString(statusChars)*cfg.StatusCW ||
				sa.Bounds().Dy() < cfg.StatusCH {
				d.statusAtlas = nil
				log.Printf("status atlas %dx%d smaller than %d cells of %dx%d; word off",
					sa.Bounds().Dx(), sa.Bounds().Dy(), utf8.RuneCountInString(statusChars), cfg.StatusCW, cfg.StatusCH)
			} else {
				d.statusAtlas = sa
			}
			d.drawStatus() // a page redraw erased the word; put it back
			// The push that wrote this file also redrew the page with a full
			// GC16: no regional clean is due yet.
			d.cleaned = now
			d.retryAt, d.retryW = time.Time{}, time.Duration(0)
			log.Printf("loaded clock.json: rect %d,%d %dx%d cell %dx%d %s (offset %d)",
				cfg.X, cfg.Y, cfg.W, cfg.H, cfg.CW, cfg.CH, cfg.Waveform, d.offset)
			return
		}
	}
	d.cfg = clockCfg{}
	d.cfgMod = time.Time{} // the same mtime must be re-read on the retry
	if d.retryW == 0 {
		d.retryW = 10 * time.Second
	} else if d.retryW *= 2; d.retryW > 10*time.Minute {
		d.retryW = 10 * time.Minute
	}
	d.retryAt = now.Add(d.retryW)
	log.Printf("clock unusable, retrying in %s: %v", d.retryW, err)
}

func readFileOr(path string) []byte {
	data, err := os.ReadFile(path)
	if err != nil {
		return []byte{}
	}
	return data
}

// draw blits the local time into the clock rect and sends one partial update;
// returns how long the blit and the update took.
func (d *daemon) draw(local time.Time) (time.Duration, error) {
	wave, err := waveformByName(d.cfg.Waveform)
	if err != nil {
		return 0, err
	}
	r := d.cfg.rect()
	s := local.Format("15:04")
	if len(s)*d.cfg.CW > int(r.Height) || d.cfg.CH > int(r.Width) {
		return 0, fmt.Errorf("%q does not fit the clock rect %dx%d", s, r.Width, r.Height)
	}
	start := time.Now()
	img := blit(r, d.cfg.CW, d.cfg.CH, s, d.atlas, wave, digitsLayout, cellsLayout)
	// epdc.WriteRect indexes its image with absolute panel coordinates.
	top, left := int(r.Top), int(r.Left)
	off := image.NewGray(image.Rect(left, top, left+int(r.Width), top+int(r.Height)))
	for y := top; y < top+int(r.Height); y++ {
		for x := left; x < left+int(r.Width); x++ {
			off.SetGray(x, y, img.GrayAt(x-left, y-top))
		}
	}
	if err := d.fb.WriteRect(off, top, left); err != nil {
		return 0, err
	}
	if err := d.fb.Update(r, wave, epdc.ModePartial); err != nil {
		return 0, err
	}
	return time.Since(start), nil
}

// drawStatus blits the current status word into the footer slot and sends one
// GC16 update: partial updates ghost the previous word, and GC16 keeps the
// atlas grey so the word can wear the footer's own colour. No framebuffer, no
// atlas, no slot: nothing to draw, no error.
func (d *daemon) drawStatus() {
	if d.fb == nil || d.statusAtlas == nil || d.cfg.Status.W == 0 || d.cfg.StatusCW == 0 {
		return
	}
	wave := uint32(epdc.WaveGC16)
	r := epdc.Rect{Top: uint32(d.cfg.Status.Y), Left: uint32(d.cfg.Status.X),
		Width: uint32(d.cfg.Status.W), Height: uint32(d.cfg.Status.H)}
	if len(d.statusWord)*d.cfg.StatusCW > int(r.Height) || d.cfg.StatusCH > int(r.Width) {
		log.Printf("status word %q rejected: %d cells x %d px vs slot %dx%d (cw %d, ch %d)",
			d.statusWord, len(d.statusWord), d.cfg.StatusCW, r.Width, r.Height,
			d.cfg.StatusCW, d.cfg.StatusCH)
		return
	}
	img := blit(r, d.cfg.StatusCW, d.cfg.StatusCH, d.statusWord, d.statusAtlas, wave,
		statusLayout, statusCellsLayout)
	top, left := int(r.Top), int(r.Left)
	off := image.NewGray(image.Rect(left, top, left+int(r.Width), top+int(r.Height)))
	for y := top; y < top+int(r.Height); y++ {
		for x := left; x < left+int(r.Width); x++ {
			off.SetGray(x, y, img.GrayAt(x-left, y-top))
		}
	}
	if err := d.fb.WriteRect(off, top, left); err != nil {
		log.Printf("status %q: write: %v", d.statusWord, err)
		return
	}
	if err := d.fb.Update(r, wave, epdc.ModePartial); err != nil {
		log.Printf("status %q: update: %v", d.statusWord, err)
		return
	}
	log.Printf("status word: %q", d.statusWord)
}

func (d *daemon) setStatus(word string) {
	if d.statusWord == word {
		return
	}
	d.statusWord = word
	d.drawStatus()
}

// drawPower blits the live power segment into the footer slot and sends one
// GC16 update (unchanged words are skipped by the caller, so this runs only
// on plug/unplug steps). Same snapshot discipline as the status word.
func (d *daemon) drawPower(word string) {
	if d.fb == nil || d.statusAtlas == nil || !d.cfg.Footer.valid() {
		return
	}
	f := d.cfg.Footer
	r := epdc.Rect{Top: uint32(f.PowerRect[1]), Left: uint32(f.PowerRect[0]),
		Width: uint32(f.PowerRect[2]), Height: uint32(f.PowerRect[3])}
	if utf8.RuneCountInString(word)*f.CW > int(r.Height) || f.CH > int(r.Width) {
		log.Printf("power word %q rejected: %d cells x %d px vs slot %dx%d (cw %d, ch %d)",
			word, utf8.RuneCountInString(word), f.CW, r.Width, r.Height, f.CW, f.CH)
		return
	}
	wave := uint32(epdc.WaveGC16)
	img := blit(r, f.CW, f.CH, word, d.statusAtlas, wave, statusLayout, statusCellsLayout)
	top, left := int(r.Top), int(r.Left)
	off := image.NewGray(image.Rect(left, top, left+int(r.Width), top+int(r.Height)))
	for y := top; y < top+int(r.Height); y++ {
		for x := left; x < left+int(r.Width); x++ {
			off.SetGray(x, y, img.GrayAt(x-left, y-top))
		}
	}
	if err := d.fb.WriteRect(off, top, left); err != nil {
		log.Printf("power %q: write: %v", word, err)
		return
	}
	if err := d.fb.Update(r, wave, epdc.ModePartial); err != nil {
		log.Printf("power %q: update: %v", word, err)
		return
	}
	log.Printf("power word: %q", word)
}

// maybeDrawPower redraws the power segment when the composed word changes
// (plug/unplug step or a fresh daemon start). A missing reading draws
// nothing — the slot stays visually empty, never a lie.
func (d *daemon) maybeDrawPower() {
	w := d.powerWord()
	if w == d.powerWordLast {
		return
	}
	d.powerWordLast = w
	if w == "" {
		return
	}
	d.drawPower(w)
}

// tick runs one loop iteration and returns how long to sleep afterwards.
func (d *daemon) tick(now time.Time) time.Duration {
	// First: the policy and the geometry both come from clock.json.
	d.reload()
	if isZeroCfg(d.cfg) {
		// No usable clock: do not keep the tablet awake for nothing.
		_ = os.Remove(d.path("hold"))
		return d.poll
	}
	// v3.0-D4: refresh the live power segment (cheap: a sysfs read +
	// compare every tick; redraw only on change).
	d.maybeDrawPower()
	if _, err := os.Stat(d.path("awake")); err == nil {
		// The button-suspend script woke us: show "awake" again.
		_ = os.Remove(d.path("awake"))
		d.setStatus("awake")
	}
	if age, ok := fileAge(d.path("busy")); ok && shouldSkip(age) {
		return d.poll // a push is drawing
	}
	state, err := readPower(d.powerPath)
	if err != nil {
		log.Printf("power state unreadable, treating as idle: %v", err)
	}
	// v3.0 battery refresh: on battery the daemon draws the clock on every
	// N-minute boundary (0 = never), briefly re-touching hold for the window.
	local := localNow(d.offset, now)
	batteryMinutes := d.cfg.batteryTickMinutes()
	inWindow := state == "Discharging" && batteryInWindow(local, batteryMinutes)
	idle, hold := tickPolicy(state, batteryMinutes > 0)
	if state == "Discharging" && !inWindow {
		idle, hold = true, false // no window right now: no hold, no draw
	}
	if hold {
		if touchDue(d.touched, now) {
			if err := os.WriteFile(d.path("hold"), nil, 0o644); err != nil {
				log.Printf("touch hold: %v", err)
			}
			d.touched = now
		}
	} else if idle {
		// On battery with the policy off, the sleep loop owns the tablet.
		if err := os.Remove(d.path("hold")); err == nil {
			log.Printf("on battery (%q), tick_on_battery off: hold removed, idle", state)
		}
		return time.Minute
	}
	minute := local.Truncate(time.Minute)
	if !minute.Equal(d.drawn) {
		if took, err := d.draw(minute); err != nil {
			log.Printf("tick %s: %v", minute.Format("15:04"), err)
		} else {
			log.Printf("tick %s (%s, %d ms)", minute.Format("15:04"), d.cfg.Waveform, took.Milliseconds())
			d.drawn = minute
		}
	}
	if needsClean(d.cleaned, now, d.cleanEver) {
		if err := d.fb.Update(d.cfg.rect(), epdc.WaveGC16, epdc.ModePartial); err != nil {
			log.Printf("clean: %v", err)
		} else {
			log.Printf("clean (GC16)")
		}
		d.cleaned = now
	}
	// Wake at the next minute boundary, but poll at least every d.poll.
	if until := nextMinute(local).Sub(local); until > 0 && until < d.poll {
		return until
	}
	return d.poll
}

func sleepContext(ctx context.Context, d time.Duration) bool {
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return false
	case <-t.C:
		return true
	}
}

// runStatusOnce draws one status word and exits — the sleep loop calls it
// with "asleep" right before suspending, so the footer never claims the
// tablet is awake while it sleeps (e-ink keeps showing the last frame).
func runStatusOnce(dir, fbPath, powerPath, word string) int {
	d := &daemon{dir: dir, fbPath: fbPath, powerPath: powerPath, powerSupplyDir: "/sys/class/power_supply"}
	fb, err := epdc.Open(fbPath)
	if err != nil {
		log.Printf("status %q: open %s: %v", word, fbPath, err)
		return 1
	}
	defer fb.Close()
	d.fb = fb
	d.reload()
	if isZeroCfg(d.cfg) {
		log.Printf("status %q: no clock configuration", word)
		return 1
	}
	d.statusWord = "" // force the draw even if it equals the default
	d.setStatus(word)
	return 0
}

func (d *daemon) run(once bool) int {
	fb, err := epdc.Open(d.fbPath)
	if err != nil {
		log.Printf("open %s: %v", d.fbPath, err)
		return 1
	}
	defer fb.Close()
	d.fb = fb
	d.cleaned = time.Now()
	if p := powerKeyDevice("/proc/bus/input/devices"); p != "" {
		go watchPowerKey(p, &d.power, d.dir, log.Printf, func() { d.setStatus("asleep") })
	} else {
		log.Printf("power key: no gpio-keys device found; button handling off")
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	for {
		wait := d.tick(time.Now())
		if once {
			return 0
		}
		if !sleepContext(ctx, wait) {
			log.Printf("signal received, exiting")
			return 0
		}
	}
}

func main() {
	dir := flag.String("dir", "/home/root/tabloid", "directory holding clock.json, clock-glyphs.png, busy, hold and offset")
	fbPath := flag.String("fb", "/dev/fb0", "framebuffer device")
	poll := flag.Duration("poll", time.Second, "longest wait between loop iterations (the loop still wakes at every minute boundary)")
	once := flag.Bool("once", false, "run one iteration and exit")
	spike := flag.Bool("spike", false, "run the waveform timing spike and exit")
	clean := flag.Duration("clean", 15*time.Minute, "interval between regional GC16 cleans")
	power := flag.String("power", defaultPowerPath, "power supply status file")
	status := flag.String("status", "", "draw this status word (awake|sleeping) once and exit — the sleep loop uses it so the footer never says awake while the tablet suspends")
	flag.Parse()
	log.SetFlags(log.LstdFlags)
	if *spike {
		os.Exit(runSpike(*fbPath))
	}
	if *status != "" {
		os.Exit(runStatusOnce(*dir, *fbPath, *power, *status))
	}
	d := &daemon{dir: *dir, fbPath: *fbPath, powerPath: *power, poll: *poll, cleanEver: *clean,
		powerSupplyDir: "/sys/class/power_supply"}
	os.Exit(d.run(*once))
}
