//go:build linux

package cdrspool

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const (
	journalCursorName  = ".evi-journal-cursor"
	journalCursorStage = ".evi-journal-cursor-stage"
)

type journalCursor struct {
	Device uint64
	Inode  uint64
	Offset int64
	journalFrameAudit
	FrameSeparatorPending bool `json:"FrameSeparatorPending,omitempty"`
}

func loadJournalCursor(state string) (journalCursor, error) {
	var cursor journalCursor
	raw, err := os.ReadFile(filepath.Join(state, journalCursorName))
	if errors.Is(err, os.ErrNotExist) {
		return cursor, nil
	}
	if err != nil {
		return cursor, err
	}
	if err := json.Unmarshal(raw, &cursor); err != nil || cursor.Inode == 0 || cursor.Offset < 0 || !cursor.journalFrameAudit.valid() {
		return journalCursor{}, ErrInvalid
	}
	return cursor, nil
}

func saveJournalCursor(state string, cursor journalCursor) error {
	file, err := os.OpenFile(filepath.Join(state, journalCursorStage), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	err = json.NewEncoder(file).Encode(cursor)
	if err == nil {
		err = file.Sync()
	}
	if err := errors.Join(err, file.Close()); err != nil {
		return err
	}
	if err := os.Rename(file.Name(), filepath.Join(state, journalCursorName)); err != nil {
		return err
	}
	dir, err := os.Open(state)
	if err != nil {
		return err
	}
	return errors.Join(dir.Sync(), dir.Close())
}

// parseJournalLine uses the same contract as the datagram receiver. OpenSIPS
// appends a fixed row whose fields are never raw signaling or user input.
func parseJournalLine(line []byte, node string) (Event, error) {
	columns := strings.Split(string(line), "|")
	if len(columns) != 12 {
		return Event{}, ErrInvalid
	}
	fields := map[string]any{
		"node": columns[0], "generation": columns[1], "call": columns[2],
		"origin": columns[3], "kind": columns[5],
	}
	for _, field := range []struct {
		column int
		name   string
	}{
		{4, "worker"}, {6, "sequence"}, {7, "seconds"}, {8, "microseconds"}, {9, "status"}, {11, "attempt"},
	} {
		number, err := strconv.ParseUint(columns[field.column], 10, 64)
		if err != nil {
			return Event{}, ErrInvalid
		}
		if field.name != "attempt" || number != 0 {
			fields[field.name] = number
		}
	}
	if _, ok := fields["attempt"]; ok {
		fields["leg"] = "egress"
	}
	if columns[10] != "-" {
		fields["receive_socket"] = columns[10]
	}
	raw, err := json.Marshal(map[string]any{"jsonrpc": "2.0", "method": "E_LUMINOR_P7_CDR", "params": fields})
	if err != nil {
		return Event{}, err
	}
	return parseEVINotification(raw, node)
}

func openJournal(path string, uid, gid uint32) (*os.File, journalCursor, error) {
	file, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, journalCursor{}, err
	}
	info, err := file.Stat()
	if err != nil {
		file.Close()
		return nil, journalCursor{}, err
	}
	stat := info.Sys().(*syscall.Stat_t)
	if info.Mode() != 0640 || stat.Uid != uid || stat.Gid != gid || stat.Nlink != 1 {
		file.Close()
		return nil, journalCursor{}, ErrInvalid
	}
	return file, journalCursor{Device: stat.Dev, Inode: stat.Ino}, nil
}

func (cursor journalCursor) matches(file journalCursor) bool {
	return cursor.Device == file.Device && cursor.Inode == file.Inode
}

func validateJournalDirectory(path string, uid, gid uint32) error {
	parent, err := os.Lstat(filepath.Dir(path))
	if err != nil {
		return err
	}
	if !parent.IsDir() || parent.Mode().Perm() != 0750 || parent.Sys().(*syscall.Stat_t).Uid != uid || parent.Sys().(*syscall.Stat_t).Gid != gid {
		return ErrInvalid
	}
	return nil
}

type journalDecoder func([]byte, string) (Event, error)

// A publisher returns the durable prefix and an error for any short batch.
type journalPublisher func([]Event) (int, error)

const journalPendingSuffix = ".pending"
const journalPublishBatch = 8

func importDecodedJournal(ctx context.Context, path, state, node string, uid, gid uint32, cursor *journalCursor, put journalPublisher, decode journalDecoder, commercial bool) error {
	_, err := importDecodedJournalPass(ctx, path, state, node, uid, gid, cursor, put, decode, commercial)
	return err
}

