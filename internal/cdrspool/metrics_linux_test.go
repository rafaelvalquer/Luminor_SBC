//go:build linux

package cdrspool

import (
	"context"
	"errors"
	"fmt"
	"os"
	"strings"
	"testing"
)

func TestPrometheusMetricsTracksAdmissionAndReplay(t *testing.T) {
	supervisor, err := startAdmissionSupervisor(admissionPath(t), "sbc-a", exampleDir(t), Limits{Events: 1, Bytes: 8192})
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), admissionIOTimeout)
	defer cancel()
	defer supervisor.shutdown(ctx)

	first := supervisor.current
	event := admissionEvent(first)
	packet, record := admissionPacket(t, event)
	if err := tryAdmission(t, first, supervisor.spool, packet, false); err != nil {
		t.Fatal(err)
	}
	other := event
	other.Identity.Sequence++
	otherPacket, _ := admissionPacket(t, other)
	if err := tryAdmission(t, first, supervisor.spool, otherPacket, false); !errors.Is(err, ErrFull) {
		t.Fatalf("expected full queue, got %v", err)
	}
	if _, err := supervisor.replace(ctx); err != nil {
		t.Fatal(err)
	}
	sample, err := supervisor.prometheusMetrics()
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{
		"luminor_sbc_cdr_admission_total{outcome=\"ack_sent\"} 1",
		"luminor_sbc_cdr_admission_total{outcome=\"queue_full\"} 1",
		"luminor_sbc_cdr_spool_pending_events 1",
		fmt.Sprintf("luminor_sbc_cdr_spool_pending_bytes %d", len(record)),
		"luminor_sbc_cdr_spool_limit_events 1",
		"luminor_sbc_cdr_spool_limit_bytes 8192",
	} {
		if !strings.Contains(sample, want+"\n") {
			t.Errorf("missing metric %s", want)
		}
	}
	if strings.Count(sample, "outcome=") != int(admissionOutcomeCount) ||
		strings.Contains(sample, event.Identity.Node) || strings.Contains(sample, event.Identity.Boot) {
		t.Fatal("unexpected scope or identity in metrics")
	}
	if err := supervisor.spool.Replay(ctx, func(context.Context, Event) error { return nil }); err != nil {
		t.Fatal(err)
	}
	after, err := supervisor.prometheusMetrics()
	if err != nil || !strings.Contains(after, "luminor_sbc_cdr_spool_pending_events 0\n") ||
		!strings.Contains(after, "luminor_sbc_cdr_spool_pending_bytes 0\n") ||
		!strings.Contains(after, "luminor_sbc_cdr_admission_total{outcome=\"ack_sent\"} 1\n") {
		t.Fatalf("unexpected sample after replay: %v\n%s", err, after)
	}
	if err := supervisor.shutdown(ctx); err != nil {
		t.Fatal(err)
	}
	if sample, err := supervisor.prometheusMetrics(); sample != "" || !errors.Is(err, os.ErrClosed) {
		t.Fatalf("expected no metrics from closed spool, got %q, %v", sample, err)
	}
}
