// tabloid-show draws a PNG on the reMarkable 1 e-ink screen.
//
// It writes the image into the Linux framebuffer (/dev/fb0) and then asks the
// i.MX EPDC driver for a full-screen GC16 (16-grey) refresh. It changes
// nothing else on the tablet: no files outside its own folder, no services.
// The caller is expected to stop xochitl first so it does not draw over us.
//
// Usage:
//
//	tabloid-show [-fb /dev/fb0] image.png
//	tabloid-show -info
package main

import (
	"flag"
	"fmt"
	"image"
	"image/color"
	"image/draw"
	_ "image/jpeg"
	_ "image/png"
	"os"

	"tabloid-show/epdc"
)

// fit places img on a white canvas of the screen size, centred, without scaling.
func fit(img image.Image, w, h int) *image.Gray {
	out := image.NewGray(image.Rect(0, 0, w, h))
	draw.Draw(out, out.Bounds(), image.White, image.Point{}, draw.Src)
	b := img.Bounds()
	off := image.Pt((w-b.Dx())/2, (h-b.Dy())/2)
	draw.Draw(out, b.Sub(b.Min).Add(off), img, b.Min, draw.Src)
	return out
}

func toGray(img image.Image) *image.Gray {
	b := img.Bounds()
	g := image.NewGray(b)
	for y := b.Min.Y; y < b.Max.Y; y++ {
		for x := b.Min.X; x < b.Max.X; x++ {
			g.Set(x, y, color.GrayModel.Convert(img.At(x, y)))
		}
	}
	return g
}

func main() {
	fbPath := flag.String("fb", "/dev/fb0", "framebuffer device")
	info := flag.Bool("info", false, "print framebuffer geometry and exit")
	flag.Parse()

	fb, err := epdc.Open(*fbPath)
	if err != nil {
		fail(err)
	}
	defer fb.Close()
	s := fb.Info()
	if *info {
		fmt.Printf("xres=%d yres=%d xres_virtual=%d yoffset=%d bpp=%d line_length=%d\n",
			s.Xres, s.Yres, s.XresVirtual, s.Yoffset, s.Bpp, s.LineLength)
		return
	}
	if flag.NArg() != 1 {
		fmt.Fprintln(os.Stderr, "usage: tabloid-show [-fb /dev/fb0] image.png | -info")
		os.Exit(2)
	}
	switch s.Bpp {
	case 8, 16, 32:
	default:
		fail(fmt.Errorf("unsupported framebuffer depth %d bpp", s.Bpp))
	}

	in, err := os.Open(flag.Arg(0))
	if err != nil {
		fail(err)
	}
	img, _, err := image.Decode(in)
	in.Close()
	if err != nil {
		fail(fmt.Errorf("decode %s: %w", flag.Arg(0), err))
	}
	g, ok := img.(*image.Gray)
	if !ok || g.Bounds() != image.Rect(0, 0, int(s.Xres), int(s.Yres)) {
		g = fit(toGray(img), int(s.Xres), int(s.Yres))
	}

	if err := fb.WriteRect(g, 0, 0); err != nil {
		fail(fmt.Errorf("write framebuffer: %w", err))
	}

	if err := fb.Update(epdc.Rect{Width: s.Xres, Height: s.Yres}, epdc.WaveGC16, epdc.ModeFull); err != nil {
		fail(err)
	}
	fmt.Println("ok")
}

func fail(err error) {
	fmt.Fprintln(os.Stderr, "tabloid-show:", err)
	os.Exit(1)
}
