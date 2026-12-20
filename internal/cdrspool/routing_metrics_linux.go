package cdrspool

import (
	"context"
	"fmt"
	"strings"
	"sync"
	"time"
)

type routingReplayMetrics struct {
	journal    journalMetrics
	path       string
	uid, gid   uint32
	worker     context.Context
	workerDone <-chan struct{}
	limits     Limits
	mu         sync.Mutex
	checked    time.Time
	usage      QueueUsage
	up         bool
	failed     uint64
}

func (metrics *routingReplayMetrics) observeDelivery(spool *Spool, replayErr error) {
	usage, err := spool.Usage()
	metrics.mu.Lock()
	defer metrics.mu.Unlock()
	metrics.checked = time.Now()
	metrics.up = err == nil && replayErr == nil
	if replayErr != nil {
		metrics.failed++
	}
	if err == nil {
		metrics.usage = usage
	}
}

func (metrics *routingReplayMetrics) render(now time.Time) string {
	const prefix = "luminor_sbc_routing_trace_"
	var out strings.Builder
	metrics.journal.renderJournal(&out, now, prefix+"journal_", true)
	metrics.mu.Lock()
	defer metrics.mu.Unlock()
	usage := QueueUsage{}
	var up int64
	if now.Sub(metrics.checked) <= journalMetricsStaleAfter {
		usage = metrics.usage
		if metrics.up {
			up = 1
		}
	}
	for _, gauge := range []struct {
		name, help string
		value      int64
	}{
		{"spool_pending_events", "Routing records published locally and awaiting delivery.", int64(usage.PendingEvents)},
		{"spool_pending_bytes", "Logical bytes in routing records awaiting delivery.", usage.PendingBytes},
		{"spool_limit_events", "Configured limit for pending routing records.", int64(metrics.limits.Events)},
		{"spool_limit_bytes", "Configured byte limit for pending routing records.", metrics.limits.Bytes},
		{"delivery_replay_up", "Whether a recent routing delivery pass completed.", up},
	} {
		name := prefix + gauge.name
		fmt.Fprintf(&out, "# HELP %s %s\n# TYPE %s gauge\n%s %d\n", name, gauge.help, name, name, gauge.value)
	}
	name := prefix + "delivery_failed_passes_total"
	fmt.Fprintf(&out, "# HELP %s Routing delivery passes that returned an error.\n# TYPE %s counter\n%s %d\n",
		name, name, name, metrics.failed)
	return out.String()
}
