//go:build linux

package cdrspool

import (
	"fmt"
	"strings"
	"time"
)

var admissionOutcomeLabels = [admissionOutcomeCount]string{
	admissionRejected:     "rejected",
	admissionReceiveError: "receive_error",
	admissionQueueFull:    "queue_full",
	admissionPersistError: "persist_error",
	admissionAckSent:      "ack_sent",
	admissionAckError:     "ack_error",
}

// prometheusMetrics renders a bounded snapshot without reading events from disk.
// Queue gauges and admission counters are independently sampled.
func (supervisor *admissionSupervisor) prometheusMetrics() (string, error) {
	usage, err := supervisor.spool.Usage()
	if err != nil {
		return "", err
	}
	counts := supervisor.admissionSnapshot()

	var output strings.Builder
	const admission = "luminor_sbc_cdr_admission_total"
	fmt.Fprintf(&output, "# HELP %s Completed CDR admission connections by outcome.\n# TYPE %s counter\n", admission, admission)
	for outcome, label := range admissionOutcomeLabels {
		fmt.Fprintf(&output, "%s{outcome=%q} %d\n", admission, label, counts[outcome])
	}
	for _, gauge := range []struct {
		name, help string
		value      int64
	}{
		{"pending_events", "Published records pending replay.", int64(usage.PendingEvents)},
		{"pending_bytes", "Logical bytes in published records pending replay.", usage.PendingBytes},
		{"limit_events", "Configured limit for pending records.", int64(usage.Limits.Events)},
		{"limit_bytes", "Configured logical byte limit for pending records.", usage.Limits.Bytes},
	} {
		name := "luminor_sbc_cdr_spool_" + gauge.name
		fmt.Fprintf(&output, "# HELP %s %s\n# TYPE %s gauge\n%s %d\n", name, gauge.help, name, name, gauge.value)
	}
	if supervisor.journal != nil {
		supervisor.journal.render(&output, time.Now())
	}
	return output.String(), nil
}
