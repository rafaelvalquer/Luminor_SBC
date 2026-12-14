//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"path/filepath"
	"sync"
	"syscall"
	"time"
	"unicode/utf8"
)

const admissionAck = "CDR-SPOOL/1 ACCEPTED\n"
const admissionIOTimeout = 5 * time.Second

var (
	errAdmissionSocketType  = errors.New("CDR admission requires SOCK_SEQPACKET")
	errAdmissionProducerUID = errors.New("CDR producer must share the collector effective UID")
	errAdmissionIdentity    = errors.New("CDR identity does not belong to the admission endpoint")
)

type admissionOutcome uint8

const (
	admissionRejected admissionOutcome = iota
	admissionReceiveError
	admissionQueueFull
	admissionPersistError
	admissionAckSent
	admissionAckError
	admissionOutcomeCount
)

// Counts are per completed accepted connection, including repeated events.
// They exclude connections that never entered the drain set. A persist error
// does not prove data loss, and an ACK sent does not prove producer receipt.
type admissionCounts [admissionOutcomeCount]uint64

type admissionCounters struct {
	mu     sync.Mutex
	counts admissionCounts
}

func (c *admissionCounters) record(outcome admissionOutcome) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.counts[outcome]++
}

func (c *admissionCounters) snapshot() admissionCounts {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.counts
}

type admissionEndpoint struct {
	listener    *net.UnixListener
	node        string
	generation  string
	producerUID uint32
	counters    *admissionCounters

	mu       sync.Mutex
	stopping bool
	pending  sync.WaitGroup
	stopOnce sync.Once
	stopErr  error
	drained  chan struct{}
}

// listenAdmission starts one producer execution under a trusted local launcher.
// The launcher gives its producer this endpoint's node, generation and path.
// The launcher must hold all ancestors stable against untrusted writes.
func checkPrivateSocketDirectory(path string) error {
	if !filepath.IsAbs(path) || path != filepath.Clean(path) {
		return ErrInvalid
	}
	dir, err := os.Lstat(filepath.Dir(path))
	if err != nil {
		return err
	}
	if !dir.IsDir() || dir.Mode().Perm() != 0700 || dir.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) {
		return errors.New("CDR socket requires a private directory owned by the launcher")
	}
	return nil
}

func listenAdmission(path, node string) (*admissionEndpoint, error) {
	if !validID(node) {
		return nil, ErrInvalid
	}
	if err := checkPrivateSocketDirectory(path); err != nil {
		return nil, err
	}
	uid := uint32(os.Geteuid())
	var boot [16]byte
	if _, err := rand.Read(boot[:]); err != nil {
		return nil, err
	}
	const network = "unixpacket"
	listener, err := net.ListenUnix(network, &net.UnixAddr{Name: path, Net: network})
	if err != nil {
		return nil, err
	}
	if err := os.Chmod(path, 0600); err != nil {
		return nil, errors.Join(err, listener.Close())
	}
	return &admissionEndpoint{
		listener: listener, node: node, generation: hex.EncodeToString(boot[:]), producerUID: uid,
		counters: new(admissionCounters), drained: make(chan struct{}),
	}, nil
}

// admitNext ties request processing to the listener that issued the identity.
// A positive reply covers local durability only; replay to the sink is separate.
func (endpoint *admissionEndpoint) admitNext(spool *Spool) error {
	conn, err := endpoint.accept()
	if err != nil {
		return err
	}
	return endpoint.serveAccepted(conn, spool)
}

// accept accounts for a pending AcceptUnix before releasing the lock. A
// connection enters the drain set only when acceptance wins the second check.
func (endpoint *admissionEndpoint) accept() (*net.UnixConn, error) {
	endpoint.mu.Lock()
	if endpoint.stopping {
		endpoint.mu.Unlock()
		return nil, net.ErrClosed
	}
	endpoint.pending.Add(1)
	endpoint.mu.Unlock()

	conn, err := endpoint.listener.AcceptUnix()
	if err != nil {
		endpoint.pending.Done()
		return nil, err
	}
	endpoint.mu.Lock()
	stopping := endpoint.stopping
	endpoint.mu.Unlock()
	if stopping {
		conn.Close()
		endpoint.pending.Done()
		return nil, net.ErrClosed
	}
	return conn, nil
}

