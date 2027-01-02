package main

import (
	"context"
	"crypto/tls"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

const listenAddress = "127.0.0.1:8080"
const maxAgentResponse = 128 << 10

type principalKey struct{}

func jsonResponse(w http.ResponseWriter, status int, data any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(data)
}

func bearerToken(r *http.Request) string {
	scheme, token, found := strings.Cut(r.Header.Get("Authorization"), " ")
	if !found || !strings.EqualFold(scheme, "Bearer") {
		return ""
	}
	return token
}

func authError(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, auth.ErrUnauthorized):
		w.Header().Set("WWW-Authenticate", `Bearer realm="Luminor SBC"`)
		jsonResponse(w, http.StatusUnauthorized, map[string]string{"error": "unauthorized"})
	case errors.Is(err, auth.ErrForbidden):
		jsonResponse(w, http.StatusForbidden, map[string]string{"error": "forbidden"})
	default:
		jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "identity service unavailable"})
	}
}

func requirePermission(store auth.Store, permission string) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
			principal, err := store.Authorize(ctx, bearerToken(r), permission)
			cancel()
			if err != nil {
				authError(w, err)
				return
			}
			next.ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), principalKey{}, principal)))
		})
	}
}

func loginHandler(store auth.Store) http.HandlerFunc {
	var mu sync.Mutex
	var next time.Time
	active := make(chan struct{}, 2)
	return func(w http.ResponseWriter, r *http.Request) {
		now := time.Now()
		mu.Lock()
		limited := now.Before(next)
		if !limited {
			next = now.Add(250 * time.Millisecond)
		}
		mu.Unlock()
		if !limited {
			select {
			case active <- struct{}{}:
				defer func() { <-active }()
			default:
				limited = true
			}
		}
		if limited {
			w.Header().Set("Retry-After", "1")
			jsonResponse(w, http.StatusTooManyRequests, map[string]string{"error": "login rate limit exceeded"})
			return
		}
		var input struct {
			Username string `json:"username"`
			Password string `json:"password"`
			OTP      string `json:"otp,omitempty"`
		}
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4096))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&input); err != nil || decoder.Decode(&struct{}{}) != io.EOF {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid login request"})
			return
		}
		password := []byte(input.Password)
		defer clear(password)
		ctx, cancel := context.WithTimeout(r.Context(), 4*time.Second)
		defer cancel()
		login, err := store.LoginWithInitialPassword(ctx, input.Username, password, input.OTP, r.TLS != nil)
		if err != nil {
			authError(w, err)
			return
		}
		jsonResponse(w, http.StatusOK, login)
	}
}

func agentRequest(ctx context.Context, client *http.Client, path string, dest any) (int, error) {
	return agentRequestWithLimit(ctx, client, path, dest, maxAgentResponse)
}

func agentRequestWithLimit(ctx context.Context, client *http.Client, path string, dest any, limit int, accepted ...int) (int, error) {
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://localhost"+path, nil)
	if err != nil {
		return 0, err
	}
	response, err := client.Do(request)
	if err != nil {
		return 0, err
	}
	defer response.Body.Close()
	allowed := response.StatusCode == http.StatusOK || response.StatusCode == http.StatusServiceUnavailable
	for _, status := range accepted {
		allowed = allowed || response.StatusCode == status
	}
	if !allowed {
		return 0, fmt.Errorf("unexpected agent HTTP status: %d", response.StatusCode)
	}
	body, err := io.ReadAll(io.LimitReader(response.Body, int64(limit)+1))
	if err != nil {
		return 0, err
	}
	if len(body) > limit {
		return 0, errors.New("agent response exceeded the allowed size")
	}
	if err := json.Unmarshal(body, dest); err != nil {
		return 0, err
	}
	return response.StatusCode, nil
}

