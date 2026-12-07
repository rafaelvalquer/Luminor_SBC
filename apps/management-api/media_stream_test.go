package main

import (
	"bufio"
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func TestMediaStreamRechecksAuthorization(t *testing.T) {
	var reads, checks atomic.Int32
	client := &http.Client{Transport: compilerTestTransport(func(r *http.Request) (*http.Response, error) {
		if r.URL.Path != "/v1/media/statistics" || r.Method != http.MethodGet {
			t.Errorf("unexpected agent request %s %s", r.Method, r.URL.Path)
		}
		if reads.Add(1) == 2 {
			return &http.Response{StatusCode: 503, Body: io.NopCloser(strings.NewReader(`{"error":"unavailable"}`))}, nil
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"sessions":1}`))}, nil
	})}
	server := httptest.NewServer(mediaStream(client, func(_ context.Context, token, permission string) (auth.Principal, error) {
		if token != "test-session" || permission != "media:read" {
			t.Errorf("unexpected token or permission")
		}
		if checks.Add(1) > 3 {
			return auth.Principal{}, auth.ErrUnauthorized
		}
		return auth.Principal{}, nil
	}, t.Context(), time.Millisecond))
	defer server.Close()

	caller := server.Client()
	caller.Timeout = 3 * time.Second
	request, err := http.NewRequestWithContext(t.Context(), http.MethodGet, server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Authorization", "Bearer test-session")
	response, err := caller.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != 200 || response.Header.Get("Content-Type") != "text/event-stream; charset=utf-8" ||
		response.Header.Get("Cache-Control") != "no-store" {
		t.Fatalf("unexpected SSE setup: %d %v", response.StatusCode, response.Header)
	}
	reader := bufio.NewReader(response.Body)
	for _, event := range []string{"statistics", "unavailable", "statistics", "unauthorized"} {
		name, err := reader.ReadString('\n')
		if err != nil || name != "event: "+event+"\n" {
			t.Fatalf("got %q (%v), want event %s", name, err, event)
		}
		data, err := reader.ReadString('\n')
		if err != nil || !strings.HasPrefix(data, "data: ") {
			t.Fatalf("missing SSE data: %q (%v)", data, err)
		}
		if event == "statistics" && !strings.Contains(data, `"sessions":1`) {
			t.Fatalf("missing session sample: %q", data)
		}
		if separator, err := reader.ReadString('\n'); err != nil || separator != "\n" {
			t.Fatalf("missing SSE separator: %q (%v)", separator, err)
		}
	}
	if extra, err := reader.ReadString('\n'); err != io.EOF || extra != "" {
		t.Fatalf("stream remained open after revocation: %q (%v)", extra, err)
	}
	if got := reads.Load(); got != 3 {
		t.Fatalf("agent sampled after revocation: %d reads", got)
	}
}

func TestMediaStreamLimitAndShutdown(t *testing.T) {
	shutdown, cancel := context.WithCancel(t.Context())
	client := &http.Client{Transport: compilerTestTransport(func(*http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: 503, Body: io.NopCloser(strings.NewReader(`{}`))}, nil
	})}
	server := httptest.NewServer(mediaStream(client, func(context.Context, string, string) (auth.Principal, error) {
		return auth.Principal{}, nil
	}, shutdown, time.Minute))
	defer server.Close()
	defer cancel()

	caller := server.Client()
	caller.Timeout = 3 * time.Second
	for i := 0; i < mediaStreamLimit; i++ {
		response, err := caller.Get(server.URL)
		if err != nil {
			t.Fatal(err)
		}
		defer response.Body.Close()
		if response.StatusCode != 200 {
			t.Fatalf("stream %d returned %d", i, response.StatusCode)
		}
		if i == 0 {
			defer func() {
				cancel()
				_, err := io.ReadAll(response.Body)
				if err != nil {
					t.Errorf("shutdown did not close first stream: %v", err)
				}
			}()
		}
	}
	extra, err := caller.Get(server.URL)
	if err != nil {
		t.Fatal(err)
	}
	defer extra.Body.Close()
	if extra.StatusCode != http.StatusTooManyRequests || extra.Header.Get("Retry-After") != "5" {
		t.Fatalf("active stream limit returned %d with headers %v", extra.StatusCode, extra.Header)
	}
}
