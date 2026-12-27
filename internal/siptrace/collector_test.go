package siptrace

import (
	"context"
	"encoding/binary"
	"errors"
	"fmt"
	"net"
	"net/netip"
	"testing"
	"time"
)

func TestObservabilityPolicy(t *testing.T) {
	now := time.Now()
	for _, test := range []struct {
		name      string
		level     string
		until     time.Time
		essential bool
		active    bool
		invalid   bool
	}{
		{name: "default"},
		{name: "standard", level: "standard"},
		{name: "essential", level: "essential", essential: true},
		{name: "maximum diagnostic window", level: "diagnostic", until: now.Add(24 * time.Hour), active: true},
		{name: "expired diagnostic", level: "diagnostic", until: now.Add(-time.Second)},
		{name: "exact expiry", level: "diagnostic", until: now},
		{name: "excessive window", level: "diagnostic", until: now.Add(24*time.Hour + time.Second), invalid: true},
		{name: "missing expiry", level: "diagnostic", invalid: true},
		{name: "unexpected expiry", level: "standard", until: now, invalid: true},
		{name: "unknown level", level: "verbose", invalid: true},
	} {
		t.Run(test.name, func(t *testing.T) {
			policy, err := newReceivePolicy(Config{ObservabilityLevel: test.level, DiagnosticUntil: test.until}, now)
			if (err != nil) != test.invalid {
				t.Fatalf("unexpected policy error: %v", err)
			}
			if test.invalid {
				return
			}
			if policy.essential != test.essential || (policy.diagnosticAt(now) != (diagnosticWindow{})) != test.active {
				t.Fatalf("unexpected receive policy: %+v", policy)
			}
			if test.active && (policy.diagnosticAt(test.until) != (diagnosticWindow{}) || policy.diagnosticAt(now) != (diagnosticWindow{})) {
				t.Fatal("expired diagnostic window still allows collection")
			}
		})
	}
}

func TestDiagnosticMetadataWindow(t *testing.T) {
	start := time.Now().Truncate(time.Second)
	expiry := start.Add(time.Minute)
	policy, err := newReceivePolicy(Config{ObservabilityLevel: "diagnostic", DiagnosticUntil: expiry}, start)
	if err != nil {
		t.Fatal(err)
	}
	window := policy.diagnosticAt(start.Add(time.Second))
	for _, test := range []struct {
		name      string
		observed  time.Time
		protocol  byte
		window    diagnosticWindow
		transport string
	}{
		{"UDP in window", start, 17, window, "udp"},
		{"TCP in window", start.Add(time.Second), 6, window, "tcp"},
		{"OpenSIPS TLS in window", start.Add(time.Second), 22, window, "tls"},
		{"buffered before activation", start.Add(-time.Microsecond), 17, window, ""},
		{"at observed expiry", expiry, 17, window, ""},
		{"at receipt expiry", start, 17, policy.diagnosticAt(expiry), ""},
	} {
		t.Run(test.name, func(t *testing.T) {
			packet := packetFor(initial, fixtureID, false)
			for offset := 6; offset < len(packet); offset += int(binary.BigEndian.Uint16(packet[offset+4:])) {
				data := packet[offset+6:]
				switch binary.BigEndian.Uint16(packet[offset+2:]) {
				case 2:
					data[0] = test.protocol
				case 9:
					binary.BigEndian.PutUint32(data, uint32(test.observed.Unix()))
				case 10:
					binary.BigEndian.PutUint32(data, uint32(test.observed.Nanosecond()/1000))
				}
			}
			event, err := decodeHEPWindow(packet, nil, test.window)
			if err != nil || event.ObservedUS != test.observed.UnixMicro() {
				t.Fatalf("unexpected HEP decode: time=%d err=%v", event.ObservedUS, err)
			}
			if test.transport == "" {
				if event.Diagnostic != nil {
					t.Fatalf("message outside diagnostic window was enriched: %+v", event.Diagnostic)
				}
				return
			}
			want := DiagnosticMetadata{Transport: test.transport, SIPBytes: int32(len(initial))}
			if event.Diagnostic == nil || *event.Diagnostic != want {
				t.Fatalf("diagnostic = %+v, want %+v", event.Diagnostic, want)
			}
		})
	}
}

