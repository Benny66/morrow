//go:build darwin

package main

import "testing"

func TestParsePetCursorLine(t *testing.T) {
	cases := []struct {
		line string
		x    float64
		y    float64
		ok   bool
	}{
		{"620.0 410.0", 620, 410, true},
		{"-148.6 -632.0\n", -148.6, -632.0, true},
		{"0 0", 0, 0, true},
		{"", 0, 0, false},
		{"620.0", 0, 0, false},
		{"620.0 410.0 1", 0, 0, false},
		{"abc 410.0", 0, 0, false},
		{"NaN 410.0", 0, 0, false},
	}
	for _, tc := range cases {
		x, y, ok := parsePetCursorLine(tc.line)
		if ok != tc.ok || (ok && (x != tc.x || y != tc.y)) {
			t.Errorf("parsePetCursorLine(%q) = (%v, %v, %v)，期望 (%v, %v, %v)", tc.line, x, y, ok, tc.x, tc.y, tc.ok)
		}
	}
}

func TestClampUnitFloat(t *testing.T) {
	cases := []struct{ in, want float64 }{
		{-2, -1}, {-0.5, -0.5}, {0, 0}, {0.25, 0.25}, {3, 1},
	}
	for _, tc := range cases {
		if got := clampUnitFloat(tc.in); got != tc.want {
			t.Errorf("clampUnitFloat(%v) = %v，期望 %v", tc.in, got, tc.want)
		}
	}
}
