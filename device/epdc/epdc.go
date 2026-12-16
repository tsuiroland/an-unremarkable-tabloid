package epdc

import (
	"encoding/binary"
	"fmt"
	"image"
	"image/color"
	"os"
	"sync"
	"syscall"
	"unsafe"
)

const (
	fbiogetVScreeninfo = 0x4600
	fbiogetFScreeninfo = 0x4602
	fbiopanDisplay     = 0x4606

	// _IOW('F', 0x2E, struct mxcfb_update_data) with sizeof == 72 on ARM32.
	mxcfbSendUpdate = 0x4048462E
	// _IOWR('F', 0x2F, struct mxcfb_update_marker_data) with sizeof == 8.
	mxcfbWaitForUpdateComplete = 0xC008462F

	WaveDU    = 1
	WaveGC16  = 2
	WaveGL16  = 3
	WaveA2    = 4
	WaveA2In  = 9
	WaveA2Out = 10

	ModePartial = 0
	ModeFull    = 1

	tempUseAmbient = 0x1000

	varScreeninfoSize = 160
	fixScreeninfoSize = 68
)

type Rect struct{ Top, Left, Width, Height uint32 }

type Screen struct {
	Xres, Yres, XresVirtual, Yoffset, Bpp, LineLength uint32
}

type mxcfbRect struct{ Top, Left, Width, Height uint32 }

type updateData struct {
	UpdateRegion mxcfbRect
	WaveformMode uint32
	UpdateMode   uint32
	UpdateMarker uint32
	Temp         int32
	Flags        uint32
	DitherMode   int32
	QuantBit     int32
	// struct mxcfb_alt_buffer_data
	AltPhysAddr uint32
	AltWidth    uint32
	AltHeight   uint32
	AltRegion   mxcfbRect
}

type updateMarkerData struct {
	Marker        uint32
	CollisionTest uint32
}

type FB struct {
	f      *os.File
	screen Screen
	// mu serializes Update calls: the ink flusher goroutine, the stroke-end
	// flush and repaint (enter/undo/clear) all issue EPDC ioctls on this one
	// fd; without the lock their marker send/wait pairs interleave and the
	// panel drops or duplicates updates (ink goes missing).
	mu sync.Mutex
	// marker cycles per update so the completion wait actually blocks on
	// THIS update: with a fixed marker the EPDC reports a collision and the
	// wait returns immediately, flooding the panel queue during fast ink.
	marker uint32
}

func Open(path string) (*FB, error) {
	f, err := os.OpenFile(path, os.O_RDWR, 0)
	if err != nil {
		return nil, err
	}
	s, err := readScreen(f)
	if err != nil {
		f.Close()
		return nil, err
	}
	// XOCHITL'S PINCH-ZOOM PANS THE PANEL TO A SECOND BUFFER (yoffset=1872)
	// AND THE PAN OUTLIVES XOCHITL: pushes then paint one buffer while the
	// panel displays the other, and daemons scatter writes across both.
	// Reset the pan to the first buffer on every open so show/daemon/push
	// all agree again. Best effort: keep going on whatever the driver says.
	if s.Yoffset != 0 {
		if err := fbiopan(f, 0); err == nil {
			if s2, err := readScreen(f); err == nil {
				s = s2
			}
		}
	}
	return &FB{f: f, screen: s}, nil
}

// fbiopan sets the display pan offset (yoffset) via FBIOPAN_DISPLAY, reusing
// FBIOGET_VSCREENINFO's raw struct layout.
func fbiopan(f *os.File, yoffset uint32) error {
	var v [varScreeninfoSize]byte
	if err := ioctl(f.Fd(), fbiogetVScreeninfo, unsafe.Pointer(&v[0])); err != nil {
		return err
	}
	binary.LittleEndian.PutUint32(v[20:], yoffset) // yoffset, same offset readScreen uses
	return ioctl(f.Fd(), fbiopanDisplay, unsafe.Pointer(&v[0]))
}

func (fb *FB) Close() {
	if fb.f != nil {
		fb.f.Close()
	}
}

func (fb *FB) Info() Screen {
	return fb.screen
}

