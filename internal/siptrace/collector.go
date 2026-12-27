package siptrace

import (
	"context"
	"errors"
	"net"
	"net/netip"
	"sync/atomic"
	"time"
)

type Config struct {
	Listen             netip.AddrPort
	SIPListeners       []netip.AddrPort
	Node               string
	Queue              int
	Retention          time.Duration
	ObservabilityLevel string
	DiagnosticUntil    time.Time
	Report             func(Stats)
	OnListen           func() error
}

const (
	opensipsHEPPort = 9061
	maxCaptureGaps  = 1024
	captureGapBatch = 32
	captureGapTTL   = 5 * time.Minute
)

type receivePolicy struct {
	essential bool
	start     time.Time
	expires   time.Time
	deadline  time.Time
}

func newReceivePolicy(config Config, now time.Time) (receivePolicy, error) {
	var policy receivePolicy
	switch config.ObservabilityLevel {
	case "", "standard", "essential":
		if !config.DiagnosticUntil.IsZero() {
			return policy, errors.New("SIP trace diagnostic expiry requires diagnostic level")
		}
		policy.essential = config.ObservabilityLevel == "essential"
	case "diagnostic":
		if config.DiagnosticUntil.IsZero() || config.DiagnosticUntil.Sub(now) > 24*time.Hour {
			return policy, errors.New("SIP trace diagnostic expiry is required and cannot exceed 24 hours")
		}
		if config.DiagnosticUntil.After(now) {
			policy.start = now
			policy.expires = config.DiagnosticUntil
			// Keep the monotonic deadline alongside the configured wall-clock expiry.
			policy.deadline = now.Add(config.DiagnosticUntil.Sub(now))
		}
	default:
		return policy, errors.New("invalid SIP trace observability level")
	}
	return policy, nil
}

func (p *receivePolicy) diagnosticAt(received time.Time) diagnosticWindow {
	if p.deadline.IsZero() {
		return diagnosticWindow{}
	}
	if !received.Before(p.deadline) || !received.Before(p.expires) {
		p.deadline = time.Time{}
		return diagnosticWindow{}
	}
	return diagnosticWindow{startUS: p.start.UnixMicro(), endUS: p.expires.UnixMicro()}
}

// Stats contains counters only. No labels are derived from packets or call IDs.
type Stats struct {
	Stored, Invalid, QueueFull, TraceLimit, IdentityRejected, PersistErrors, PruneErrors, Pruned uint64
	ProfileSkipped, GapMarkersDropped, GapMarkerErrors                                           uint64
}

type counters struct {
	stored, invalid, queueFull, traceLimit, identityRejected, persistErrors, pruneErrors, pruned atomic.Uint64
	profileSkipped, gapMarkersDropped, gapMarkerErrors                                           atomic.Uint64
}

func (c *counters) snapshot() Stats {
	return Stats{
		Stored: c.stored.Load(), Invalid: c.invalid.Load(), QueueFull: c.queueFull.Load(),
		TraceLimit: c.traceLimit.Load(), IdentityRejected: c.identityRejected.Load(), PersistErrors: c.persistErrors.Load(),
		PruneErrors: c.pruneErrors.Load(), Pruned: c.pruned.Load(), ProfileSkipped: c.profileSkipped.Load(),
		GapMarkersDropped: c.gapMarkersDropped.Load(), GapMarkerErrors: c.gapMarkerErrors.Load(),
	}
}

func Run(ctx context.Context, config Config, store Store) error {
	listeners, err := validateConfig(config)
	if err != nil || store == nil {
		return errors.New("invalid SIP trace collector configuration")
	}
	policy, err := newReceivePolicy(config, time.Now())
	if err != nil {
		return err
	}
	network := "udp4"
	if config.Listen.Addr().Is6() {
		network = "udp6"
	}
	conn, err := net.ListenUDP(network, net.UDPAddrFromAddrPort(config.Listen))
	if err != nil {
		return errors.New("could not open SIP trace loopback listener")
	}
	defer conn.Close()
	if config.OnListen != nil {
		if err := config.OnListen(); err != nil {
			return err
		}
	}
	return collect(ctx, config, listeners, conn, opensipsHEPPort, store, policy)
}

func validateConfig(config Config) (map[netip.AddrPort]bool, error) {
	if !config.Listen.Addr().IsLoopback() || config.Listen.Port() == 0 || !nodePattern.MatchString(config.Node) ||
		config.Queue < 1 || config.Queue > 8192 || config.Retention < time.Minute || config.Retention > 7*24*time.Hour ||
		len(config.SIPListeners) == 0 || len(config.SIPListeners) > 64 {
		return nil, errors.New("invalid SIP trace collector limits or bind")
	}
	listeners := make(map[netip.AddrPort]bool, len(config.SIPListeners))
	for _, item := range config.SIPListeners {
		address := item.Addr().Unmap()
		normalized := netip.AddrPortFrom(address, item.Port())
		if !address.IsValid() || address.IsUnspecified() || address.Zone() != "" || address.IsMulticast() || item.Port() == 0 || listeners[normalized] {
			return nil, errors.New("invalid or duplicate SIP listener")
		}
		listeners[normalized] = true
	}
	return listeners, nil
}

