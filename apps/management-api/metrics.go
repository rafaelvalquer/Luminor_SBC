package main

import (
	"fmt"
	"net/http"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

func mediaMetrics(client *http.Client) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var statistics *media.Statistics
		status, err := agentRequest(r.Context(), client, "/v1/media/statistics", &statistics)
		if err != nil || status != http.StatusOK || statistics == nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "media statistics unavailable"})
			return
		}

		w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		for _, metric := range []struct {
			name, help, kind string
			value            uint64
		}{
			{"sessions", "Current RTPengine sessions across all origins.", "gauge", statistics.Sessions},
			{"transcoded_media", "Current media streams reported as transcoding by RTPengine.", "gauge", statistics.TranscodedMedia},
			{"packets_per_second", "Packet rate reported by RTPengine.", "gauge", statistics.PacketsPerSecond},
			{"bytes_per_second", "Byte rate reported by RTPengine.", "gauge", statistics.BytesPerSecond},
			{"relayed_packets_total", "Packets relayed since RTPengine started.", "counter", statistics.RelayedPackets},
			{"relay_errors_total", "Packet relay errors since RTPengine started.", "counter", statistics.RelayErrors},
			{"rejected_sessions_total", "Sessions rejected since RTPengine started.", "counter", statistics.RejectedSessions},
		} {
			name := "luminor_sbc_rtpengine_" + metric.name
			if _, err := fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s %s\n%s %d\n",
				name, metric.help, name, metric.kind, name, metric.value); err != nil {
				return
			}
		}
	}
}
