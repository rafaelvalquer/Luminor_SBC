package media

import (
	"context"
	"errors"
	"fmt"
	"math"
	"sync"
)

// Reader observes the primary relay and, when enabled, a separate Standard relay.
// A zero Reader observes only the existing primary relay.
type Reader struct {
	primary  string
	standard string
}

// NewReader restricts both control endpoints to loopback. Port zero disables the
// additional relay.
func NewReader(standardPort uint16) (Reader, error) {
	if standardPort == 0 {
		return Reader{}, nil
	}
	standard := fmt.Sprintf("127.0.0.1:%d", standardPort)
	if standard == controlAddress {
		return Reader{}, errors.New("Standard RTPengine must have its own NG port")
	}
	return Reader{primary: controlAddress, standard: standard}, nil
}

// StandardHealth reports the optional relay's direct NG availability.
func (r Reader) StandardHealth(ctx context.Context) string {
	if r.standard == "" {
		return ""
	}
	if _, err := requestAt(ctx, r.standard, "ping", "pong", 0); err != nil {
		return "unavailable"
	}
	return "pong"
}

func (r Reader) List(ctx context.Context) (SessionList, error) {
	if r.standard == "" {
		return List(ctx)
	}
	nodes, err := readBoth(ctx, r, listAt)
	if err != nil {
		return SessionList{}, err
	}
	calls := make([]string, 0, ListLimit)
	seen := make(map[string]struct{})
	for index := range max(len(nodes[0].Calls), len(nodes[1].Calls)) {
		for _, node := range nodes {
			if index >= len(node.Calls) {
				continue
			}
			call := node.Calls[index]
			if _, exists := seen[call]; exists {
				return SessionList{}, errors.New("duplicate RTPengine session across relay lists")
			}
			seen[call] = struct{}{}
			if len(calls) < ListLimit {
				calls = append(calls, call)
			}
		}
	}
	return SessionList{
		Calls: calls, Limit: ListLimit,
		LimitReached: len(calls) == ListLimit || nodes[0].LimitReached || nodes[1].LimitReached,
	}, nil
}

func (r Reader) ReadStatistics(ctx context.Context) (Statistics, error) {
	if r.standard == "" {
		return ReadStatistics(ctx)
	}
	nodes, err := readBoth(ctx, r, func(ctx context.Context, address string) (Statistics, error) {
		stats, _, err := readStatisticsAt(ctx, address)
		return stats, err
	})
	if err != nil {
		return Statistics{}, err
	}
	total, standard := nodes[0], nodes[1]
	for _, counter := range []struct {
		total    *uint64
		standard uint64
	}{
		{&total.Sessions, standard.Sessions},
		{&total.TranscodedMedia, standard.TranscodedMedia},
		{&total.PacketsPerSecond, standard.PacketsPerSecond},
		{&total.BytesPerSecond, standard.BytesPerSecond},
	} {
		if counter.standard > math.MaxUint64-*counter.total {
			return Statistics{}, errors.New("combined RTPengine counter overflow")
		}
		*counter.total += counter.standard
	}
	// A restart of either relay resets only its own counters.
	total.StandardTotals = &RelayTotals{
		RelayedPackets:   standard.RelayedPackets,
		RelayErrors:      standard.RelayErrors,
		RejectedSessions: standard.RejectedSessions,
	}
	return total, nil
}

func readBoth[T any](ctx context.Context, r Reader, read func(context.Context, string) (T, error)) ([2]T, error) {
	var samples [2]T
	var errs [2]error
	var workers sync.WaitGroup
	for index, address := range [2]string{r.primary, r.standard} {
		workers.Go(func() {
			samples[index], errs[index] = read(ctx, address)
			if errs[index] != nil {
				errs[index] = fmt.Errorf("RTPengine at %s: %w", address, errs[index])
			}
		})
	}
	workers.Wait()
	if err := errors.Join(errs[:]...); err != nil {
		return [2]T{}, err
	}
	return samples, nil
}
