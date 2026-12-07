package main

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"sync"
	"sync/atomic"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

func TestStatisticsHandlerReusesBoundedSample(t *testing.T) {
	for _, tc := range []struct {
		name string
		err  error
		code int
	}{
		{"available", nil, http.StatusOK},
		{"unavailable", errors.New("test-only control socket error"), http.StatusServiceUnavailable},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var calls atomic.Int32
			h := statisticsHandler(func(ctx context.Context) (media.Statistics, error) {
				calls.Add(1)
				if _, ok := ctx.Deadline(); !ok {
					t.Error("sample query must have a deadline")
				}
				return media.Statistics{Sessions: 3}, tc.err
			}, "media statistics unavailable")
			start := make(chan struct{})
			var group sync.WaitGroup
			for range 8 {
				group.Go(func() {
					<-start
					response := httptest.NewRecorder()
					h.ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/v1/media/statistics", nil))
					if response.Code != tc.code {
						t.Errorf("status = %d, want %d", response.Code, tc.code)
					}
					if response.Header().Get("Cache-Control") != "no-store" {
						t.Error("response should not be cached by clients or proxies")
					}
					if tc.err == nil {
						var stats media.Statistics
						if err := json.Unmarshal(response.Body.Bytes(), &stats); err != nil || stats.Sessions != 3 {
							t.Errorf("sample = %+v, %v", stats, err)
						}
					} else if response.Body.String() != "{\"error\":\"media statistics unavailable\"}\n" {
						t.Errorf("unexpected public error body: %s", response.Body)
					}
				})
			}
			close(start)
			group.Wait()
			if calls.Load() != 1 {
				t.Fatalf("parallel readers caused %d samples, want one", calls.Load())
			}
		})
	}
}