type profileStore struct {
	events chan Event
	pruned chan struct{}
}

func (s profileStore) Append(_ context.Context, event Event) (Outcome, error) {
	s.events <- event
	return Stored, nil
}

func (s profileStore) Prune(context.Context, time.Time, time.Duration) (int64, error) {
	s.pruned <- struct{}{}
	return 0, nil
}

func (profileStore) MarkCaptureGaps(context.Context, []CaptureGap) error { return nil }

func TestEssentialCollectorKeepsRetentionWithoutDecoding(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	conn, err := net.ListenUDP("udp4", net.UDPAddrFromAddrPort(netip.MustParseAddrPort("127.0.0.1:0")))
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	publisher, err := net.DialUDP("udp4", nil, conn.LocalAddr().(*net.UDPAddr))
	if err != nil {
		t.Fatal(err)
	}
	defer publisher.Close()
	reports := make(chan Stats, 1)
	store := profileStore{events: make(chan Event, 2), pruned: make(chan struct{}, 1)}
	config := Config{Node: "fixture-node", Queue: 2, Retention: 24 * time.Hour,
		ObservabilityLevel: "essential", Report: func(s Stats) { reports <- s }}
	policy, err := newReceivePolicy(config, time.Now())
	if err != nil {
		t.Fatal(err)
	}
	stopped := make(chan error, 1)
	go func() {
		stopped <- collect(ctx, config, nil, conn, uint16(publisher.LocalAddr().(*net.UDPAddr).Port), store, policy)
	}()
	for _, packet := range [][]byte{packetFor(initial, fixtureID, false), {1}} {
		if _, err := publisher.Write(packet); err != nil {
			t.Fatal(err)
		}
	}
	select {
	case <-store.pruned:
	case <-time.After(5 * time.Second):
		t.Fatal("essential level stopped retention")
	}
	cancel()
	select {
	case err := <-stopped:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("collector did not stop")
	}
	stats := <-reports
	if stats.ProfileSkipped != 2 || stats.Stored != 0 || stats.Invalid != 0 || len(store.events) != 0 {
		t.Fatalf("essential level did not skip both datagrams before decoding: %+v", stats)
	}
}

type blockedStore struct{ started chan struct{} }

func (s blockedStore) Append(ctx context.Context, _ Event) (Outcome, error) {
	select {
	case <-s.started:
	default:
		close(s.started)
	}
	<-ctx.Done()
	return "", ctx.Err()
}

func (blockedStore) Prune(context.Context, time.Time, time.Duration) (int64, error) { return 0, nil }

func (blockedStore) MarkCaptureGaps(context.Context, []CaptureGap) error { return nil }

func TestCollectorBoundsQueueDuringDatabaseFailure(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	conn, err := net.ListenUDP("udp4", net.UDPAddrFromAddrPort(netip.MustParseAddrPort("127.0.0.1:0")))
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	publisher, err := net.DialUDP("udp4", nil, conn.LocalAddr().(*net.UDPAddr))
	if err != nil {
		t.Fatal(err)
	}
	defer publisher.Close()
	packet := packetFor(initial, fixtureID, false)
	store := blockedStore{started: make(chan struct{})}
	outcomes := make(chan Stats, 1)
	stopped := make(chan error, 1)
	collector := Config{Node: "fixture-node", Queue: 1, Retention: 24 * time.Hour, Report: func(s Stats) { outcomes <- s }}
	go func() {
		stopped <- collect(ctx, collector, nil, conn, uint16(publisher.LocalAddr().(*net.UDPAddr).Port), store, receivePolicy{})
	}()
	if _, err := publisher.Write(packet); err != nil {
		t.Fatal(err)
	}
	select {
	case <-store.started:
	case <-time.After(2 * time.Second):
		t.Fatal("datagram was not delegated to writer")
	}
	for range 30 {
		if _, err := publisher.Write(packet); err != nil {
			t.Fatal(err)
		}
	}
	// A malformed packet travels through the same queue boundary. After the UDP
	// reader drains the preceding local burst its count also becomes visible.
	if _, err := publisher.Write([]byte{1}); err != nil {
		t.Fatal(err)
	}
	time.Sleep(30 * time.Millisecond)
	cancel()
	select {
	case err := <-stopped:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("collector did not stop")
	}
	stats := <-outcomes
	if stats.QueueFull == 0 || stats.Invalid != 1 || stats.Stored != 0 {
		t.Fatalf("backpressure counters did not distinguish failures: %+v", stats)
	}
}

