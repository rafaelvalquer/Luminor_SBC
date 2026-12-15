//go:build linux

package cdrspool

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"syscall"
)

const journalRecoveryName = "cdr.recovery.json"

// journalRecovery authorizes a single gap on an immutable, sealed CDR
// segment. The original bytes stay in the journal and its eventual archive.
type journalRecovery struct {
	Version   int    `json:"version"`
	Device    uint64 `json:"device"`
	Inode     uint64 `json:"inode"`
	Size      int64  `json:"size"`
	Offset    int64  `json:"offset"`
	Resume    int64  `json:"resume"`
	SHA256    string `json:"sha256"`
	GapSHA256 string `json:"gap_sha256"`
}

func journalRecoveryPath(path string) string {
	return filepath.Join(filepath.Dir(filepath.Dir(path)), journalRecoveryName)
}

func readJournalRecovery(path string, segment journalCursor) (*journalRecovery, error) {
	file, err := os.OpenFile(journalRecoveryPath(path), os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return nil, err
	}
	stat := info.Sys().(*syscall.Stat_t)
	if info.Mode() != 0644 || stat.Uid != 0 || stat.Gid != 0 || stat.Nlink != 1 || info.Size() <= 0 || info.Size() > 1024 {
		return nil, ErrInvalid
	}
	return decodeJournalRecovery(file, segment)
}

func decodeJournalRecovery(input io.Reader, segment journalCursor) (*journalRecovery, error) {
	decoder := json.NewDecoder(io.LimitReader(input, 1025))
	decoder.DisallowUnknownFields()
	var recovery journalRecovery
	if err := decoder.Decode(&recovery); err != nil || decoder.Decode(new(json.RawMessage)) != io.EOF ||
		recovery.Version != 1 || segment.Device != recovery.Device || segment.Inode != recovery.Inode ||
		recovery.Offset < 0 || recovery.Resume <= recovery.Offset || recovery.Resume >= recovery.Size ||
		recovery.Resume-recovery.Offset > maxEVIDatagram ||
		!eviDigest(recovery.SHA256, sha256.Size) || !eviDigest(recovery.GapSHA256, sha256.Size) {
		return nil, ErrInvalid
	}
	return &recovery, nil
}

func (recovery *journalRecovery) verify(ctx context.Context, sealed *os.File, node string, info os.FileInfo) error {
	if info.Size() != recovery.Size {
		return ErrInvalid
	}
	if recovery.Offset > 0 {
		var previous [1]byte
		if _, err := sealed.ReadAt(previous[:], recovery.Offset-1); err != nil || previous[0] != '\n' {
			return ErrInvalid
		}
	}
	gap := make([]byte, recovery.Resume-recovery.Offset)
	if _, err := sealed.ReadAt(gap, recovery.Offset); err != nil {
		return err
	}
	gapHash := sha256.Sum256(gap)
	if bytes.ContainsRune(gap, '\n') || hex.EncodeToString(gapHash[:]) != recovery.GapSHA256 {
		return ErrInvalid
	}
	var candidate [maxEVIDatagram + 1]byte
	size, err := sealed.ReadAt(candidate[:], recovery.Resume)
	if err != nil && !errors.Is(err, io.EOF) {
		return err
	}
	end := bytes.IndexByte(candidate[:size], '\n')
	if end < 0 {
		return ErrInvalid
	}
	if _, err := parseJournalLine(candidate[:end], node); err != nil {
		return err
	}
	originalLine := append(gap, candidate[:end]...)
	if _, err := parseJournalLine(originalLine, node); err == nil {
		// A recovery authorization must not consume an ordinary valid row.
		return ErrInvalid
	}

	digest := sha256.New()
	var block [64 * 1024]byte
	reader := io.NewSectionReader(sealed, 0, recovery.Size)
	for {
		if err := ctx.Err(); err != nil {
			return err
		}
		n, err := reader.Read(block[:])
		digest.Write(block[:n])
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return err
		}
	}
	after, err := sealed.Stat()
	if err != nil {
		return err
	}
	if after.Size() != info.Size() || after.ModTime() != info.ModTime() ||
		hex.EncodeToString(digest.Sum(nil)) != recovery.SHA256 {
		return ErrInvalid
	}
	return nil
}

// ValidateJournalRecovery is the read-only preflight for local maintenance.
// It validates every remaining record before the operator seals the segment.
func ValidateJournalRecovery(ctx context.Context, path, node string, uid, gid uint32, authorization io.Reader) error {
	file, identity, err := openJournal(path, uid, gid)
	if err != nil {
		return err
	}
	defer file.Close()
	proof, err := decodeJournalRecovery(authorization, identity)
	if err != nil {
		return err
	}
	info, err := file.Stat()
	if err != nil {
		return err
	}
	if err := proof.verify(ctx, file, node, info); err != nil {
		return err
	}
	lines := bufio.NewReaderSize(io.NewSectionReader(file, proof.Resume, proof.Size-proof.Resume), maxEVIDatagram+1)
	for {
		if err := ctx.Err(); err != nil {
			return err
		}
		line, err := lines.ReadSlice('\n')
		if errors.Is(err, io.EOF) && len(line) == 0 {
			return nil
		}
		if err != nil {
			return err
		}
		if _, err := parseJournalLine(line[:len(line)-1], node); err != nil {
			return err
		}
	}
}
