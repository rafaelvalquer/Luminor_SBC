//go:build linux

// Package cdrspool implements local durability and replay for CDR records.
package cdrspool

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"strings"
	"sync"
	"syscall"
	"unicode/utf8"

	"github.com/rafaelvalquer/Luminor_SBC/internal/callnumbers"
)

const maxEventBytes = 64 * 1024
const staged = ".staged"

var (
	ErrFull     = errors.New("CDR spool full")
	ErrBusy     = errors.New("CDR spool already open")
	ErrConflict = errors.New("conflicting CDR event")
	ErrInvalid  = errors.New("invalid CDR event")
)

// Identity is issued by the producer before first submission and retained on replay.
type Identity struct {
	Node     string
	Boot     string
	Call     string
	Sequence uint64
}

type Event struct {
	Identity Identity
	// Leg and Attempt stay stable for the same logical leg or egress attempt.
	// Attempt is zero for session and ingress events.
	Leg               string
	Attempt           uint32
	Kind              string
	CDR               json.RawMessage
	OriginNumber      string `json:"origin_number,omitempty"`
	DestinationNumber string `json:"destination_number,omitempty"`
}

type Limits struct {
	Events int
	Bytes  int64
}

// QueueUsage describes published records still owned by the open spool.
// It excludes temporary files and filesystem allocation overhead.
type QueueUsage struct {
	PendingEvents int
	PendingBytes  int64
	Limits        Limits
}

// Sink acknowledges only after a durable, idempotent transaction commits.
// A repeated ID must verify the same content and keep one commercial result.
type Sink func(context.Context, Event) error

// Spool owns the locked directory until Close. It accepts events while Replay waits
// for the sink. A sink must honor cancellation and may not call Replay or Close.
type Spool struct {
	files  *os.Root
	dir    *os.File
	limits Limits

	mu     sync.Mutex
	replay sync.Mutex
	closed bool
	count  int
	bytes  int64
}

// Usage returns a consistent snapshot of occupied queue slots and bytes.
func (s *Spool) Usage() (QueueUsage, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.closed {
		return QueueUsage{}, os.ErrClosed
	}
	return QueueUsage{PendingEvents: s.count, PendingBytes: s.bytes, Limits: s.limits}, nil
}

// Open expects a pre-created, durable private directory on a Linux filesystem
// that supports local flock, atomic rename and directory fsync.
func Open(path string, limits Limits) (*Spool, error) {
	if limits.Events < 1 || limits.Bytes < 1 {
		return nil, errors.New("CDR spool limits must be positive")
	}
	files, err := os.OpenRoot(path)
	if err != nil {
		return nil, err
	}
	dir, err := files.Open(".")
	if err != nil {
		files.Close()
		return nil, err
	}
	s := &Spool{files: files, dir: dir, limits: limits}
	if err := s.load(); err != nil {
		s.Close()
		return nil, err
	}
	return s, nil
}

func (s *Spool) load() error {
	info, err := s.dir.Stat()
	if err != nil {
		return err
	}
	if info.Mode().Perm() != 0700 || info.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) {
		return errors.New("CDR spool directory must have mode 0700 and belong to the service UID")
	}
	if err := syscall.Flock(int(s.dir.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		if errors.Is(err, syscall.EWOULDBLOCK) {
			return ErrBusy
		}
		return err
	}
	entries, err := fs.ReadDir(s.files.FS(), ".")
	if err != nil {
		return err
	}
	for _, entry := range entries {
		if !entry.Type().IsRegular() {
			return fmt.Errorf("%w: unexpected spool entry", ErrInvalid)
		}
		if entry.Name() == journalCursorName {
			continue
		}
		if entry.Name() == staged || entry.Name() == journalCursorStage {
			if err := s.files.Remove(entry.Name()); err != nil {
				return err
			}
			continue
		}
		name := strings.TrimSuffix(entry.Name(), ".cdr")
		if len(name) != sha256.Size*2 || name == entry.Name() {
			return fmt.Errorf("%w: unexpected spool entry name", ErrInvalid)
		}
		if _, err := hex.DecodeString(name); err != nil {
			return fmt.Errorf("%w: unexpected spool entry name", ErrInvalid)
		}
		info, err := entry.Info()
		if err != nil {
			return err
		}
		if info.Size() < sha256.Size || info.Size() > maxEventBytes {
			return fmt.Errorf("%w: invalid stored event size", ErrInvalid)
		}
		s.count++
		s.bytes += info.Size()
	}
	if s.count > s.limits.Events || s.bytes > s.limits.Bytes {
		return ErrFull
	}
	return s.dir.Sync()
}

