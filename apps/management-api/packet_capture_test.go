package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/go-chi/chi/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

const captureFixtureID = "1234567890abcdef1234567890abcdef"

type captureTestRoundTrip func(*http.Request) (*http.Response, error)

func (roundTrip captureTestRoundTrip) RoundTrip(r *http.Request) (*http.Response, error) {
	return roundTrip(r)
}

type captureAuditEvent struct {
	actor int64
	id    string
	event string
}

func newCaptureFixture(t *testing.T, transport captureTestRoundTrip, allow ...string) (http.Handler, *[]captureAuditEvent) {
	t.Helper()
	var audit []captureAuditEvent
	router := chi.NewRouter()
	registerPacketCaptures(router, packetCaptureAPI{
		shutdown: t.Context(),
		client:   &http.Client{Transport: transport},
		authorize: func(_ context.Context, token, permission string) (auth.Principal, error) {
			if token != "session" {
				return auth.Principal{}, auth.ErrUnauthorized
			}
			principal := auth.Principal{ID: 42, Username: "teste", Role: "admin"}
			for _, granted := range allow {
				if permission == "packetcapture:"+granted {
					return principal, nil
				}
			}
			return principal, auth.ErrForbidden
		},
		audit: func(_ context.Context, actor int64, id, event string) error {
			audit = append(audit, captureAuditEvent{actor, id, event})
			return nil
		},
	})
	return router, &audit
}

func invokeCapture(handler http.Handler, method, suffix, body string, credentials bool) *httptest.ResponseRecorder {
	res := httptest.NewRecorder()
	req := httptest.NewRequest(method, packetCaptureAPIPath+suffix, strings.NewReader(body))
	if credentials {
		req.Header.Set("Authorization", "Bearer session")
	}
	if body != "" {
		req.Header.Set("Content-Type", "application/json")
	}
	req.Header.Set(packetCaptureOwnerHeader, "77")
	req.Header.Set(packetCaptureFullHeader, "1")
	handler.ServeHTTP(res, req)
	return res
}

func captureFixtureResponse(code int, payload []byte) (*http.Response, error) {
	return &http.Response{
		StatusCode:    code,
		Header:        make(http.Header),
		Body:          io.NopCloser(bytes.NewReader(payload)),
		ContentLength: int64(len(payload)),
	}, nil
}

func TestPacketCaptureStartValidatesAndUsesPrincipal(t *testing.T) {
	transport := func(r *http.Request) (*http.Response, error) {
		if r.Method != http.MethodPost || r.URL.String() != "http://localhost/v1/packet-captures" ||
			r.Header.Get(packetCaptureOwnerHeader) != "42" || r.Header.Get(packetCaptureFullHeader) != "" ||
			r.Header.Get("Authorization") != "" {
			t.Fatalf("inesperado no socket: %s %s %v", r.Method, r.URL, r.Header)
		}
		var input packetCaptureRequest
		if err := json.NewDecoder(r.Body).Decode(&input); err != nil {
			t.Fatal(err)
		}
		if input.Profile != "sip" || input.Filters.CIDR != "192.0.2.0/24" {
			t.Fatalf("entrada não normalizada: %+v", input)
		}
		return captureFixtureResponse(http.StatusAccepted, []byte(fmt.Sprintf(`{"id":%q,"owner_id":42}`, captureFixtureID)))
	}
	handler, audit := newCaptureFixture(t, transport, "start")
	res := invokeCapture(handler, http.MethodPost, "", `{"node":"lab","interface":"eth0.100","filters":{"cidr":"192.0.2.7/24"}}`, true)
	if res.Code != http.StatusAccepted || !strings.Contains(res.Body.String(), captureFixtureID) {
		t.Fatalf("status=%d body=%s", res.Code, res.Body)
	}
	if len(*audit) != 2 || (*audit)[0] != (captureAuditEvent{42, "", "packetcapture.start.requested"}) ||
		(*audit)[1] != (captureAuditEvent{42, captureFixtureID, "packetcapture.created"}) {
		t.Fatalf("auditoria inesperada: %v", *audit)
	}
}