type gapTestStore struct {
	mark func(context.Context, []CaptureGap) error
}

func (gapTestStore) Append(context.Context, Event) (Outcome, error) {
	return "", errors.New("database offline")
}

func (gapTestStore) Prune(context.Context, time.Time, time.Duration) (int64, error) {
	return 0, nil
}

func (s gapTestStore) MarkCaptureGaps(ctx context.Context, gaps []CaptureGap) error {
	return s.mark(ctx, gaps)
}

func TestCaptureGapsAreBoundedAndRetried(t *testing.T) {
	now := time.Now()
	stats := new(counters)
	gaps := make(captureGaps)
	first := Event{Node: "node", Boot: "boot", ID: "first"}
	gaps.remember(first, now.Add(time.Second), stats)
	gaps.remember(first, now.Add(time.Hour), stats)
	for i := 1; i < maxCaptureGaps; i++ {
		gaps.remember(Event{ID: fmt.Sprint(i)}, now.Add(time.Minute), stats)
	}
	gaps.remember(Event{ID: "excess"}, now.Add(time.Minute), stats)
	if len(gaps) != maxCaptureGaps || stats.snapshot().GapMarkersDropped != 1 {
		t.Fatalf("unexpected bound: len=%d stats=%+v", len(gaps), stats.snapshot())
	}

	var batches int
	store := gapTestStore{mark: func(_ context.Context, batch []CaptureGap) error {
		batches++
		if len(batch) != captureGapBatch {
			t.Fatalf("batch len=%d", len(batch))
		}
		for _, gap := range batch {
			if gap.ID == first.ID {
				t.Fatal("expired marker was not discarded")
			}
		}
		if batches == 1 {
			return errors.New("database offline")
		}
		return nil
	}}
	gaps.flush(context.Background(), now.Add(time.Second), stats, store)
	if len(gaps) != maxCaptureGaps-1 || stats.snapshot().GapMarkerErrors != 1 {
		t.Fatalf("failed batch was not retained: len=%d stats=%+v", len(gaps), stats.snapshot())
	}
	gaps.flush(context.Background(), now.Add(2*time.Second), stats, store)
	gaps.flush(context.Background(), now.Add(time.Minute), stats, store)
	if len(gaps) != 0 || batches != 2 || stats.snapshot().GapMarkersDropped != maxCaptureGaps-captureGapBatch+1 {
		t.Fatalf("unexpected retry/expiry: len=%d batches=%d stats=%+v", len(gaps), batches, stats.snapshot())
	}
}

func TestCollectorMarksFailedAppendWithoutMoreEvents(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	queue := make(chan Event, 1)
	queue <- Event{Node: "test", Boot: "boot", ID: "trace"}
	attempts := make(chan CaptureGap, 2)
	fail := true
	store := gapTestStore{mark: func(ctx context.Context, gaps []CaptureGap) error {
		if _, ok := ctx.Deadline(); !ok || len(gaps) != 1 {
			return errors.New("expected one marker and a bounded query")
		}
		attempts <- gaps[0]
		if fail {
			fail = false
			return errors.New("database still offline")
		}
		return nil
	}}
	reports := make(chan Stats, 1)
	done := make(chan struct{})
	go func() {
		defer close(done)
		storeEvents(ctx, Config{Retention: time.Minute, Report: func(stats Stats) { reports <- stats }},
			queue, new(counters), store)
	}()
	for range 2 {
		select {
		case gap := <-attempts:
			if gap != (CaptureGap{Node: "test", Boot: "boot", ID: "trace"}) {
				t.Fatalf("unexpected marker: %+v", gap)
			}
		case <-time.After(5 * time.Second):
			t.Fatal("marker was not retried without a new event")
		}
	}
	cancel()
	<-done
	if stats := <-reports; stats.Stored != 0 || stats.PersistErrors != 1 ||
		stats.GapMarkerErrors != 1 || stats.GapMarkersDropped != 0 {
		t.Fatalf("unexpected collector counters: %+v", stats)
	}
}