// importDecodedJournalPass reports the active file actually read by this pass.
// A predecessor pass may advance the cursor to its successor without reading it.
func importDecodedJournalPass(ctx context.Context, path, state, node string, uid, gid uint32, cursor *journalCursor, put journalPublisher, decode journalDecoder, commercial bool) (journalCursor, error) {
	if err := validateJournalDirectory(path, uid, gid); err != nil {
		return journalCursor{}, err
	}
	active, successor, err := openJournal(path, uid, gid)
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return journalCursor{}, err
	}
	if active != nil {
		defer active.Close()
	}
	// The rotation marker must exist before the writer switches names. Check
	// after opening the active file so a fresh spool cannot skip its predecessor.
	if _, err := os.Lstat(path + journalPendingSuffix); err == nil {
		return journalCursor{}, ErrInvalid
	} else if !errors.Is(err, os.ErrNotExist) && !(active != nil && errors.Is(err, syscall.ENAMETOOLONG)) {
		return journalCursor{}, err
	}
	if active != nil {
		if cursor.matches(successor) {
			return successor, readJournal(ctx, active, state, node, cursor, successor, put, nil, decode, nil, commercial)
		}
	}

	// A sealed segment is immutable, including after a live writer handoff.
	sealed, predecessor, err := openJournal(path+".sealed", uid, gid)
	absent := errors.Is(err, os.ErrNotExist) || (active != nil && errors.Is(err, syscall.ENAMETOOLONG))
	if absent && cursor.Inode == 0 {
		if active == nil {
			return journalCursor{}, nil
		}
		return successor, readJournal(ctx, active, state, node, cursor, successor, put, nil, decode, nil, commercial)
	}
	if errors.Is(err, os.ErrNotExist) {
		return journalCursor{}, ErrInvalid
	}
	if err != nil {
		return journalCursor{}, err
	}
	defer sealed.Close()
	if active != nil && predecessor.matches(successor) {
		// The active file was opened before the name switch and the sealed
		// file after publication. Retry with a consistent pair.
		return journalCursor{}, ErrInvalid
	}
	if cursor.Inode != 0 && !cursor.matches(predecessor) {
		return journalCursor{}, ErrInvalid
	}
	finish := func() error {
		if active == nil {
			return nil // Keep the predecessor checkpoint until a successor exists.
		}
		successor.journalFrameAudit = cursor.journalFrameAudit
		if err := saveJournalCursor(state, successor); err != nil {
			return err
		}
		*cursor = successor
		return nil
	}
	var recovery *journalRecovery
	if commercial {
		recovery, err = readJournalRecovery(path, predecessor)
		if err != nil {
			return journalCursor{}, err
		}
	}
	return journalCursor{}, readJournal(ctx, sealed, state, node, cursor, predecessor, put, finish, decode, recovery, commercial)
}

func readJournal(ctx context.Context, file *os.File, state, node string, cursor *journalCursor, segment journalCursor, put journalPublisher, finishSealed func() error, decode journalDecoder, recovery *journalRecovery, commercial bool) error {
	info, err := file.Stat()
	if err != nil {
		return err
	}
	if info.Size() < cursor.Offset {
		return ErrInvalid
	}
	start := cursor.Offset
	recovering := recovery != nil && recovery.Offset == start
	if recovering {
		if err := recovery.verify(ctx, file, node, info); err != nil {
			return &journalRecordError{start, "invalid_recovery", err}
		}
		start = recovery.Resume
	}
	if _, err := file.Seek(start, io.SeekStart); err != nil {
		return err
	}

	segment.Offset = start
	segment.journalFrameAudit = cursor.journalFrameAudit
	segment.FrameSeparatorPending = commercial && !recovering && cursor.FrameSeparatorPending
	next, eof, readErr := readJournalPass(ctx, file, node, segment, info.Size(), finishSealed != nil, put, decode, commercial)
	if next.Offset != start {
		// The published prefix is durable. A crash before this checkpoint
		// can repeat the confirmed prefix, with the same event identities.
		if err := saveJournalCursor(state, next); err != nil {
			return errors.Join(readErr, err)
		}
		if recovering {
			slog.Info("CDR journal recovery applied", "fragment_offset", cursor.Offset, "resume_offset", start)
		}
		if next.FrameGaps > cursor.FrameGaps {
			slog.Info("CDR frame recovery committed", "fragment_ranges", next.FrameGaps-cursor.FrameGaps,
				"fragment_bytes", next.FrameGapBytes-cursor.FrameGapBytes, "offset", next.Offset)
		}
		*cursor = next
	}
	if readErr == nil && eof && finishSealed != nil && ctx.Err() == nil && (!recovering || next.Offset > start) {
		return finishSealed()
	}
	return readErr
}

type journalRecordError struct {
	offset  int64
	problem string
	cause   error
}

func (err *journalRecordError) Error() string { return err.problem }
func (err *journalRecordError) Unwrap() error { return err.cause }

