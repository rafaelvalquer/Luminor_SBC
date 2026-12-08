package main

import (
	"fmt"
	"net/http"

	"github.com/rafaelvalquer/Luminor_SBC/internal/sipmetrics"
)

func sipMetrics(client *http.Client) http.HandlerFunc {
	metrics := sipmetrics.Metrics()
	return func(w http.ResponseWriter, r *http.Request) {
		var sample sipmetrics.Sample
		status, err := agentRequest(r.Context(), client, "/v1/sip/statistics", &sample)
		if err != nil || status != http.StatusOK || !sample.Complete() {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "SIP statistics unavailable"})
			return
		}
		setPrometheusHeaders(w)
		for _, metric := range metrics {
			name := "luminor_sbc_sip_tm_" + metric.Name
			if _, err := fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s %s\n%s %d\n",
				name, metric.Help, name, metric.Kind, name, sample[metric.Name]); err != nil {
				return
			}
		}
	}
}
