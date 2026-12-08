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
	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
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
			var counter collectionCounter
			h := statisticsHandler(func(ctx context.Context) (media.Statistics, error) {
				calls.Add(1)
				if _, ok := ctx.Deadline(); !ok {
					t.Error("sample query must have a deadline")
				}
				return media.Statistics{Sessions: 3}, tc.err
			}, "media statistics unavailable", &counter)
			start := make(chan struct{})
			var group sync.WaitGroup
			for range 8 {
				group.Go(func() {
					<-start
					if counts := counter.snapshot(); counts.Failures > counts.Attempts {
						t.Errorf("inconsistent concurrent snapshot: %+v", counts)
					}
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
			var failures uint64
			if tc.err != nil {
				failures = 1
			}
			if counts := counter.snapshot(); counts.Attempts != 1 || counts.Failures != failures {
				t.Fatalf("collection counters = %+v, want one attempt and %d failures", counts, failures)
			}
		})
	}
}

func TestCollectionSnapshotDoesNotSampleSources(t *testing.T) {
	for _, optIn := range []string{"0", "1"} {
		t.Setenv("LUMINOR_SBC_SIP_METRICS", optIn)
		h := handler()
		w := httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/v1/system/collection/statistics", nil))
		var sample system.CollectionStatistics
		if err := json.Unmarshal(w.Body.Bytes(), &sample); err != nil || w.Code != http.StatusOK || sample.Media == nil ||
			sample.Linux == nil || (sample.SIP != nil) != (optIn == "1") {
			t.Fatalf("unexpected initial snapshot with SIP=%s: %d %s", optIn, w.Code, w.Body.String())
		}
		for _, counts := range []*system.CollectionCounts{sample.Media, sample.Linux, sample.SIP} {
			if counts != nil && *counts != (system.CollectionCounts{}) {
				t.Fatalf("reading collection counters started a sample: %+v", counts)
			}
		}
	}
}