func readJournalPass(ctx context.Context, file *os.File, node string, position journalCursor, size int64, sealed bool, put journalPublisher, decode journalDecoder, commercial bool) (journalCursor, bool, error) {
	reader := bufio.NewReaderSize(io.LimitReader(file, size-position.Offset), maxEVIDatagram+1)
	var events [journalPublishBatch]Event
	var ends [journalPublishBatch]journalCursor
	buffered := 0
	confirmed := position
	if commercial && position.FrameSeparatorPending {
		if first, _ := reader.Peek(1); len(first) > 0 {
			position.FrameSeparatorPending = false
			if first[0] == '\n' {
				if _, err := reader.Discard(1); err != nil {
					return confirmed, false, err
				}
				// This separator follows an event confirmed by a prior
				// checkpoint, so its removal does not depend on a new event.
				position.Offset++
				confirmed = position
			}
		}
	}
	flush := func() error {
		if buffered == 0 {
			return nil
		}
		n, err := put(events[:buffered])
		if n < 0 || n > buffered || (n != buffered && err == nil) {
			return errors.Join(ErrInvalid, err)
		}
		if n > 0 {
			confirmed = ends[n-1]
		}
		clear(events[:buffered])
		buffered = 0
		return err
	}
	var readErr error
	var eof bool
	// Bound each pass so a backlog does not delay service shutdown.
	for i := 0; i < 128 && ctx.Err() == nil; i++ {
		var event Event
		var err error
		first, _ := reader.Peek(1)
		if commercial && len(first) > 0 && first[0] == cdrFrameStart[0] {
			if reader.Size() < cdrFrameWindow {
				reader = bufio.NewReaderSize(reader, cdrFrameWindow)
			}
			event, err = readFramedCDR(reader, node, &position, size-position.Offset, sealed)
		} else {
			event, err = readLegacyJournalRecord(reader, node, &position, decode, sealed)
		}
		if errors.Is(err, io.EOF) {
			eof = position.Offset == size
			if sealed && !eof {
				readErr = ErrInvalid
			}
			break
		}
		if err != nil {
			readErr = err
			break
		}
		events[buffered], ends[buffered] = event, position
		buffered++
		if buffered == len(events) {
			if err := flush(); err != nil {
				return confirmed, false, err
			}
		}
	}
	if err := flush(); err != nil {
		// A publication error precedes any read error after that batch.
		return confirmed, false, err
	}
	return confirmed, eof, readErr
}

func readLegacyJournalRecord(reader *bufio.Reader, node string, position *journalCursor, decode journalDecoder, sealed bool) (Event, error) {
	line, err := reader.ReadSlice('\n')
	if errors.Is(err, io.EOF) && sealed && len(line) != 0 {
		return Event{}, &journalRecordError{position.Offset, "incomplete_sealed_record", ErrInvalid}
	}
	if errors.Is(err, bufio.ErrBufferFull) || len(line) > maxEVIDatagram+1 {
		return Event{}, &journalRecordError{position.Offset, "oversized_record", bufio.ErrBufferFull}
	}
	if err != nil {
		return Event{}, err
	}
	event, err := decode(line[:len(line)-1], node)
	if err != nil {
		return Event{}, &journalRecordError{position.Offset, "malformed_record", err}
	}
	position.Offset += int64(len(line))
	return event, nil
}
func replayJournalPass(ctx context.Context, path, state, node string, uid, gid uint32, cursor *journalCursor, spool *Spool, metrics *journalMetrics, decode journalDecoder, stream string) error {
	before := *cursor
	var routingBefore routingJournalProof
	if stream == "routing" && metrics != nil {
		// Hold the file open through the pass so rotation cannot reuse its inode.
		active, proof, err := openRoutingProvenanceJournal(path, uid, gid)
		if err == nil {
			defer active.Close()
			routingBefore = proof
		}
	}
	activeRead, err := importDecodedJournalPass(ctx, path, state, node, uid, gid, cursor, spool.putBatch, decode, stream == "cdr")
	if activeRead.Inode != routingBefore.inode || activeRead.Device != routingBefore.device {
		routingBefore = routingJournalProof{}
	}
	if metrics != nil && ctx.Err() == nil {
		metrics.observePass(path, uid, gid, *cursor, *cursor != before, err, routingBefore)
	}
	return err
}

func replayJournal(ctx context.Context, path, state, node string, uid, gid uint32, cursor journalCursor, spool *Spool, metrics *journalMetrics, decode journalDecoder, stream string) {
	ticker := time.NewTicker(time.Second)
	defer ticker.Stop()
	lastProblem := ""
	lastOffset := int64(-1)
	for ctx.Err() == nil {
		err := replayJournalPass(ctx, path, state, node, uid, gid, &cursor, spool, metrics, decode, stream)
		if err != nil {
			problem, offset := "io_or_admission", int64(-1)
			var recordErr *journalRecordError
			if errors.As(err, &recordErr) {
				problem, offset = recordErr.problem, recordErr.offset
			}
			if problem != lastProblem || offset != lastOffset {
				if recordErr == nil {
					slog.Warn("Journal replay paused; cursor retained", "stream", stream)
				} else {
					slog.Warn("Journal replay paused; cursor retained", "stream", stream, "record_problem", problem, "record_offset", recordErr.offset)
				}
			}
			lastProblem, lastOffset = problem, offset
		} else if lastProblem != "" {
			slog.Info("Journal replay resumed", "stream", stream)
			lastProblem = ""
		}
		select {
		case <-ticker.C:
		case <-ctx.Done():
		}
	}
}
