//go:build !linux

package main

import (
	"context"
	"net/http"
)

func startHealthMonitor(_ context.Context, directory string, _ bool) (http.HandlerFunc, func()) {
	if directory == "" {
		return nil, func() {}
	}
	return func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "health history requires Linux"})
	}, func() {}
}