func TestPacketCaptureRejectsInvalidOrUnauthorizedRequests(t *testing.T) {
	for _, check := range []struct {
		name, method, suffix, body string
		authenticated              bool
		allow                      []string
		want                       int
	}{
		{name: "sessão ausente", method: http.MethodGet, suffix: "/options", want: 401},
		{name: "sem permissão", method: http.MethodDelete, suffix: "/" + captureFixtureID, authenticated: true, allow: []string{"read"}, want: 403},
		{name: "sem download", method: http.MethodGet, suffix: "/" + captureFixtureID + "/download", authenticated: true, allow: []string{"read"}, want: 403},
		{name: "métricas sem full", method: http.MethodGet, suffix: "/metrics", authenticated: true, allow: []string{"read"}, want: 403},
		{name: "mídia sem full", method: http.MethodPost, body: `{"node":"lab","interface":"eth0","profile":"rtp"}`, authenticated: true, allow: []string{"start"}, want: 403},
		{name: "interface any sem full", method: http.MethodPost, body: `{"node":"lab","interface":"any","profile":"sip"}`, authenticated: true, allow: []string{"start"}, want: 403},
		{name: "tipo geral sem full", method: http.MethodPost, body: `{"node":"lab","interface":"eth0","profile":"general"}`, authenticated: true, allow: []string{"start"}, want: 403},
		{name: "expressão livre", method: http.MethodPost, body: `{"node":"lab","interface":"eth0","filters":{"bpf":"port 5060"}}`, authenticated: true, allow: []string{"start", "full"}, want: 422},
		{name: "interface como flag", method: http.MethodPost, body: `{"node":"lab","interface":"-i any"}`, authenticated: true, allow: []string{"start"}, want: 422},
		{name: "IP inválido", method: http.MethodPost, body: `{"node":"lab","interface":"eth0","filters":{"source_ip":"192.0.2.1 or tcp"}}`, authenticated: true, allow: []string{"start"}, want: 422},
		{name: "IP com zona", method: http.MethodPost, body: `{"node":"lab","interface":"eth0","filters":{"source_ip":"fe80::1%eth0"}}`, authenticated: true, allow: []string{"start"}, want: 422},
		{name: "intervalo incompleto", method: http.MethodPost, body: `{"node":"lab","interface":"eth0","filters":{"port_from":2000}}`, authenticated: true, allow: []string{"start"}, want: 422},
		{name: "tamanho acima do limite", method: http.MethodPost, body: `{"node":"lab","interface":"eth0","max_bytes":500000001}`, authenticated: true, allow: []string{"start"}, want: 422},
		{name: "duração acima do limite", method: http.MethodPost, body: `{"node":"lab","interface":"eth0","duration_seconds":301}`, authenticated: true, allow: []string{"start"}, want: 422},
		{name: "JSON com caminho", method: http.MethodPost, body: `{"node":"lab","interface":"eth0","file":"../../secret"}`, authenticated: true, allow: []string{"start"}, want: 422},
		{name: "JSON excessivo", method: http.MethodPost, body: strings.Repeat(" ", packetCaptureMaxRequest) + `{"node":"lab","interface":"eth0"}`, authenticated: true, allow: []string{"start"}, want: 422},
		{name: "caminho codificado", method: http.MethodGet, suffix: "/%2e%2e%2fsecret/download", authenticated: true, allow: []string{"download"}, want: 422},
		{name: "query arbitrária", method: http.MethodGet, suffix: "?file=/etc/passwd", authenticated: true, allow: []string{"read"}, want: 422},
		{name: "método incompatível", method: http.MethodPatch, suffix: "/" + captureFixtureID, authenticated: true, allow: []string{"read"}, want: 405},
	} {
		t.Run(check.name, func(t *testing.T) {
			handler, audit := newCaptureFixture(t, func(*http.Request) (*http.Response, error) {
				t.Fatal("requisição proibida encaminhada ao executor")
				return nil, errors.New("unexpected request")
			}, check.allow...)
			res := invokeCapture(handler, check.method, check.suffix, check.body, check.authenticated)
			if res.Code != check.want {
				t.Fatalf("status=%d, esperado=%d, body=%s", res.Code, check.want, res.Body)
			}
			if check.want == 401 || check.want == 403 {
				if len(*audit) != 1 || !strings.HasSuffix((*audit)[0].event, ".denied") {
					t.Fatalf("bloqueio não auditado: %v", *audit)
				}
			}
		})
	}
}

func TestPacketCaptureMetricsRequiresFullAndLimitsOutput(t *testing.T) {
	for _, size := range []int{32, packetCaptureMaxMetrics + 1} {
		handler, _ := newCaptureFixture(t, func(req *http.Request) (*http.Response, error) {
			if req.URL.Path != "/v1/packet-captures/metrics" || req.Header.Get(packetCaptureFullHeader) != "1" {
				t.Fatalf("requisição ao executor inesperada: %s", req.URL)
			}
			return captureFixtureResponse(200, bytes.Repeat([]byte{'x'}, size))
		}, "read", "full")
		res := invokeCapture(handler, http.MethodGet, "/metrics", "", true)
		if size > packetCaptureMaxMetrics {
			if res.Code != http.StatusServiceUnavailable {
				t.Fatalf("aceitou resposta acima do limite: %d", res.Code)
			}
		} else if res.Code != http.StatusOK || res.Body.Len() != size || !strings.HasPrefix(res.Header().Get("Content-Type"), "text/plain;") {
			t.Fatalf("métricas inesperadas: %d %s %v", res.Code, res.Body, res.Header())
		}
	}
}

