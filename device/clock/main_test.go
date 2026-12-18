package main

import (
	"testing"
	"time"
)


func TestBatteryTickMinutes(t *testing.T) {
	// implicit legacy bool: true -> 1
	c := clockCfg{TickOnBattery: true}
	if got := c.batteryTickMinutes(); got != 1 {
		t.Fatalf("legacy true -> %d, want 1", got)
	}
	c = clockCfg{}
	if got := c.batteryTickMinutes(); got != 0 {
		t.Fatalf("legacy false -> %d, want 0", got)
	}
	// explicit N wins
	c = clockCfg{TickOnBattery: true, BatteryTickMinutes: 15}
	if got := c.batteryTickMinutes(); got != 15 {
		t.Fatalf("explicit 15 -> %d: %d", got, 15)
	}
}

func TestBatteryInWindow(t *testing.T) {
	at := func(h, m int) time.Time { return time.Date(2026, 12, 16, h, m, 0, 0, time.UTC) }
	if !batteryInWindow(at(12, 0), 15) { t.Fatal("12:00 must be a 15-min window") }
	if !batteryInWindow(at(12, 15), 15) { t.Fatal("12:15 must be a 15-min window") }
	if batteryInWindow(at(12, 5), 15) { t.Fatal("12:05 is not a 15-min window") }
	if batteryInWindow(at(12, 0), 0) { t.Fatal("0 minutes means never") }
}
