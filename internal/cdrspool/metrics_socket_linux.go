//go:build linux

package cdrspool

import (
	"errors"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"syscall"
	"time"
)

// metricsEndpoint prepares a separate Unix stream listener. The launcher owns
// Serve and Shutdown. During spool shutdown scrapes can return 503 until the
// launcher stops the HTTP server.
func (supervisor *admissionSupervisor) metricsEndpoint(path string, shared bool, journal EVIConfig) (*http.Server, *net.UnixListener, error) {
	mode, gid := os.FileMode(0600), -1
	if shared {
		if !filepath.IsAbs(path) || path != filepath.Clean(path) {
			return nil, nil, ErrInvalid
		}
		dir, err := os.Lstat(filepath.Dir(path))
		if err != nil {
			return nil, nil, err
		}
		stat := dir.Sys().(*syscall.Stat_t)
		permissions := dir.Mode().Perm()
		if !dir.IsDir() || (permissions != 0700 && permissions != 0750) ||
			stat.Uid != uint32(os.Geteuid()) || stat.Gid != uint32(os.Getegid()) {
			return nil, nil, errors.New("CDR metrics directory must use the service UID and the dedicated group")
		}
		if permissions == 0700 {
			if err := os.Chmod(filepath.Dir(path), 0750); err != nil {
				return nil, nil, err
			}
		}
		mode, gid = 0660, int(stat.Gid)
	} else if err := checkPrivateSocketDirectory(path); err != nil {
		return nil, nil, err
	}
	const network = "unix"
	listener, err := net.ListenUnix(network, &net.UnixAddr{Name: path, Net: network})
	if err != nil {
		return nil, nil, err
	}
	if gid >= 0 {
		if err := os.Chown(path, -1, gid); err != nil {
			return nil, nil, errors.Join(err, listener.Close())
		}
	}
	if err := os.Chmod(path, mode); err != nil {
		return nil, nil, errors.Join(err, listener.Close())
	}

	mux := http.NewServeMux()
	mux.HandleFunc("GET "+journalFrameCapabilityRoute, func(w http.ResponseWriter, _ *http.Request) {
		supervisor.serveJournalFrameCapability(w, journal)
	})
	mux.HandleFunc("GET "+routingProvenanceCapabilityRoute, func(w http.ResponseWriter, _ *http.Request) {
		supervisor.serveRoutingJournalCapability(w, "r2")
	})
	mux.HandleFunc("GET "+routingEvaluationCapabilityRoute, func(w http.ResponseWriter, _ *http.Request) {
		supervisor.serveRoutingJournalCapability(w, "r3")
	})
	mux.HandleFunc("GET "+routingRelayAffinityCapabilityRoute, func(w http.ResponseWriter, _ *http.Request) {
		supervisor.serveRoutingJournalCapability(w, "r4")
	})
	mux.HandleFunc("GET "+mediaCodecsCapabilityRoute, func(w http.ResponseWriter, _ *http.Request) {
		supervisor.serveRoutingJournalCapability(w, "m3")
	})
	mux.HandleFunc("GET "+mediaRefusalCapabilityRoute, func(w http.ResponseWriter, _ *http.Request) {
		supervisor.serveRoutingJournalCapability(w, "mf1")
	})
	mux.HandleFunc("GET /metrics", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		sample, err := supervisor.prometheusMetrics()
		if err != nil {
			http.Error(w, "CDR metrics unavailable", http.StatusServiceUnavailable)
			return
		}
		w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
		_, _ = io.WriteString(w, sample)
	})
	mux.HandleFunc("GET /routing/metrics", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		if supervisor.routing == nil {
			http.Error(w, "Routing Trace metrics unavailable", http.StatusServiceUnavailable)
			return
		}
		w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
		_, _ = io.WriteString(w, supervisor.routing.render(time.Now()))
	})
	server := &http.Server{
		Handler:        mux,
		ReadTimeout:    2 * time.Second,
		WriteTimeout:   2 * time.Second,
		IdleTimeout:    5 * time.Second,
		MaxHeaderBytes: 8 << 10,
	}
	return server, listener, nil
}
