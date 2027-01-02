package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"sync"
	"syscall"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
	"github.com/rafaelvalquer/Luminor_SBC/internal/sipmetrics"
	"github.com/rafaelvalquer/Luminor_SBC/internal/sipsessions"
	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

func writeJSON(w http.ResponseWriter, code int, value any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(value)
}

type collectionCounter struct {
	mu     sync.Mutex
	counts system.CollectionCounts
}

func (counter *collectionCounter) record(err error) {
	counter.mu.Lock()
	defer counter.mu.Unlock()
	counter.counts.Attempts++
	if err != nil {
		counter.counts.Failures++
	}
}

func (counter *collectionCounter) snapshot() *system.CollectionCounts {
	counter.mu.Lock()
	defer counter.mu.Unlock()
	counts := counter.counts
	return &counts
}

func statisticsHandler[T any](collect func(context.Context) (T, error), unavailable string, counter *collectionCounter) http.HandlerFunc {
	sample := make(chan struct{}, 1)
	var cached T
	var sampleErr error
	var validUntil time.Time
	return func(w http.ResponseWriter, r *http.Request) {
		select {
		case sample <- struct{}{}:
			defer func() { <-sample }()
		case <-r.Context().Done():
			return
		}
		if !time.Now().Before(validUntil) {
			// Parallel readers share one bounded sample even if its first reader disconnects.
			ctx, cancel := context.WithTimeout(context.WithoutCancel(r.Context()), time.Second)
			cached, sampleErr = collect(ctx)
			cancel()
			counter.record(sampleErr)
			validUntil = time.Now().Add(5 * time.Second)
		}
		if sampleErr != nil {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": unavailable})
			return
		}
		writeJSON(w, http.StatusOK, cached)
	}
}

func handler() http.Handler {
	return handlerWithHealth(nil, media.Reader{})
}

func handlerWithHealth(healthHistory http.HandlerFunc, mediaReader media.Reader) http.Handler {
	mux := http.NewServeMux()
	if healthHistory != nil {
		mux.HandleFunc("GET /v1/health/history", healthHistory)
	}
	mux.HandleFunc("POST /v1/config/compile", compileProfile)
	mux.HandleFunc("POST /v1/config/validate", validateProfile)
	mux.HandleFunc("POST /v1/routing/simulate", simulateProfile)
	mux.HandleFunc("POST /v1/routing/simulate-v2", simulateProfileV2)
	mux.HandleFunc("POST /v1/routing/simulate-headers", simulateHeaders)
	mux.HandleFunc("GET /v1/network/interfaces", func(w http.ResponseWriter, r *http.Request) {
		inventory, err := network.CollectInterfaces()
		if err != nil {
			slog.WarnContext(r.Context(), "network inventory unavailable", "error", err)
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "network inventory unavailable"})
			return
		}
		writeJSON(w, http.StatusOK, inventory)
	})
	mux.HandleFunc("GET /v1/network/observed", func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
		defer cancel()
		inventory, err := network.Observe(ctx)
		if err != nil {
			slog.WarnContext(ctx, "network routes unavailable", "error", err)
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "inventário de rede indisponível"})
			return
		}
		writeJSON(w, http.StatusOK, inventory)
	})
	mux.HandleFunc("GET /v1/health", func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 4*time.Second)
		defer cancel()
		report, ok := system.Inspect(ctx, true, system.SignalingUnit, system.MediaUnit)
		report.StandardNG = mediaReader.StandardHealth(ctx)
		if report.StandardNG == "unavailable" {
			ok = false
			healthy := false
			report.Healthy = &healthy
		}
		code := http.StatusOK
		if !ok {
			code = http.StatusServiceUnavailable
		}
		writeJSON(w, code, report)
	})
	mux.HandleFunc("GET /v1/media/sessions", func(w http.ResponseWriter, r *http.Request) {
		sessions, err := mediaReader.List(r.Context())
		if err != nil {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "media query unavailable"})
			return
		}
		writeJSON(w, http.StatusOK, sessions)
	})
	mux.HandleFunc("GET /v1/media/relays", func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 500*time.Millisecond)
		defer cancel()
		writeJSON(w, http.StatusOK, mediaReader.ReadRelayInventory(ctx))
	})
	mux.HandleFunc("GET /v1/media/transcoding/instances", func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
		defer cancel()
		writeJSON(w, http.StatusOK, system.InspectTranscoding(ctx))
	})
	var mediaCounter, linuxCounter, sipCounter collectionCounter
	collectSIP := os.Getenv("LUMINOR_SBC_SIP_METRICS") == "1"
	mux.HandleFunc("GET /v1/media/statistics", statisticsHandler(mediaReader.ReadStatistics, "media statistics unavailable", &mediaCounter))
	mux.HandleFunc("GET /v1/system/statistics", statisticsHandler(system.ReadLinuxStatistics, "Linux statistics unavailable", &linuxCounter))
	if collectSIP {
		mux.HandleFunc("GET /v1/sip/statistics", statisticsHandler(sipmetrics.NewLocalReader(), "SIP statistics unavailable", &sipCounter))
	}
	mux.HandleFunc("GET "+sipsessions.AgentPath, sipSessionsHandler(sipsessions.NewReader().ReadPage))
	mux.HandleFunc("GET /v1/system/collection/statistics", func(w http.ResponseWriter, _ *http.Request) {
		sample := system.CollectionStatistics{Media: mediaCounter.snapshot(), Linux: linuxCounter.snapshot()}
		if collectSIP {
			sample.SIP = sipCounter.snapshot()
		}
		writeJSON(w, http.StatusOK, sample)
	})
	queries := make(chan struct{}, 8)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case queries <- struct{}{}:
			defer func() { <-queries }()
			mux.ServeHTTP(w, r)
		default:
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "agent busy"})
		}
	})
}