func (endpoint *admissionEndpoint) serveAccepted(conn *net.UnixConn, spool *Spool) error {
	defer endpoint.pending.Done()
	defer conn.Close()
	outcome, err := endpoint.acknowledgeAdmission(conn, spool)
	endpoint.counters.record(outcome)
	return err
}

// shutdown stops intake on the first call. Cancellation only abandons the wait;
// the same endpoint can be awaited again without interrupting accepted work.
func (endpoint *admissionEndpoint) shutdown(ctx context.Context) error {
	endpoint.stopIntake()
	if err := waitAdmission(ctx, endpoint.drained); err != nil {
		return err
	}
	return endpoint.stopErr
}

func (endpoint *admissionEndpoint) stopIntake() {
	endpoint.stopOnce.Do(func() {
		endpoint.mu.Lock()
		endpoint.stopping = true
		endpoint.mu.Unlock()
		endpoint.stopErr = endpoint.listener.Close()
		go func() {
			endpoint.pending.Wait()
			close(endpoint.drained)
		}()
	})
}

func waitAdmission(ctx context.Context, done <-chan struct{}) error {
	select {
	case <-done:
		return nil
	case <-ctx.Done():
		select {
		case <-done:
			return nil
		default:
			return ctx.Err()
		}
	}
}

func (endpoint *admissionEndpoint) acknowledgeAdmission(conn *net.UnixConn, spool *Spool) (admissionOutcome, error) {
	if err := requireLocalProducer(conn, endpoint.producerUID); err != nil {
		if errors.Is(err, errAdmissionProducerUID) || errors.Is(err, errAdmissionSocketType) {
			return admissionRejected, err
		}
		return admissionReceiveError, err
	}
	if err := conn.SetDeadline(time.Now().Add(admissionIOTimeout)); err != nil {
		return admissionReceiveError, err
	}

	packet := make([]byte, maxEventBytes)
	n, _, flags, _, err := conn.ReadMsgUnix(packet, nil)
	if err != nil {
		return admissionReceiveError, err
	}
	if flags&(syscall.MSG_TRUNC|syscall.MSG_CTRUNC) != 0 || !utf8.Valid(packet[:n]) {
		return admissionRejected, ErrInvalid
	}
	var event Event
	if err := json.Unmarshal(packet[:n], &event); err != nil {
		return admissionRejected, ErrInvalid
	}
	canonical, err := json.Marshal(event)
	if err != nil || !bytes.Equal(packet[:n], canonical) {
		return admissionRejected, ErrInvalid
	}
	if event.Identity.Node != endpoint.node || event.Identity.Boot != endpoint.generation {
		return admissionRejected, errAdmissionIdentity
	}
	if err := spool.Put(event); err != nil {
		cause := fmt.Errorf("persisting CDR admission: %w", err)
		switch {
		case errors.Is(err, ErrFull):
			return admissionQueueFull, cause
		case errors.Is(err, ErrInvalid), errors.Is(err, ErrConflict):
			return admissionRejected, cause
		default:
			return admissionPersistError, cause
		}
	}

	written, err := conn.Write([]byte(admissionAck))
	if err == nil && written != len(admissionAck) {
		err = io.ErrShortWrite
	}
	if err != nil {
		return admissionAckError, err
	}
	return admissionAckSent, nil
}

func requireLocalProducer(conn *net.UnixConn, uid uint32) error {
	socket, err := conn.SyscallConn()
	if err != nil {
		return err
	}
	var creds *syscall.Ucred
	var socketErr error
	if err := socket.Control(func(fd uintptr) {
		kind, err := syscall.GetsockoptInt(int(fd), syscall.SOL_SOCKET, syscall.SO_TYPE)
		if err != nil {
			socketErr = err
			return
		}
		if kind != syscall.SOCK_SEQPACKET {
			socketErr = errAdmissionSocketType
			return
		}
		creds, socketErr = syscall.GetsockoptUcred(int(fd), syscall.SOL_SOCKET, syscall.SO_PEERCRED)
	}); err != nil {
		return err
	}
	if socketErr != nil {
		return socketErr
	}
	if creds.Uid != uid {
		return errAdmissionProducerUID
	}
	return nil
}
