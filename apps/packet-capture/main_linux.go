//go:build linux

package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	"golang.org/x/sys/unix"
)

const (
	configFile     = "/etc/luminor/sbc/packet-capture.json"
	configDir      = "/etc/luminor/sbc"
	stateDirectory = "/var/lib/luminor-packet-capture"
	socketPath     = "/run/luminor-packet-capture/control.sock"
	baseURL        = "/v1/packet-captures"
)

func decode(reader io.Reader, dest any) error {
	d := json.NewDecoder(reader)
	d.DisallowUnknownFields()
	if err := d.Decode(dest); err != nil {
		return err
	}
	if err := d.Decode(new(any)); err != io.EOF {
		return errors.New("JSON adicional")
	}
	return nil
}

func policyFile() (*os.File, error) {
	f, err := os.OpenFile(configFile, os.O_RDONLY|unix.O_NOFOLLOW|unix.O_NONBLOCK, 0)
	if err != nil {
		return nil, errPolicy
	}
	info, err := f.Stat()
	if err == nil && info.Mode().IsRegular() && info.Mode().Perm()&0022 == 0 && info.Size() < 65_537 {
		if stat, ok := info.Sys().(*syscall.Stat_t); ok && stat.Uid == 0 && stat.Nlink == 1 {
			return f, nil
		}
	}
	f.Close()
	return nil, errPolicy
}

type requester struct {
	owner int64
	full  bool
}

func authorized(r *http.Request) (requester, error) {
	owner, err := strconv.ParseInt(r.Header.Get("X-Luminor-Capture-Owner"), 10, 64)
	if err != nil || owner <= 0 {
		return requester{}, errPermission
	}
	return requester{owner, r.Header.Get("X-Luminor-Capture-Full") == "1"}, nil
}

func (a requester) allows(r record) bool {
	return a.full || (!restricted(r.Profile) && r.Interface != "any")
}

func response(w http.ResponseWriter, status int, output any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	if output != nil {
		_ = json.NewEncoder(w).Encode(output)
	}
}

func fail(w http.ResponseWriter, err error) {
	status := http.StatusUnprocessableEntity
	switch {
	case errors.Is(err, errPermission):
		status = http.StatusForbidden
	case errors.Is(err, errMissing):
		status = http.StatusNotFound
	case errors.Is(err, errConflict):
		status = http.StatusConflict
	case errors.Is(err, errPolicy):
		status = http.StatusServiceUnavailable
	case errors.Is(err, errStorage):
		status = http.StatusInsufficientStorage
	}
	response(w, status, map[string]string{"error": err.Error()})
}

