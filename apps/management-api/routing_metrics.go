package main

import (
	"context"
	"errors"
	"fmt"
	"math"
	"net/http"
)

const routingMetricPrefix = "luminor_sbc_routing_trace_"

var routingFailures = [...]cdrMetricGauge{
	{"journal_blocked_passes_total", "Journal import passes that stopped before completing."},
	{"delivery_failed_passes_total", "Routing delivery passes that returned an error."},
}

var routingDelivery = [...]cdrMetricGauge{
	{"delivery_replay_up", "Whether a recent routing delivery pass completed."},
}

type routingMetricFamily struct {
	prefix string
	kind   string
	fields []cdrMetricGauge
}

var routingMetricFamilies = [...]routingMetricFamily{
	{"journal_", "gauge", cdrJournalGauges[:]},
	{"journal_", "gauge", cdrJournalFilesystemGauges[:]},
	{"spool_", "gauge", cdrSpoolGauges[:]},
	{"", "gauge", routingDelivery[:]},
	{"", "counter", routingFailures[:]},
}

func readRoutingMetrics(ctx context.Context, client *http.Client) (map[string]uint64, error) {
	values, err := readSpoolMetrics(ctx, client, "/routing/metrics")
	if err != nil {
		return nil, err
	}
	count := 0
	for _, family := range routingMetricFamilies {
		for _, field := range family.fields {
			if _, ok := values[routingMetricPrefix+family.prefix+field.name]; !ok {
				return nil, errors.New("incomplete Routing Trace metrics")
			}
			count++
		}
	}
	value := func(name string) uint64 { return values[routingMetricPrefix+name] }
	if len(values) != count || value("journal_replay_up") > 1 || value("delivery_replay_up") > 1 ||
		value("journal_pending_bytes") > value("journal_retained_bytes") ||
		value("journal_filesystem_stats_up") > 1 || value("journal_filesystem_available_inodes") > value("journal_filesystem_total_inodes") ||
		(value("journal_filesystem_stats_up") == 0 && (value("journal_filesystem_available_bytes") != 0 ||
			value("journal_filesystem_available_inodes") != 0 || value("journal_filesystem_total_inodes") != 0)) {
		return nil, errors.New("inconsistent Routing Trace metrics")
	}
	for _, unit := range []string{"events", "bytes"} {
		limit := value("spool_limit_" + unit)
		if limit == 0 || limit > math.MaxInt64 || value("spool_pending_"+unit) > limit {
			return nil, errors.New("inconsistent Routing Trace queue limits")
		}
	}
	return values, nil
}

func (scraper cdrMetricsScraper) serveRouting(w http.ResponseWriter, r *http.Request) {
	values, err := readRoutingMetrics(r.Context(), scraper.client)
	if err != nil {
		w.Header().Set("Cache-Control", "no-store")
		jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "routing trace metrics unavailable"})
		return
	}
	setPrometheusHeaders(w)
	for _, family := range routingMetricFamilies {
		for _, field := range family.fields {
			name := routingMetricPrefix + family.prefix + field.name
			_, _ = fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s %s\n%s %d\n", name, field.help, name, family.kind, name, values[name])
		}
	}
}
