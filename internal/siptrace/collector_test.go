package siptrace

import (
	"context"
	"net"
	"net/netip"
	"testing"
	"time"
)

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
		stopped <- collect(ctx, collector, nil, conn, uint16(publisher.LocalAddr().(*net.UDPAddr).Port), store)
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