func routes(client *http.Client, store auth.Store, shutdown context.Context, collectors scrapeCredentials) http.Handler {
	router := chi.NewRouter()
	registerPacketCaptures(router, packetCaptureAPI{
		client:    newPacketCaptureClient(packetCaptureSocket),
		authorize: store.Authorize,
		shutdown:  shutdown,
		audit: func(ctx context.Context, actor int64, id, event string) error {
			if store.Pool == nil {
				return errors.New("identity database unavailable")
			}
			_, err := store.Pool.Exec(ctx, `
				INSERT INTO luminor.audit_events (actor_id, packet_capture_id, event_type)
				VALUES (NULLIF($1::bigint, 0), NULLIF($2::text, ''), $3)`, actor, id, event)
			return err
		},
	})
	registerConfiguration(router, client, store)
	registerSIPRegistrations(router, newControlSocketClient(registrationSocket, 0), store)
	registerNetworkConfiguration(router, client, newPacketCaptureClient(networkExecutorSocket), requirePermission(store, "network:read"))
	registerUsers(router.With(requirePermission(store, "users:manage")), store)
	registerSIPTraces(router.With(requirePermission(store, "siptrace:read")), store.Pool)
	registerCallIntelligence(router.With(requirePermission(store, "siptrace:read")), store.Pool)
	registerSIPSessions(router, client, store)
	router.With(requirePermission(store, "siptrace:read")).
		Get("/api/v1/call-intelligence/routing-admissions", routingAdmissions(store.Pool))
	router.With(requirePermission(store, "siptrace:read"), requirePermission(store, "system:read")).
		Get("/api/v1/call-intelligence/calls/incidents", callIntelligenceIncidents(store.Pool, client))
	registerTOTP(router.With(requirePermission(store, "")), store)
	router.Post("/api/v1/auth/login", loginHandler(store))
	router.Post("/api/v1/auth/initial-password", initialPasswordHandler(store))
	router.Post("/api/v1/auth/logout", func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		token := bearerToken(r)
		if err := store.Revoke(ctx, token); err != nil {
			authError(w, err)
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(http.StatusNoContent)
	})
	engineReport := func(requireHealthy bool) http.HandlerFunc {
		return func(w http.ResponseWriter, r *http.Request) {
			var report system.Report
			agentStatus, err := agentRequest(r.Context(), client, "/v1/health", &report)
			if err != nil || report.Healthy == nil || len(report.Units) != 2 ||
				*report.Healthy != (agentStatus == http.StatusOK) {
				jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "engine status unavailable"})
				return
			}
			status := http.StatusOK
			if requireHealthy && !*report.Healthy {
				status = http.StatusServiceUnavailable
			}
			jsonResponse(w, status, report)
		}
	}
	systemRead := router.With(requirePermission(store, "system:read"))
	systemRead.Get("/api/v1/system/status", engineReport(false))
	systemRead.Get("/api/v1/system/health", engineReport(true))
	systemRead.Get("/api/v1/system/health/history", healthHistory(client))
	if collectors.overview != nil {
		systemRead.Get("/api/v1/system/overview", collectors.overview.handle(store))
	}
	sipScrape := sipMetrics(client)
	router.Get("/api/v1/sip/metrics", collectors.sip.allowScrape(sipScrape, requirePermission(store, "system:read")(sipScrape)))
	networkPermission := requirePermission(store, "network:read")
	router.With(networkPermission).Get("/api/v1/network/interfaces", func(w http.ResponseWriter, r *http.Request) {
		var inventory network.Inventory
		status, err := agentRequest(r.Context(), client, "/v1/network/interfaces", &inventory)
		if err != nil || status != http.StatusOK || inventory.Interfaces == nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "network inventory unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, inventory)
	})
	linuxScrape := linuxMetrics(client)
	router.Get("/api/v1/system/metrics", collectors.system.allowScrape(linuxScrape, networkPermission(linuxScrape)))
	collectionScrape := collectionMetrics(client)
	router.Get("/api/v1/system/collection/metrics", collectors.collection.allowScrape(collectionScrape, requirePermission(store, "system:read")(collectionScrape)))
	router.Get("/api/v1/cdr/metrics", collectors.cdr.credential.allowScrape(collectors.cdr, requirePermission(store, "system:read")(collectors.cdr)))
	routingMetrics := http.HandlerFunc(collectors.cdr.serveRouting)
	router.Get("/api/v1/cdr/routing/metrics", collectors.cdr.credential.allowScrape(routingMetrics, requirePermission(store, "system:read")(routingMetrics)))
	mediaPermission := requirePermission(store, "media:read")
	mediaRead := router.With(mediaPermission)
	mediaRead.Get("/api/v1/media/transcoding/instances", func(w http.ResponseWriter, r *http.Request) {
		var report system.TranscodingReport
		status, err := agentRequest(r.Context(), client, "/v1/media/transcoding/instances", &report)
		if err != nil || status != http.StatusOK || len(report.Instances) != 2 {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "transcoding instance status unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, report)
	})
	scrape := mediaMetrics(client)
	router.Get("/api/v1/media/metrics", collectors.media.allowScrape(scrape, mediaPermission(scrape)))
	router.Get("/api/v1/media/metrics/stream", mediaStream(client, store.Authorize, shutdown, mediaSampleInterval))
	mediaRead.Get("/api/v1/media/relays", func(w http.ResponseWriter, r *http.Request) {
		var inventory []media.RelayInventory
		status, err := agentRequest(r.Context(), client, "/v1/media/relays", &inventory)
		if err != nil || status != http.StatusOK || len(inventory) < 1 || len(inventory) > 2 {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "media relay inventory unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, inventory)
	})
	mediaRead.Get("/api/v1/media/sessions", func(w http.ResponseWriter, r *http.Request) {
		var sessions media.SessionList
		status, err := agentRequest(r.Context(), client, "/v1/media/sessions", &sessions)
		if err != nil || status != http.StatusOK || sessions.Calls == nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "media sessions unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, sessions)
	})
	return router
}

func newConsoleHTTPServer(handler http.Handler) *http.Server {
	return &http.Server{
		Handler:           handler,
		ReadHeaderTimeout: 2 * time.Second,
		ReadTimeout:       4 * time.Second,
		WriteTimeout:      12 * time.Second,
		IdleTimeout:       15 * time.Second,
		MaxHeaderBytes:    8 << 10,
		TLSConfig: &tls.Config{
			MinVersion: tls.VersionTLS12,
			// Serve can initialize the protocol handlers before ServeTLS runs.
			NextProtos: []string{"h2", "http/1.1"},
		},
	}
}

func serve(ctx context.Context, socket string, store auth.Store, webDirectory string, collectors scrapeCredentials, management managementTLS) error {
	transition, err := loadNetworkTransitionTLS(management, os.Getenv("LUMINOR_ALPHA_MANAGEMENT_TRANSITION_ADDRESS"))
	if err != nil {
		return err
	}
	transport := &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			return (&net.Dialer{Timeout: time.Second}).DialContext(ctx, "unix", socket)
		},
		MaxConnsPerHost: 8,
		IdleConnTimeout: 10 * time.Second,
	}
	defer transport.CloseIdleConnections()
	client := &http.Client{
		Transport: transport,
		Timeout:   5 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
	collectors.overview = &overviewHistory{}
	handler := routes(client, store, ctx, collectors)
	if transition.address != "" {
		serveRoutes := handler
		oldIP, _, _ := net.SplitHostPort(management.address)
		newIP, _, _ := net.SplitHostPort(transition.address)
		handler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			serveRoutes.ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), networkManagementTargetsKey{}, oldIP+" "+newIP)))
		})
	}
	if webDirectory != "" {
		root, err := openWebConsole(webDirectory)
		if err != nil {
			return err
		}
		defer root.Close()
		handler = withWebConsole(handler, root)
	}
	listener, err := net.Listen("tcp4", listenAddress)
	if err != nil {
		return err
	}
	defer listener.Close()
	var tlsListener net.Listener
	if management.address != "" {
		if transition.address != "" {
			tlsListener, err = listenNetworkTransition(ctx, management.address)
		} else {
			tlsListener, err = net.Listen("tcp4", management.address)
		}
		if err != nil {
			return err
		}
		defer tlsListener.Close()
	}
	var transitionListener net.Listener
	if transition.address != "" {
		transitionListener, err = listenNetworkTransition(ctx, transition.address)
		if err != nil {
			return err
		}
		defer transitionListener.Close()
	}
	server := newConsoleHTTPServer(handler)
	overviewCtx, stopOverview := context.WithCancel(ctx)
	overviewDone := make(chan struct{})
	go func() {
		defer close(overviewDone)
		collectors.overview.collect(overviewCtx, client, store, os.Getenv("LUMINOR_SBC_OVERVIEW_INTERFACE"))
	}()
	defer func() {
		stopOverview()
		<-overviewDone
	}()
	done := make(chan error, 3)
	go func() { done <- server.Serve(listener) }()
	slog.Info("management API listening", "address", listenAddress)
	listeners := 1
	if tlsListener != nil {
		listeners++
		go func() { done <- server.ServeTLS(tlsListener, management.cert, management.key) }()
		slog.Info("management HTTPS enabled", "address", management.address)
	}
	if transitionListener != nil {
		listeners++
		go func() { done <- server.ServeTLS(transitionListener, transition.cert, transition.key) }()
		slog.Info("listener HTTPS de transição de rede habilitado", "address", transition.address)
	}
	select {
	case err := <-done:
		_ = server.Close()
		return err
	case <-ctx.Done():
		shutdown, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := server.Shutdown(shutdown); err != nil {
			_ = server.Close()
			return err
		}
		for range listeners {
			if err := <-done; !errors.Is(err, http.ErrServerClosed) {
				return err
			}
		}
		return nil
	}
}

