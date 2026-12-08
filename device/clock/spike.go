package main

import (
	"fmt"
	"image"
	"image/color"
	"log"
	"sort"
	"time"

	"tabloid-show/epdc"
)

// runSpike measures every candidate waveform on the real panel and leaves one
// ghosting witness band per mode on screen. It is run once by hand on the
// tablet (docs/plans Task 11); the host's default waveform is chosen from its
// timings and the bands.
//
// Timing: five updates of a 400x200 checkerboard at (100,100) per mode,
// printing `mode=<name> value=<n> elapsed=<ms> err=<e>` for each and a
// summary with min/median/max. Witness: a band per mode stacked down the left
// of the screen, driven by 20 alternations of the pattern and its inverse in
// that mode and ending on the pattern, so residual ghosting can be judged by
// eye afterwards.

const (
	spikeX, spikeY, spikeW, spikeH = 100, 100, 400, 200
	spikeBandStep                  = 250
	spikeAlternations              = 20
)

var spikeModes = []struct {
	name string
	val  uint32
}{
	{"A2", epdc.WaveA2},
	{"A2IN", epdc.WaveA2In},
	{"GL16", epdc.WaveGL16},
	{"DU", epdc.WaveDU},
	{"GC16", epdc.WaveGC16},
}

// pattern returns a 20 px checkerboard with bounds offset to (x, y), or its
// inverse; white when blank is set.
func pattern(x, y, w, h int, inv, blank bool) *image.Gray {
	img := image.NewGray(image.Rect(x, y, x+w, y+h))
	for py := y; py < y+h; py++ {
		for px := x; px < x+w; px++ {
			v := uint8(255)
			if !blank && ((px-x)/20+(py-y)/20)%2 == 0 {
				v = 0
			}
			if inv {
				v = 255 - v
			}
			img.SetGray(px, py, color.Gray{v})
		}
	}
	return img
}

func sendRect(fb *epdc.FB, r epdc.Rect, img *image.Gray, waveform uint32) error {
	if err := fb.WriteRect(img, int(r.Top), int(r.Left)); err != nil {
		return err
	}
	return fb.Update(r, waveform, epdc.ModePartial)
}

func summary(name string, times []time.Duration, errs int) {
	if len(times) == 0 {
		fmt.Printf("summary mode=%s updates=0\n", name)
		return
	}
	sorted := append([]time.Duration(nil), times...)
	sort.Slice(sorted, func(i, j int) bool { return sorted[i] < sorted[j] })
	fmt.Printf("summary mode=%s updates=%d errors=%d min=%dms median=%dms max=%dms\n",
		name, len(times), errs, sorted[0].Milliseconds(),
		sorted[len(sorted)/2].Milliseconds(), sorted[len(sorted)-1].Milliseconds())
}

func runSpike(fbPath string) int {
	fb, err := epdc.Open(fbPath)
	if err != nil {
		log.Printf("open %s: %v", fbPath, err)
		return 1
	}
	defer fb.Close()

	r := epdc.Rect{Top: spikeY, Left: spikeX, Width: spikeW, Height: spikeH}
	for _, m := range spikeModes {
		var times []time.Duration
		errs := 0
		for i := 0; i < 5; i++ {
			start := time.Now()
			err := sendRect(fb, r, pattern(spikeX, spikeY, spikeW, spikeH, i%2 == 1, false), m.val)
			el := time.Since(start)
			fmt.Printf("mode=%s value=%d elapsed=%dms err=%v\n", m.name, m.val, el.Milliseconds(), err)
			times = append(times, el)
			if err != nil {
				errs++
			}
			time.Sleep(300 * time.Millisecond)
		}
		summary(m.name, times, errs)
	}

	for k, m := range spikeModes {
		bandY := spikeY + k*spikeBandStep
		br := epdc.Rect{Top: uint32(bandY), Left: spikeX, Width: spikeW, Height: spikeH}
		// A clean white start, then the alternations in this mode.
		err := sendRect(fb, br, pattern(spikeX, bandY, spikeW, spikeH, false, true), epdc.WaveGC16)
		errs := 0
		for i := 0; i < spikeAlternations; i++ {
			if e := sendRect(fb, br, pattern(spikeX, bandY, spikeW, spikeH, i%2 == 1, false), m.val); e != nil {
				errs++
			}
		}
		// End on the pattern so a white (or grey) ghost of the inverse is what
		// the eye has to find.
		if e := sendRect(fb, br, pattern(spikeX, bandY, spikeW, spikeH, false, false), m.val); e != nil && err == nil {
			err = e
		}
		fmt.Printf("witness mode=%s value=%d x=%d y=%d w=%d h=%d errors=%d err=%v\n",
			m.name, m.val, spikeX, bandY, spikeW, spikeH, errs, err)
	}
	fmt.Println("spike done — the witness bands stay on screen until the stock UI redraws")
	fmt.Println("(systemctl start xochitl, or the next push, clears them)")
	return 0
}