func run(ctx context.Context, socket string, standardNGPort uint) error {
	if standardNGPort > 65535 {
		return fmt.Errorf("invalid Standard RTPengine NG port %d", standardNGPort)
	}
	mediaReader, err := media.NewReader(uint16(standardNGPort))
	if err != nil {
		return err
	}
	listener, err := net.ListenUnix("unix", &net.UnixAddr{Name: socket, Net: "unix"})
	if err != nil {
		return err
	}
	defer listener.Close()
	if err := os.Chmod(socket, 0660); err != nil {
		return err
	}
	healthHistory, stopHealth := startHealthMonitor(ctx, os.Getenv("LUMINOR_SBC_HEALTH_STATE_DIR"), os.Getenv("LUMINOR_SBC_SIP_METRICS") == "1")
	defer stopHealth()
	server := &http.Server{
		Handler:           handlerWithHealth(healthHistory, mediaReader),
		ReadHeaderTimeout: 2 * time.Second,
		ReadTimeout:       4 * time.Second,
		WriteTimeout:      6 * time.Second,
		IdleTimeout:       10 * time.Second,
		MaxHeaderBytes:    8 << 10,
	}
	done := make(chan error, 1)
	go func() { done <- server.Serve(listener) }()
	slog.Info("node agent listening", "socket", socket)
	select {
	case err := <-done:
		return err
	case <-ctx.Done():
		shutdown, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := server.Shutdown(shutdown); err != nil {
			_ = server.Close()
			return err
		}
		if err := <-done; !errors.Is(err, http.ErrServerClosed) {
			return err
		}
		return nil
	}
}

func main() {
	socket := flag.String("socket", "/run/luminor-sbc-agent/control.sock", "local Unix socket path")
	inventoryVersion := flag.Bool("sip-inventory-version", false, "report the SIP inventory protocol capability")
	var standardNGDefault uint
	if os.Getenv("LUMINOR_W2_STANDARD_AFFINITY") == "1" {
		standardNGDefault = 2224
	}
	standardNGPort := flag.Uint("standard-ng-port", standardNGDefault, "loopback NG port of the additional Standard RTPengine, or zero")
	flag.Parse()
	if *inventoryVersion {
		fmt.Println(sipsessions.Capability)
		return
	}
	slog.SetDefault(slog.New(slog.NewJSONHandler(os.Stderr, nil)))
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	if err := run(ctx, *socket, *standardNGPort); err != nil {
		slog.Error("node agent stopped", "error", err)
		os.Exit(1)
	}
}