func collect(ctx context.Context, config Config, listeners map[netip.AddrPort]bool, conn *net.UDPConn, sourcePort uint16, store Store, policy receivePolicy) error {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	stop := context.AfterFunc(ctx, func() { _ = conn.Close() })
	defer stop()
	queue := make(chan Event, config.Queue)
	stats := new(counters)
	done := make(chan struct{})
	go func() {
		defer close(done)
		storeEvents(ctx, config, queue, stats, store)
	}()
	var err error
	buffer := make([]byte, maxDatagram+1)
	defer clear(buffer)
	for {
		length, remote, readErr := conn.ReadFromUDPAddrPort(buffer)
		if readErr != nil {
			if ctx.Err() == nil {
				err = errors.New("SIP trace loopback listener stopped")
			}
			break
		}
		if !remote.Addr().IsLoopback() || remote.Port() != sourcePort {
			clear(buffer[:length])
			stats.invalid.Add(1)
			continue
		}
		if policy.essential {
			clear(buffer[:length])
			stats.profileSkipped.Add(1)
			continue
		}
		now := time.Now()
		event, decodeErr := decodeHEPWindow(buffer[:length], listeners, policy.diagnosticAt(now))
		clear(buffer[:length])
		if decodeErr != nil {
			stats.invalid.Add(1)
			continue
		}
		if event.Node != config.Node || event.ObservedUS < now.Add(-config.Retention).UnixMicro() || event.ObservedUS > now.Add(time.Minute).UnixMicro() {
			stats.identityRejected.Add(1)
			continue
		}
		select {
		case queue <- event:
		default:
			stats.queueFull.Add(1)
		}
	}
	cancel()
	<-done
	return err
}

// Only the SQL consumer owns this map. It retains trace identities, never SIP packets or messages.
type captureGaps map[CaptureGap]time.Time

func (gaps captureGaps) remember(event Event, expires time.Time, stats *counters) {
	key := CaptureGap{Node: event.Node, Boot: event.Boot, ID: event.ID}
	if _, exists := gaps[key]; exists {
		return
	}
	if len(gaps) >= maxCaptureGaps {
		stats.gapMarkersDropped.Add(1)
		return
	}
	gaps[key] = expires
}

func (gaps captureGaps) flush(ctx context.Context, now time.Time, stats *counters, store Store) {
	if len(gaps) == 0 {
		return
	}
	batch := make([]CaptureGap, 0, min(len(gaps), captureGapBatch))
	for key, expires := range gaps {
		if !now.Before(expires) {
			delete(gaps, key)
			stats.gapMarkersDropped.Add(1)
		} else if len(batch) < captureGapBatch {
			batch = append(batch, key)
		}
	}
	if len(batch) == 0 {
		return
	}
	deadline, cancel := context.WithTimeout(ctx, 2*time.Second)
	err := store.MarkCaptureGaps(deadline, batch)
	cancel()
	if err != nil {
		stats.gapMarkerErrors.Add(1)
		return
	}
	for _, key := range batch {
		delete(gaps, key)
	}
}

func storeEvents(ctx context.Context, config Config, queue <-chan Event, stats *counters, store Store) {
	tick := time.NewTicker(time.Second)
	defer tick.Stop()
	gaps := make(captureGaps)
	ttl := min(captureGapTTL, config.Retention)
	defer func() {
		stats.gapMarkersDropped.Add(uint64(len(gaps)))
		if config.Report != nil {
			config.Report(stats.snapshot())
		}
	}()
	nextReport := time.Now().Add(time.Minute)
	nextPrune := time.Time{}
	for {
		if ctx.Err() != nil {
			return
		}
		select {
		case <-ctx.Done():
			return
		case now := <-tick.C:
			gaps.flush(ctx, now, stats, store)
			if config.Report != nil && !now.Before(nextReport) {
				config.Report(stats.snapshot())
				nextReport = now.Add(time.Minute)
			}
			if now.Before(nextPrune) {
				continue
			}
			deadline, cancel := context.WithTimeout(ctx, 2*time.Second)
			n, err := store.Prune(deadline, now, config.Retention)
			cancel()
			nextPrune = now.Add(time.Minute)
			if err != nil {
				stats.pruneErrors.Add(1)
			} else {
				stats.pruned.Add(uint64(n))
				if n == pruneBatch {
					nextPrune = now
				}
			}
		case event := <-queue:
			deadline, cancel := context.WithTimeout(ctx, 2*time.Second)
			outcome, err := store.Append(deadline, event)
			cancel()
			switch {
			case err != nil:
				stats.persistErrors.Add(1)
				gaps.remember(event, time.Now().Add(ttl), stats)
			case outcome == Stored:
				stats.stored.Add(1)
			case outcome == IdentityReject:
				stats.identityRejected.Add(1)
			case outcome == TraceLimit:
				stats.traceLimit.Add(1)
			}
		}
	}
}