// WriteRect writes the rows of g that fall inside [top, top+dy) x [left, left+dx)
// into the framebuffer, encoding per the screen depth (dx, dy = g's own size).
// Only those rows are touched; the rest of the framebuffer is left alone.
//
// g is indexed with ABSOLUTE panel coordinates: g.GrayAt(x, y) is read for
// x in [left, left+dx) and y in [top, top+dy), so g's bounds must cover that
// rectangle — pass a full-screen image (tabloid-show) or one whose bounds start
// at (left, top) (the clock daemon).
func (fb *FB) WriteRect(g *image.Gray, top, left int) error {
	s := fb.screen
	b := g.Bounds()
	dy, dx := b.Dy(), b.Dx()
	if top < 0 || left < 0 || dy <= 0 || dx <= 0 ||
		top+dy > int(s.Yres) || left+dx > int(s.Xres) {
		return fmt.Errorf("WriteRect: %dx%d at (%d,%d) outside %dx%d screen",
			dx, dy, left, top, s.Xres, s.Yres)
	}
	if left < b.Min.X || top < b.Min.Y || left+dx > b.Max.X || top+dy > b.Max.Y {
		return fmt.Errorf("WriteRect: image bounds %v do not cover x[%d,%d) y[%d,%d)",
			b, left, left+dx, top, top+dy)
	}
	bytesPP := int(s.Bpp / 8)
	row := make([]byte, dx*bytesPP)
	for y := top; y < top+dy; y++ {
		for x := left; x < left+dx; x++ {
			v := g.GrayAt(x, y).Y
			p := int((x - left) * bytesPP)
			switch bytesPP {
			case 1:
				row[p] = v
			case 2: // RGB565, little endian
				binary.LittleEndian.PutUint16(row[p:], Gray565(v))
			case 4: // XRGB8888
				row[p], row[p+1], row[p+2], row[p+3] = v, v, v, 0xff
			default:
				return fmt.Errorf("unsupported framebuffer depth %d bpp", s.Bpp)
			}
		}
		offset := (int64(s.Yoffset)+int64(y))*int64(s.LineLength) + int64(left)*int64(bytesPP)
		if _, err := fb.f.WriteAt(row, offset); err != nil {
			return err
		}
	}
	return nil
}

// Update sends one EPDC update and blocks until it completes. Repaints and
// one-off refreshes use this; the ink flusher pipelines Submit/Wait instead
// so the panel never idles between updates.
func (fb *FB) Update(r Rect, waveform, mode uint32) error {
	m, err := fb.Submit(r, waveform, mode)
	if err != nil {
		return err
	}
	fb.Wait(m)
	return nil
}

// Submit sends one EPDC update and returns its completion marker without
// waiting. The marker cycles per update so Wait blocks on THIS update: with
// a fixed marker the EPDC reports a collision and the wait returns
// immediately, flooding the panel queue.
func (fb *FB) Submit(r Rect, waveform, mode uint32) (uint32, error) {
	fb.mu.Lock()
	defer fb.mu.Unlock()
	if fb.marker == 0 {
		fb.marker = 1
	}
	m := fb.marker
	fb.marker++
	if fb.marker == 0 {
		fb.marker = 1
	}
	upd := updateData{
		UpdateRegion: mxcfbRect{
			Top:    r.Top,
			Left:   r.Left,
			Width:  r.Width,
			Height: r.Height,
		},
		WaveformMode: waveform,
		UpdateMode:   mode,
		UpdateMarker: m,
		Temp:         tempUseAmbient,
	}
	if err := ioctl(fb.f.Fd(), mxcfbSendUpdate, unsafe.Pointer(&upd)); err != nil {
		return 0, fmt.Errorf("MXCFB_SEND_UPDATE: %w", err)
	}
	return m, nil
}

// Wait blocks until the given marker's update completes. The wait's own
// error is ignored on purpose (as tabloid-show always has): transient
// marker/collision reports must not kill the daemon.
func (fb *FB) Wait(marker uint32) {
	if marker == 0 {
		return
	}
	wait := updateMarkerData{Marker: marker}
	_ = ioctl(fb.f.Fd(), mxcfbWaitForUpdateComplete, unsafe.Pointer(&wait))
}

