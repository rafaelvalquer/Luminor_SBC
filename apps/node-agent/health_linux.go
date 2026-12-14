package main

import (
	"context"
	"log/slog"
	"net/http"
	"sync/atomic"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

func startHealthMonitor(ctx context.Context, directory string) (http.HandlerFunc, func()) {
	if directory == "" {
		return nil, func() {}
	}
	ctx, cancel := context.WithCancel(ctx)
	finished := make(chan struct{})
	var ready atomic.Pointer[system.HealthMonitor]
	go func() {
		defer close(finished)
		monitor, err := system.OpenHealthMonitor(directory)
		if err != nil {
			slog.Warn("health history could not start")
			return
		}
		defer func() {
			if monitor.Close() != nil {
				slog.Warn("health history could not close its state")
			}
		}()
		ready.Store(monitor)
		monitor.Run(ctx)
	}()
	return func(w http.ResponseWriter, _ *http.Request) {
			monitor := ready.Load()
			if monitor == nil {
				writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "health history unavailable"})
				return
			}
			writeJSON(w, http.StatusOK, monitor.Snapshot(time.Now()))
		}, func() {
			cancel()
			select {
			case <-finished:
			case <-time.After(time.Second):
				slog.Warn("health history is still shutting down")
			}
		}
}