// Put reserves space before writing and returns success only after publication
// is durable. An identical pending event does not consume another slot.
func (s *Spool) Put(event Event) error {
	name, record, err := encode(event)
	if err != nil {
		return err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.closed {
		return os.ErrClosed
	}
	if err := s.stageRecordLocked(name, record); err != nil {
		return err
	}
	return s.dir.Sync()
}

// putBatch reports only the prefix protected by the directory sync. A
// failed barrier leaves published files available for idempotent retry.
func (s *Spool) putBatch(events []Event) (int, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.closed {
		return 0, os.ErrClosed
	}
	var putErr error
	confirmed := 0
	for _, event := range events {
		name, record, err := encode(event)
		if err == nil {
			err = s.stageRecordLocked(name, record)
		}
		if err != nil {
			putErr = err
			break
		}
		confirmed++
	}
	if confirmed > 0 {
		if err := s.dir.Sync(); err != nil {
			return 0, errors.Join(putErr, err)
		}
	}
	return confirmed, putErr
}

// stageRecordLocked publishes a synced file but leaves the directory barrier
// to the caller. s.mu serializes quota accounting and staging.
func (s *Spool) stageRecordLocked(name string, record []byte) error {
	previous, err := s.files.ReadFile(name)
	if err == nil {
		if !bytes.Equal(previous, record) {
			return ErrConflict
		}
		return nil
	}
	if !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	size := int64(len(record))
	if s.count >= s.limits.Events || size > s.limits.Bytes-s.bytes {
		return ErrFull
	}
	if err := s.writeStaged(record); err != nil {
		return err
	}
	if err := s.files.Rename(staged, name); err != nil {
		return errors.Join(err, s.files.Remove(staged))
	}
	s.count++
	s.bytes += size
	return nil
}

func (s *Spool) writeStaged(record []byte) error {
	file, err := s.files.OpenFile(staged, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return err
	}
	_, err = file.Write(record)
	if err == nil {
		err = file.Sync()
	}
	if err := errors.Join(err, file.Close()); err != nil {
		return errors.Join(err, s.files.Remove(staged))
	}
	return nil
}

// Replay visits a snapshot of pending files. An unacknowledged or invalid event
// stays on disk. Replay stops on the first error so that the worker can report it.
func (s *Spool) Replay(ctx context.Context, sink Sink) error {
	return s.replayEvents(ctx, sink, nil)
}

// replayEvents can defer an individual delivery without removing its record.
// The condition is scoped to the caller; CDR replay still stops on any error.
func (s *Spool) replayEvents(ctx context.Context, sink Sink, deferred error) error {
	s.replay.Lock()
	defer s.replay.Unlock()
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		return os.ErrClosed
	}
	entries, err := fs.ReadDir(s.files.FS(), ".")
	s.mu.Unlock()
	if err != nil {
		return err
	}
	for _, entry := range entries {
		if err := ctx.Err(); err != nil {
			return err
		}
		if entry.Name() == journalCursorName || entry.Name() == journalCursorStage {
			continue
		}
		if err := s.replayEvent(ctx, sink, entry.Name()); err != nil && (deferred == nil || !errors.Is(err, deferred)) {
			return err
		}
	}
	return nil
}

func (s *Spool) replayEvent(ctx context.Context, sink Sink, name string) error {
	raw, err := s.files.ReadFile(name)
	if err != nil {
		return err
	}
	event, err := decode(name, raw)
	if err != nil {
		return err
	}
	if err := sink(ctx, event); err != nil {
		return err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.files.Remove(name); err != nil {
		return err
	}
	s.count--
	s.bytes -= int64(len(raw))
	return s.dir.Sync()
}

func (s *Spool) Close() error {
	s.replay.Lock()
	defer s.replay.Unlock()
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.closed {
		return nil
	}
	s.closed = true
	return errors.Join(s.dir.Close(), s.files.Close())
}

func encode(event Event) (string, []byte, error) {
	id := event.Identity
	if !validID(id.Node) || !validID(id.Boot) || !validID(id.Call) || id.Sequence == 0 ||
		!validID(event.Kind) || (event.Leg != "" && !validID(event.Leg)) || (event.Attempt > 0 && event.Leg == "") ||
		len(event.CDR) > maxEventBytes || !json.Valid(event.CDR) || !validObservedNumbers(event) {
		return "", nil, ErrInvalid
	}
	payload, err := json.Marshal(event)
	if err != nil {
		return "", nil, err
	}
	if len(payload) > maxEventBytes-sha256.Size {
		return "", nil, ErrInvalid
	}
	hash := sha256.Sum256(payload)
	return eventName(id), append(hash[:], payload...), nil
}

func validObservedNumbers(event Event) bool {
	if event.OriginNumber == "" && event.DestinationNumber == "" {
		return true
	}
	if event.Leg != "" || event.Attempt != 0 || event.Kind != cdrStarted || event.Identity.Sequence != 1 {
		return false
	}
	for _, number := range [...]string{event.OriginNumber, event.DestinationNumber} {
		if number == "" {
			continue
		}
		if canonical, ok := callnumbers.Normalize(number); !ok || number != canonical {
			return false
		}
	}
	return true
}

func validID(id string) bool {
	return id != "" && len(id) <= 128 && utf8.ValidString(id)
}

func eventName(id Identity) string {
	key, _ := json.Marshal(id) // Strings and a uint64 are always JSON-encodable.
	hash := sha256.Sum256(key)
	return hex.EncodeToString(hash[:]) + ".cdr"
}

func decode(name string, raw []byte) (Event, error) {
	var event Event
	if len(raw) < sha256.Size || len(raw) > maxEventBytes {
		return event, ErrInvalid
	}
	payload := raw[sha256.Size:]
	hash := sha256.Sum256(payload)
	if !bytes.Equal(raw[:sha256.Size], hash[:]) || json.Unmarshal(payload, &event) != nil || eventName(event.Identity) != name {
		return Event{}, ErrInvalid
	}
	return event, nil
}