func handler(s *captureStore) http.Handler {
	mux := http.NewServeMux()
	serve := func(pattern string, operation func(http.ResponseWriter, *http.Request, requester)) {
		mux.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
			a, err := authorized(r)
			if err != nil {
				fail(w, err)
				return
			}
			if id := r.PathValue("id"); id != "" && !captureID.MatchString(id) {
				fail(w, errMissing)
				return
			}
			operation(w, r, a)
		})
	}
	serve("GET "+baseURL+"/options", func(w http.ResponseWriter, r *http.Request, a requester) {
		if err := s.p.verifyConfig(configDir); err != nil {
			fail(w, err)
			return
		}
		interfaces, active, err := s.p.interfaces()
		if err != nil {
			fail(w, err)
			return
		}
		available := make([]string, 0)
		for _, profile := range profiles {
			if (!a.full && restricted(profile)) || (profile == "general" && !s.p.AllowGeneral) {
				continue
			}
			for _, binds := range active {
				if _, err := profileExpression(profile, binds); err == nil {
					available = append(available, profile)
					break
				}
			}
		}
		if s.p.AllowAny && a.full {
			interfaces = append(interfaces, networkInterface{Name: "any", Up: len(active) > 0, Addresses: []string{}})
		}
		response(w, http.StatusOK, map[string]any{
			"node": s.p.Node, "interfaces": interfaces, "profiles": available, "allow_full": a.full,
			"limits": map[string]any{"default_seconds": s.p.DefaultSeconds, "max_seconds": s.p.MaxSeconds,
				"default_bytes": s.p.DefaultBytes, "max_bytes": s.p.MaxBytes, "retention_seconds": s.p.RetentionSeconds, "total_bytes": s.p.TotalBytes},
		})
	})
	serve("GET "+baseURL, func(w http.ResponseWriter, r *http.Request, a requester) {
		items := s.list(a.owner)
		visible := items[:0]
		for _, item := range items {
			if a.allows(item) {
				visible = append(visible, item)
			}
		}
		response(w, http.StatusOK, map[string]any{"captures": visible})
	})
	serve("GET "+baseURL+"/metrics", func(w http.ResponseWriter, r *http.Request, a requester) {
		if !a.full {
			fail(w, errPermission)
			return
		}
		metrics := storeMetrics(s)
		w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
		w.Header().Set("Cache-Control", "no-store")
		_, _ = io.WriteString(w, metrics)
	})
	serve("POST "+baseURL, func(w http.ResponseWriter, r *http.Request, a requester) {
		var req captureRequest
		if err := decode(http.MaxBytesReader(w, r.Body, 4096), &req); err != nil {
			fail(w, errors.New("requisição de captura inválida"))
			return
		}
		if err := s.p.verifyConfig(configDir); err != nil {
			fail(w, err)
			return
		}
		_, active, err := s.p.interfaces()
		if err != nil {
			fail(w, err)
			return
		}
		expression, err := s.p.expression(&req, a.full, active)
		if err != nil {
			fail(w, err)
			return
		}
		item, err := s.start(a.owner, req, expression)
		if err != nil {
			fail(w, err)
			return
		}
		response(w, http.StatusAccepted, item)
	})
	serve("GET "+baseURL+"/{id}", func(w http.ResponseWriter, r *http.Request, a requester) {
		item, err := s.get(a.owner, r.PathValue("id"))
		if err != nil {
			fail(w, err)
			return
		}
		if !a.allows(item) {
			fail(w, errPermission)
			return
		}
		response(w, http.StatusOK, item)
	})
	serve("POST "+baseURL+"/{id}/stop", func(w http.ResponseWriter, r *http.Request, a requester) {
		item, err := s.stop(a.owner, r.PathValue("id"))
		if err != nil {
			fail(w, err)
			return
		}
		response(w, http.StatusOK, item)
	})
	serve("DELETE "+baseURL+"/{id}", func(w http.ResponseWriter, r *http.Request, a requester) {
		if err := s.delete(a.owner, r.PathValue("id")); err != nil {
			fail(w, err)
			return
		}
		response(w, http.StatusNoContent, nil)
	})
	serve("GET "+baseURL+"/{id}/download", func(w http.ResponseWriter, r *http.Request, a requester) {
		if err := s.p.verifyConfig(configDir); err != nil {
			fail(w, err)
			return
		}
		f, meta, err := s.download(a.owner, a.full, r.PathValue("id"))
		if err != nil {
			fail(w, err)
			return
		}
		defer s.releaseDownload(meta.ID)
		defer f.Close()
		w.Header().Set("Content-Type", "application/vnd.tcpdump.pcap")
		w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="capture-%s.pcap"`, meta.ID))
		w.Header().Set("Content-Length", strconv.FormatInt(meta.Size, 10))
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.WriteHeader(http.StatusOK)
		if written, err := io.CopyN(w, f, meta.Size); err == nil && written == meta.Size {
			audit("downloaded", meta)
		}
	})
	return mux
}

func storeMetrics(store *captureStore) string {
	store.mu.Lock()
	defer store.mu.Unlock()
	counts, limits := make(map[string]int), make(map[string]int)
	var storage, dropped int64
	for _, record := range store.records {
		counts[record.Status]++
		limits[record.Reason]++
		if record.Downloadable || record.Status == "running" || record.Status == "stopping" {
			storage += record.Size
		}
		if record.Dropped != nil {
			dropped += *record.Dropped
		}
	}
	var out strings.Builder
	active := 0
	if store.active != nil {
		active = 1
	}
	fmt.Fprintf(&out, "# TYPE luminor_packet_capture_active gauge\nluminor_packet_capture_active %d\n", active)
	fmt.Fprintf(&out, "# TYPE luminor_packet_capture_storage_bytes gauge\nluminor_packet_capture_storage_bytes %d\n", storage)
	fmt.Fprintf(&out, "# TYPE luminor_packet_capture_dropped_retained gauge\nluminor_packet_capture_dropped_retained %d\n", dropped)
	out.WriteString("# TYPE luminor_packet_capture_retained gauge\n")
	for _, status := range []string{"completed", "failed", "cancelled", "expired"} {
		fmt.Fprintf(&out, "luminor_packet_capture_retained{state=%q} %d\n", status, counts[status])
	}
	out.WriteString("# TYPE luminor_packet_capture_limit_retained gauge\n")
	for _, reason := range []string{"time_limit", "size_limit", "disk_limit"} {
		fmt.Fprintf(&out, "luminor_packet_capture_limit_retained{reason=%q} %d\n", reason, limits[reason])
	}
	return out.String()
}

func listen() (*net.UnixListener, error) {
	// This directory belongs exclusively to the systemd unit.
	if info, err := os.Lstat(socketPath); err == nil {
		if info.Mode()&os.ModeSocket == 0 {
			return nil, errPolicy
		}
		if err := os.Remove(socketPath); err != nil {
			return nil, err
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}
	listener, err := net.ListenUnix("unix", &net.UnixAddr{Name: socketPath, Net: "unix"})
	if err != nil {
		return nil, err
	}
	if err := os.Chmod(socketPath, 0660); err != nil {
		listener.Close()
		return nil, err
	}
	return listener, nil
}

func execute(ctx context.Context) error {
	f, err := policyFile()
	if err != nil {
		return err
	}
	p, err := readPolicy(f)
	f.Close()
	if err != nil {
		return err
	}
	store, err := openStore(stateDirectory, p)
	if err != nil {
		return err
	}
	defer store.close()
	listener, err := listen()
	if err != nil {
		return err
	}
	server := &http.Server{Handler: handler(store), ReadHeaderTimeout: 3 * time.Second, ReadTimeout: 8 * time.Second,
		WriteTimeout: 2 * time.Minute, IdleTimeout: 10 * time.Second, MaxHeaderBytes: 8192}
	finished := make(chan error, 1)
	go func() { finished <- server.Serve(listener) }()
	ticker := time.NewTicker(time.Minute)
	defer ticker.Stop()
	for {
		select {
		case <-ticker.C:
			store.mu.Lock()
			store.expire(time.Now().UTC())
			store.mu.Unlock()
		case err := <-finished:
			return err
		case <-ctx.Done():
			_ = server.Close()
			store.mu.Lock()
			store.closing = true
			job := store.active
			if job != nil {
				select {
				case job.stop <- "executor_shutdown":
				default:
				}
			}
			store.mu.Unlock()
			if job != nil {
				<-job.done
			}
			return nil
		}
	}
}

func main() {
	if len(os.Args) == 2 && os.Args[1] == "--check-storage" {
		if os.Geteuid() != 0 || checkStorage() != nil {
			slog.Error("volume de captura conflita com o armazenamento protegido")
			os.Exit(1)
		}
		return
	}
	if os.Geteuid() == 0 {
		slog.Error("executor deve executar com usuário de serviço")
		os.Exit(1)
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := execute(ctx); err != nil {
		slog.Error("executor de captura indisponível", "error", err)
		os.Exit(1)
	}
}
