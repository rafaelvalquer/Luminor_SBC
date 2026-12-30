package main

import (
	"context"
	"log/slog"
	"net/http"
	"os"
	"sync/atomic"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/sipmetrics"
	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

func startHealthMonitor(ctx context.Context, directory string, collectSIP bool) (http.HandlerFunc, func()) {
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
		if os.Getenv("LUMINOR_W2_STANDARD_AFFINITY") == "1" {
			if err := monitor.EnableStandardMedia(); err != nil {
				slog.Warn("Standard media health persistence unavailable", "error", err)
			}
		}
		if node := os.Getenv("LUMINOR_SBC_HEALTH_NODE"); node != "" {
			if err := monitor.EnableOperations(node); err != nil {
				slog.Warn("operational health persistence unavailable", "error", err)
			}
		}
		ready.Store(monitor)
		var sipProbe func(context.Context) error
		if collectSIP {
			read := sipmetrics.NewLocalReader()
			sipProbe = func(ctx context.Context) error {
				_, err := read(ctx)
				return err
			}
		}
		policy, err := system.ParseHealthPolicy(os.Getenv("LUMINOR_SBC_HEALTH_FAILURE_SAMPLES"),
			os.Getenv("LUMINOR_SBC_HEALTH_RECOVERY_SAMPLES"), os.Getenv("LUMINOR_SBC_HEALTH_WINDOW_SECONDS"))
		if err != nil {
			slog.Warn("health policy could not start", "error", err)
			monitor.Run(ctx, sipProbe, nil)
			return
		}
		monitor.Run(ctx, sipProbe, &policy)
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