func TestPacketCaptureChecksOwnershipAndDoesNotForwardErrors(t *testing.T) {
	for _, check := range []struct {
		name, suffix, payload string
		upstream, want        int
	}{
		{"dono diferente no detalhe", "/" + captureFixtureID, fmt.Sprintf(`{"id":%q,"owner_id":77}`, captureFixtureID), 200, 503},
		{"dono diferente na listagem", "", fmt.Sprintf(`{"captures":[{"id":%q,"owner_id":77}]}`, captureFixtureID), 200, 503},
		{"não encontrado", "/" + captureFixtureID, `{"error":"/var/lib/private/secret.pcap"}`, 404, 404},
		{"redirecionamento", "/" + captureFixtureID, "", 302, 503},
	} {
		t.Run(check.name, func(t *testing.T) {
			handler, _ := newCaptureFixture(t, func(*http.Request) (*http.Response, error) {
				return captureFixtureResponse(check.upstream, []byte(check.payload))
			}, "read")
			res := invokeCapture(handler, http.MethodGet, check.suffix, "", true)
			if res.Code != check.want || strings.Contains(res.Body.String(), "secret") || strings.Contains(res.Body.String(), captureFixtureID) {
				t.Fatalf("status=%d body=%s", res.Code, res.Body)
			}
		})
	}
}

func TestPacketCaptureAuditsBeforeCreatingCapture(t *testing.T) {
	router := chi.NewRouter()
	registerPacketCaptures(router, packetCaptureAPI{
		shutdown: t.Context(),
		client: &http.Client{Transport: captureTestRoundTrip(func(*http.Request) (*http.Response, error) {
			t.Fatal("captura encaminhada sem auditoria")
			return nil, errors.New("unexpected request")
		})},
		authorize: func(_ context.Context, _, permission string) (auth.Principal, error) {
			principal := auth.Principal{ID: 42, Role: "admin"}
			if permission == packetCaptureFullPermission {
				return principal, auth.ErrForbidden
			}
			return principal, nil
		},
		audit: func(_ context.Context, _ int64, _, event string) error {
			if event != "packetcapture.start.requested" {
				t.Fatalf("evento inesperado: %s", event)
			}
			return errors.New("SQL indisponível")
		},
	})
	res := invokeCapture(router, http.MethodPost, "", `{"node":"lab","interface":"eth0"}`, true)
	if res.Code != http.StatusServiceUnavailable || strings.Contains(res.Body.String(), "SQL") {
		t.Fatalf("status=%d body=%s", res.Code, res.Body)
	}
}

func TestPacketCaptureStreamsOnlyBoundedPCAP(t *testing.T) {
	pcap := make([]byte, packetCaptureHeaderSize+11)
	copy(pcap, []byte{0xd4, 0xc3, 0xb2, 0xa1})
	for _, check := range []struct {
		name    string
		payload []byte
		length  int64
		want    int
	}{
		{"pcap", pcap, int64(len(pcap)), 200},
		{"payload inesperado", []byte(strings.Repeat("x", 32)), 32, 503},
		{"tamanho desconhecido", pcap, -1, 503},
		{"acima do limite", pcap, packetCaptureMaxBytes + 1, 503},
	} {
		t.Run(check.name, func(t *testing.T) {
			handler, audit := newCaptureFixture(t, func(req *http.Request) (*http.Response, error) {
				if req.Header.Get(packetCaptureOwnerHeader) != "42" || req.Header.Get(packetCaptureFullHeader) != "1" {
					t.Fatalf("credenciais de captura inesperadas: %v", req.Header)
				}
				resp, _ := captureFixtureResponse(200, check.payload)
				resp.ContentLength = check.length
				resp.Header.Set("Content-Disposition", `inline; filename="/var/lib/secret"`)
				resp.Header.Set("Set-Cookie", "hidden=true")
				return resp, nil
			}, "download", "full")
			res := invokeCapture(handler, http.MethodGet, "/"+captureFixtureID+"/download", "", true)
			if res.Code != check.want || res.Header().Get("Set-Cookie") != "" {
				t.Fatalf("status=%d headers=%v", res.Code, res.Header())
			}
			if check.want == http.StatusOK {
				if !bytes.Equal(res.Body.Bytes(), pcap) || res.Header().Get("Content-Disposition") != `attachment; filename="capture-`+captureFixtureID+`.pcap"` ||
					res.Header().Get("Cache-Control") != "no-store" {
					t.Fatalf("resposta PCAP inesperada: %v", res.Header())
				}
				if len(*audit) != 2 || (*audit)[1] != (captureAuditEvent{42, captureFixtureID, "packetcapture.downloaded"}) {
					t.Fatalf("auditoria inesperada: %v", *audit)
				}
			}
		})
	}
}
