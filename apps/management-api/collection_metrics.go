package main

import (
	"fmt"
	"net/http"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

func collectionMetrics(client *http.Client) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var sample system.CollectionStatistics
		status, err := agentRequest(r.Context(), client, "/v1/system/collection/statistics", &sample)
		if err != nil || status != http.StatusOK || sample.Media == nil || sample.Linux == nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "collection statistics unavailable"})
			return
		}
		sources := []struct {
			name   string
			counts *system.CollectionCounts
		}{
			{"media", sample.Media}, {"linux", sample.Linux}, {"sip", sample.SIP},
		}
		setPrometheusHeaders(w)
		_, _ = fmt.Fprint(w, "# HELP luminor_sbc_collection_attempts_total Completed Node Agent sampling attempts.\n"+
			"# TYPE luminor_sbc_collection_attempts_total counter\n")
		for _, source := range sources {
			if source.counts != nil {
				_, _ = fmt.Fprintf(w, "luminor_sbc_collection_attempts_total{source=%q} %d\n", source.name, source.counts.Attempts)
			}
		}
		_, _ = fmt.Fprint(w, "# HELP luminor_sbc_collection_failures_total Completed Node Agent sampling attempts that returned an error.\n"+
			"# TYPE luminor_sbc_collection_failures_total counter\n")
		for _, source := range sources {
			if source.counts != nil {
				_, _ = fmt.Fprintf(w, "luminor_sbc_collection_failures_total{source=%q} %d\n", source.name, source.counts.Failures)
			}
		}
	}
}