func main() {
	credential := ""
	totpCredential := ""
	directory := os.Getenv("CREDENTIALS_DIRECTORY")
	if directory != "" {
		credential = filepath.Join(directory, "db_url")
		totpCredential = filepath.Join(directory, "totp_key")
	}
	dbPath := flag.String("db-url-file", credential, "path to the PostgreSQL connection string file")
	totpPath := flag.String("totp-key-file", totpCredential, "path to the hex-encoded TOTP encryption key")
	socket := flag.String("agent-socket", "/run/luminor-sbc-agent/control.sock", "node agent Unix socket")
	webDirectory := flag.String("web-root", "", "directory containing the static web console")
	flag.Parse()
	slog.SetDefault(slog.New(slog.NewJSONHandler(os.Stderr, nil)))
	management, err := loadManagementTLS(directory, os.Getenv("LUMINOR_ALPHA_MANAGEMENT_ADDRESS"))
	if err != nil {
		slog.Error("invalid management configuration", "error", err)
		os.Exit(1)
	}
	mediaCollector, err := loadMetricsCredential(directory, "metrics_token", metricsTokenPrefix)
	if err != nil {
		slog.Error("could not load metrics credential")
		os.Exit(1)
	}
	systemCollector, err := loadMetricsCredential(directory, "system_metrics_token", systemMetricsTokenPrefix)
	if err != nil {
		slog.Error("could not load Linux metrics credential")
		os.Exit(1)
	}
	sipCollector, err := loadMetricsCredential(directory, "sip_metrics_token", sipMetricsTokenPrefix)
	if err != nil {
		slog.Error("could not load SIP metrics credential")
		os.Exit(1)
	}
	collectionCollector, err := loadMetricsCredential(directory, "collection_metrics_token", collectionMetricsTokenPrefix)
	if err != nil {
		slog.Error("could not load collection metrics credential")
		os.Exit(1)
	}
	cdrCredential, err := loadMetricsCredential(directory, "cdr_metrics_token", cdrMetricsTokenPrefix)
	if err != nil {
		slog.Error("could not load CDR metrics credential")
		os.Exit(1)
	}
	cdrScraper, err := newCDRMetricsScraper(os.Getenv("LUMINOR_SBC_CDR_METRICS_SOCKET"), cdrCredential)
	if err != nil {
		slog.Error("invalid CDR metrics socket", "error", err)
		os.Exit(1)
	}
	raw, err := os.ReadFile(*dbPath)
	if err != nil || strings.TrimSpace(string(raw)) == "" {
		slog.Error("could not load PostgreSQL configuration")
		os.Exit(1)
	}
	keyText, err := os.ReadFile(*totpPath)
	if err != nil {
		slog.Error("could not load TOTP encryption key")
		os.Exit(1)
	}
	key, err := hex.DecodeString(strings.TrimSpace(string(keyText)))
	clear(keyText)
	if err != nil {
		slog.Error("invalid TOTP encryption key encoding")
		os.Exit(1)
	}
	totp, err := auth.NewTOTP(key)
	clear(key)
	if err != nil {
		slog.Error("invalid TOTP encryption key", "error", err)
		os.Exit(1)
	}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	config, err := pgxpool.ParseConfig(strings.TrimSpace(string(raw)))
	clear(raw)
	if err != nil {
		slog.Error("invalid PostgreSQL configuration")
		os.Exit(1)
	}
	config.MaxConns = 8
	pool, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		slog.Error("could not initialize PostgreSQL connection pool")
		os.Exit(1)
	}
	defer pool.Close()
	collectors := scrapeCredentials{media: mediaCollector, system: systemCollector, sip: sipCollector, collection: collectionCollector, cdr: cdrScraper}
	if err := serve(ctx, *socket, auth.Store{Pool: pool, TOTP: totp}, *webDirectory, collectors, management); err != nil {
		slog.Error("management API stopped", "error", err)
		os.Exit(1)
	}
}
