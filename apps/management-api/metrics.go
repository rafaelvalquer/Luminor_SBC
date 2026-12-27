package main

import (
	"context"
	"fmt"
	"net/http"
	"strings"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

func mediaStatistics(ctx context.Context, client *http.Client) *media.StatisticsReport {
	var statistics *media.StatisticsReport
	status, err := agentRequest(ctx, client, "/v1/media/statistics", &statistics)
	if err != nil || status != http.StatusOK {
		return nil
	}
	return statistics
}

func setPrometheusHeaders(w http.ResponseWriter) {
	w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
}

func mediaMetrics(client *http.Client) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		statistics := mediaStatistics(r.Context(), client)
		if statistics == nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "media statistics unavailable"})
			return
		}

		setPrometheusHeaders(w)
		for _, metric := range []struct {
			name, help, kind string
			value            func(media.Statistics) uint64
		}{
			{"sessions", "Current RTPengine sessions across all origins.", "gauge", func(s media.Statistics) uint64 { return s.Sessions }},
			{"transcoded_media", "Current media streams reported as transcoding by RTPengine.", "gauge", func(s media.Statistics) uint64 { return s.TranscodedMedia }},
			{"packets_per_second", "Packet rate reported by RTPengine.", "gauge", func(s media.Statistics) uint64 { return s.PacketsPerSecond }},
			{"bytes_per_second", "Byte rate reported by RTPengine.", "gauge", func(s media.Statistics) uint64 { return s.BytesPerSecond }},
			{"relayed_packets_total", "Packets relayed since RTPengine started.", "counter", func(s media.Statistics) uint64 { return s.RelayedPackets }},
			{"relay_errors_total", "Packet relay errors since RTPengine started.", "counter", func(s media.Statistics) uint64 { return s.RelayErrors }},
			{"rejected_sessions_total", "Sessions rejected since RTPengine started.", "counter", func(s media.Statistics) uint64 { return s.RejectedSessions }},
		} {
			name := "luminor_sbc_rtpengine_" + metric.name
			base, counter := strings.CutSuffix(name, "_total")
			// Only each daemon's own counter has a coherent restart boundary.
			if !counter || len(statistics.Instances) == 0 {
				if _, err := fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s %s\n%s %d\n",
					name, metric.help, name, metric.kind, name, metric.value(statistics.Statistics)); err != nil {
					return
				}
			}
			if len(statistics.Instances) == 0 {
				continue
			}
			name = base + "_by_set"
			if counter {
				name += "_total"
			}
			if _, err := fmt.Fprintf(w, "# HELP %s %s Reported per configured media set.\n# TYPE %s %s\n",
				name, metric.help, name, metric.kind); err != nil {
				return
			}
			for _, instance := range statistics.Instances {
				if _, err := fmt.Fprintf(w, "%s{set_id=\"%d\"} %d\n", name, instance.SetID, metric.value(instance.Statistics)); err != nil {
					return
				}
			}
		}
	}
}
