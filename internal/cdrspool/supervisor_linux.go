//go:build linux

package cdrspool

import (
	"context"
	"errors"
	"net"
	"sync"
)

// admissionSupervisor owns the spool across all listener generations. The
// launcher calls replace or shutdown and hands out only the current endpoint.
type admissionSupervisor struct {
	spool      *Spool
	socketPath string
	counters   *admissionCounters
	journal    *journalMetrics
	routing    *routingReplayMetrics

	mu       sync.Mutex
	current  *admissionEndpoint
	stopping bool
	stopOnce sync.Once
	stopErr  error
	stopped  chan struct{}
}

func startAdmissionSupervisor(socketPath, node, queuePath string, limits Limits) (*admissionSupervisor, error) {
	spool, err := Open(queuePath, limits)
	if err != nil {
		return nil, err
	}
	endpoint, err := listenAdmission(socketPath, node)
	if err != nil {
		return nil, errors.Join(err, spool.Close())
	}
	return &admissionSupervisor{
		spool: spool, socketPath: socketPath, counters: endpoint.counters, current: endpoint, stopped: make(chan struct{}),
	}, nil
}

func (supervisor *admissionSupervisor) admitNext() error {
	supervisor.mu.Lock()
	if supervisor.stopping {
		supervisor.mu.Unlock()
		return net.ErrClosed
	}
	endpoint := supervisor.current
	supervisor.mu.Unlock()
	return endpoint.admitNext(supervisor.spool)
}

func (supervisor *admissionSupervisor) admissionSnapshot() admissionCounts {
	return supervisor.counters.snapshot()
}

// replace drains the old endpoint before opening the next generation. A
// caller that stops waiting leaves the old endpoint draining with the spool
// open; calling replace again resumes the transition.
func (supervisor *admissionSupervisor) replace(ctx context.Context) (*admissionEndpoint, error) {
	supervisor.mu.Lock()
	if supervisor.stopping {
		supervisor.mu.Unlock()
		return nil, net.ErrClosed
	}
	previous := supervisor.current
	previous.stopIntake()
	supervisor.mu.Unlock()
	if err := previous.shutdown(ctx); err != nil {
		return nil, err
	}
	supervisor.mu.Lock()
	defer supervisor.mu.Unlock()
	if supervisor.stopping {
		return nil, net.ErrClosed
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if supervisor.current != previous {
		return supervisor.current, nil
	}
	next, err := listenAdmission(supervisor.socketPath, previous.node)
	if err != nil {
		return nil, err
	}
	next.counters = supervisor.counters
	supervisor.current = next
	return next, nil
}

// shutdown is terminal. The spool is closed only after the last endpoint
// drains. Interrupting the wait cannot reopen admission or close the queue
// while a registered connection still holds it.
func (supervisor *admissionSupervisor) shutdown(ctx context.Context) error {
	supervisor.stopOnce.Do(func() {
		supervisor.mu.Lock()
		supervisor.stopping = true
		endpoint := supervisor.current
		endpoint.stopIntake()
		supervisor.mu.Unlock()

		go func() {
			<-endpoint.drained
			supervisor.stopErr = errors.Join(endpoint.stopErr, supervisor.spool.Close())
			close(supervisor.stopped)
		}()
	})
	if err := waitAdmission(ctx, supervisor.stopped); err != nil {
		return err
	}
	return supervisor.stopErr
}
