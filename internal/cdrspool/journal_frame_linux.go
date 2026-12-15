//go:build linux

package cdrspool

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"io"
	"math"
)

const (
	cdrFrameStart    = "@LUMINOR-CDR/2@|"
	cdrFrameEnd      = "|@END!"
	cdrFrameMaxBytes = len(cdrFrameStart) + sha256.Size*2 + 1 + maxEVIDatagram + len(cdrFrameEnd) + 1
	cdrFrameWindow   = 4 * cdrFrameMaxBytes
)

type journalFrameAudit struct {
	FrameGaps     uint64 `json:"FrameGaps,omitempty"`
	FrameGapBytes uint64 `json:"FrameGapBytes,omitempty"`
	FrameGapChain string `json:"FrameGapChain,omitempty"`
}

func (audit journalFrameAudit) valid() bool {
	if audit.FrameGaps == 0 {
		return audit.FrameGapBytes == 0 && audit.FrameGapChain == ""
	}
	return audit.FrameGapBytes >= audit.FrameGaps && eviDigest(audit.FrameGapChain, sha256.Size)
}

// recordGap binds the exact discarded bytes to a source inode and range.
// The original fragment remains in the journal for archive and investigation.
func (cursor *journalCursor) recordGap(gap []byte) error {
	if len(gap) == 0 {
		return nil
	}
	length := uint64(len(gap))
	if cursor.FrameGaps == math.MaxUint64 || math.MaxUint64-cursor.FrameGapBytes < length {
		return ErrInvalid
	}
	var entry [sha256.Size*2 + 4*8]byte
	if cursor.FrameGapChain != "" {
		if _, err := hex.Decode(entry[:sha256.Size], []byte(cursor.FrameGapChain)); err != nil {
			return ErrInvalid
		}
	}
	binary.BigEndian.PutUint64(entry[32:40], cursor.Device)
	binary.BigEndian.PutUint64(entry[40:48], cursor.Inode)
	binary.BigEndian.PutUint64(entry[48:56], uint64(cursor.Offset))
	binary.BigEndian.PutUint64(entry[56:64], length)
	digest := sha256.Sum256(gap)
	copy(entry[64:], digest[:])
	chain := sha256.Sum256(entry[:])
	cursor.FrameGaps++
	cursor.FrameGapBytes += length
	cursor.FrameGapChain = hex.EncodeToString(chain[:])
	return nil
}

func framePrefix(data []byte) bool {
	length := min(len(data), len(cdrFrameStart))
	return length > 0 && bytes.Equal(data[:length], []byte(cdrFrameStart)[:length])
}

func framedCDRIntent(data []byte) bool {
	if framePrefix(data) {
		return true
	}
	// A short write can stop anywhere in the marker, including just
	// before its internal '@'. The next complete marker may overlap it.
	for cut := 1; cut < min(len(data), len(cdrFrameStart)); cut++ {
		if !framePrefix(data[:cut]) {
			break
		}
		if framePrefix(data[cut:]) {
			return true
		}
	}
	return false
}

// frameAt accepts one complete frame anchored at the supplied offset. A
// reserved byte cannot occur in the body or its digest.
func frameAt(data []byte, node string) (Event, int, bool) {
	const bodyStart = len(cdrFrameStart) + sha256.Size*2 + 1
	if len(data) <= bodyStart || data[bodyStart-1] != '|' {
		return Event{}, 0, false
	}
	tag := bytes.IndexAny(data[bodyStart:], "@\n")
	if tag <= 0 || tag-1 > maxEVIDatagram {
		return Event{}, 0, false
	}
	bodyEnd := bodyStart + tag - 1
	if !bytes.HasPrefix(data[bodyEnd:], []byte(cdrFrameEnd)) {
		return Event{}, 0, false
	}
	body := data[bodyStart:bodyEnd]
	digest := sha256.Sum256(body)
	if string(data[len(cdrFrameStart):bodyStart-1]) != hex.EncodeToString(digest[:]) {
		return Event{}, 0, false
	}
	event, err := parseJournalLine(body, node)
	if err != nil {
		return Event{}, 0, false
	}
	return event, bodyEnd + len(cdrFrameEnd), true
}

// locateFramedCDR may pass a newline only if the next physical line also
// starts like a frame. This leaves legacy input and arbitrary bytes after a
// physical record boundary under the existing fail-closed policy.
func locateFramedCDR(data []byte, node string, snapshotEOF bool) (Event, int, int, error) {
	if !framedCDRIntent(data) {
		return Event{}, 0, 0, ErrInvalid
	}
	base := 0
	for len(data) > 0 {
		line, following, hasLF := bytes.Cut(data, []byte{'\n'})
		search := line
		for len(search) > 0 {
			found := bytes.Index(search, []byte(cdrFrameStart))
			if found < 0 {
				break
			}
			pos := len(line) - len(search) + found
			if event, length, ok := frameAt(line[pos:], node); ok {
				end := pos + length
				switch {
				case end == len(line) && hasLF:
					return event, base + pos, base + end + 1, nil
				case end == len(line) && snapshotEOF:
					return event, base + pos, base + end, nil
				case end < len(line):
					return event, base + pos, base + end, nil
				default:
					return Event{}, 0, 0, io.EOF
				}
			}
			// The next marker can start at the final '@' of a prior
			// truncated marker, so do not skip the full marker length.
			search = line[pos+1:]
		}
		if !hasLF || len(following) == 0 {
			break
		}
		if !framedCDRIntent(following) {
			return Event{}, 0, 0, ErrInvalid
		}
		base += len(line) + 1
		data = following
	}
	return Event{}, 0, 0, io.EOF
}

func readFramedCDR(reader *bufio.Reader, node string, cursor *journalCursor, remaining int64, sealed bool) (Event, error) {
	// The current buffer normally already contains the next full frame.
	// Grow lookahead only when the parser needs more bytes.
	window := max(reader.Buffered(), len(cdrFrameStart))
	for {
		data, peekErr := reader.Peek(window)
		if peekErr != nil && !errors.Is(peekErr, io.EOF) {
			return Event{}, peekErr
		}
		eof := errors.Is(peekErr, io.EOF) || int64(len(data)) == remaining
		event, gap, consumed, err := locateFramedCDR(data, node, eof)
		switch {
		case err == nil:
			if err := cursor.recordGap(data[:gap]); err != nil {
				return Event{}, err
			}
			cursor.FrameSeparatorPending = int64(consumed) == remaining && data[consumed-1] != '\n'
			if _, err := reader.Discard(consumed); err != nil {
				return Event{}, err
			}
			cursor.Offset += int64(consumed)
			return event, nil
		case !errors.Is(err, io.EOF):
			return Event{}, &journalRecordError{cursor.Offset, "malformed_frame", err}
		case eof:
			if sealed {
				return Event{}, &journalRecordError{cursor.Offset, "incomplete_sealed_frame", ErrInvalid}
			}
			return Event{}, io.EOF
		case window >= cdrFrameWindow:
			return Event{}, &journalRecordError{cursor.Offset, "frame_resync_limit", ErrInvalid}
		default:
			window = min(cdrFrameWindow, max(reader.Buffered()+1, window*2))
		}
	}
}