// Gray565 maps an 8-bit grey level to the RGB565 value the EPDC driver
// expects for a neutral grey. Floor-scaled 5/6/5 bits: R=B=v*31/255,
// G=v*63/255. Gray565(0)=0x0000, Gray565(128)=0x7BEF, Gray565(255)=0xFFFF.
func Gray565(v uint8) uint16 {
	r := uint16(v) * 31 / 255
	g := uint16(v) * 63 / 255
	b := uint16(v) * 31 / 255
	return r<<11 | g<<5 | b
}

func ioctl(fd uintptr, req uintptr, arg unsafe.Pointer) error {
	_, _, errno := syscall.Syscall(syscall.SYS_IOCTL, fd, req, uintptr(arg))
	if errno != 0 {
		return errno
	}
	return nil
}

func readScreen(f *os.File) (Screen, error) {
	var v [varScreeninfoSize]byte
	var x [fixScreeninfoSize + 32]byte // slack in case of a larger fix struct
	if err := ioctl(f.Fd(), fbiogetVScreeninfo, unsafe.Pointer(&v[0])); err != nil {
		return Screen{}, fmt.Errorf("FBIOGET_VSCREENINFO: %w", err)
	}
	if err := ioctl(f.Fd(), fbiogetFScreeninfo, unsafe.Pointer(&x[0])); err != nil {
		return Screen{}, fmt.Errorf("FBIOGET_FSCREENINFO: %w", err)
	}
	le := binary.LittleEndian
	s := Screen{
		Xres:        le.Uint32(v[0:]),
		Yres:        le.Uint32(v[4:]),
		XresVirtual: le.Uint32(v[8:]),
		Yoffset:     le.Uint32(v[20:]),
		Bpp:         le.Uint32(v[24:]),
		LineLength:  le.Uint32(x[44:]),
	}
	if s.LineLength == 0 {
		s.LineLength = s.XresVirtual * s.Bpp / 8
	}
	return s, nil
}

// ReadRect reads the rectangle at (top, left) sized dx x dy from the
// framebuffer into a Gray image whose bounds start at (left, top), decoding
// per the screen depth. Used to save panel pixels before overwriting them
// (the notes daemon saves the calendar quadrant before turning it into a
// writing surface, and restores it on exit).
func (fb *FB) ReadRect(top, left, dx, dy int) (*image.Gray, error) {
	s := fb.screen
	if top < 0 || left < 0 || dx <= 0 || dy <= 0 ||
		top+dy > int(s.Yres) || left+dx > int(s.Xres) {
		return nil, fmt.Errorf("ReadRect: %dx%d at (%d,%d) outside %dx%d screen",
			dx, dy, left, top, s.Xres, s.Yres)
	}
	bytesPP := int(s.Bpp / 8)
	g := image.NewGray(image.Rect(left, top, left+dx, top+dy))
	row := make([]byte, dx*bytesPP)
	for y := top; y < top+dy; y++ {
		offset := (int64(s.Yoffset) + int64(y)) * int64(s.LineLength) + int64(left)*int64(bytesPP)
		if _, err := fb.f.ReadAt(row, offset); err != nil && err.Error() != "EOF" {
			return nil, err
		}
		for x := left; x < left+dx; x++ {
			p := (x - left) * bytesPP
			var v uint8
			switch bytesPP {
			case 1:
				v = row[p]
			case 2: // RGB565, little endian
				c := binary.LittleEndian.Uint16(row[p:])
				r := uint32(c>>11) & 0x1f
				gg := uint32(c>>5) & 0x3f
				b := uint32(c) & 0x1f
				v = uint8((r*210 + gg*110 + b*41) / 361)
			case 4: // XRGB8888
				v = row[p]
			default:
				return nil, fmt.Errorf("unsupported framebuffer depth %d bpp", s.Bpp)
			}
			g.SetGray(x, y, color.Gray{Y: v})
		}
	}
	return g, nil
}
