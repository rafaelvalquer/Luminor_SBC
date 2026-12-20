//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"path/filepath"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const rtcpWindowReceiptKind = "media.rtcp_window"

func parseRTCPWindowEvent(line []byte, node string) (Event, error) {
	row, err := parseRTCPWindowLine(line, node)
	if err != nil || row.sequence == 0 {
		return Event{}, ErrInvalid
	}
	payload, err := json.Marshal(string(line))
	if err != nil {
		return Event{}, err
	}
	fingerprint := sha256.Sum256(line)
	return Event{
		Identity: Identity{
			Node: node, Boot: row.identity.boot, Call: row.identity.call + hex.EncodeToString(fingerprint[:]),
			Sequence: uint64(row.identity.attempt)<<32 | uint64(row.sequence),
		},
		Leg: eviEgressLeg, Attempt: row.identity.attempt, Kind: rtcpWindowReceiptKind, CDR: payload,
	}, nil
}

// RTCPWindowSink persists immutable W2 receipts. Receipts may arrive before
// their terminal media and CDR facts. The consumer verifies the sequence after
// replay, since the disk queue can deliver events in filename order.
func RTCPWindowSink(pool *pgxpool.Pool, schema string) Sink {
	table := pgx.Identifier{schema, "call_media_rtcp_window"}.Sanitize()
	insert := "INSERT INTO " + table + " (node,boot,logical_call,attempt,serial,record) VALUES ($1,$2,$3,$4,$5,$6) ON CONFLICT DO NOTHING"
	conflicts := pgx.Identifier{schema, "call_media_rtcp_window_conflict"}.Sanitize()
	markConflict := "INSERT INTO " + conflicts + " (node,boot,logical_call,attempt,serial,record)" +
		" SELECT $1,$2,$3,$4,$5,$6 WHERE NOT EXISTS (SELECT FROM " + table +
		" WHERE (node,boot,logical_call,attempt,serial)=($1,$2,$3,$4,$5) AND record COLLATE \"C\"=$6) ON CONFLICT DO NOTHING"
	return func(ctx context.Context, event Event) error {
		var line string
		if event.Kind != rtcpWindowReceiptKind || len(event.CDR) > maxEventBytes || json.Unmarshal(event.CDR, &line) != nil {
			return ErrInvalid
		}
		canonical, err := parseRTCPWindowEvent([]byte(line), event.Identity.Node)
		if err != nil {
			return err
		}
		// Old queued files use the logical call alone. New files also include
		// the record digest, so the local queue can retain either variant.
		legacy := canonical.Identity
		legacy.Call = legacy.Call[:64]
		if (canonical.Identity != event.Identity && legacy != event.Identity) || canonical.Leg != event.Leg ||
			canonical.Attempt != event.Attempt || !bytes.Equal(canonical.CDR, event.CDR) {
			return ErrInvalid
		}
		args := []any{legacy.Node, legacy.Boot, legacy.Call, int64(event.Attempt), int64(uint32(legacy.Sequence)), line}
		tx, err := pool.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
		if err != nil {
			return err
		}
		defer tx.Rollback(ctx)
		if _, err := tx.Exec(ctx, "SET LOCAL synchronous_commit = on"); err != nil {
			return err
		}
		tag, err := tx.Exec(ctx, insert, args...)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			// A new snapshot sees the winner if the insert waited on another
			// writer. An identical retry never creates a conflict record.
			if _, err := tx.Exec(ctx, markConflict, args...); err != nil {
				return err
			}
		}
		return tx.Commit(ctx)
	}
}

func startRTCPWindowReplay(ctx context.Context, config ServiceConfig, admissionDir string) (func() error, error) {
	path, state := config.RTCPWindowJournal, config.RTCPWindowStateDir
	uid, gid := config.EVI.PublisherUID, config.EVI.WriterGID
	if config.RTCPWindowSink == nil || !filepath.IsAbs(state) || filepath.Clean(state) != state ||
		!filepath.IsAbs(path) || filepath.Clean(path) != path || len(path)+len(journalPendingSuffix) >= 4096 ||
		len(filepath.Base(path))+len(journalPendingSuffix) > 255 || strings.HasSuffix(path, ".sealed") ||
		strings.HasSuffix(path, journalPendingSuffix) || uid == 0 || gid == 0 || uid == ^uint32(0) || gid == ^uint32(0) {
		return nil, ErrInvalid
	}
	routing := config.RoutingJournal
	if routing == "" && config.RoutingStateDir != "" && config.EVI.Journal != "" {
		routing = config.EVI.Journal + ".routing"
	}
	directories := []string{config.MetricsSocket, config.EVI.Socket, filepath.Join(state, journalCursorName), path}
	if config.RoutingStateDir != "" {
		directories = append(directories, filepath.Join(config.RoutingStateDir, journalCursorName))
	}
	for _, other := range []string{config.EVI.Journal, routing} {
		if other == "" {
			continue
		}
		if path == other || path+".sealed" == other || path+journalPendingSuffix == other ||
			other+".sealed" == path || other+journalPendingSuffix == path {
			return nil, ErrInvalid
		}
	}
	if config.EVI.Journal != "" && filepath.Dir(config.EVI.Journal) != filepath.Dir(path) {
		directories = append(directories, config.EVI.Journal)
	}
	if routing != "" && filepath.Dir(routing) != filepath.Dir(path) && filepath.Dir(routing) != filepath.Dir(config.EVI.Journal) {
		directories = append(directories, routing)
	}
	if err := validateDirectories(admissionDir, config.StateDir, directories...); err != nil {
		return nil, err
	}
	if err := validateJournalDirectory(path, uid, gid); err != nil {
		return nil, err
	}
	return startJournalWorkers(ctx, config, state, path, config.RTCPWindowSink, parseRTCPWindowEvent, "rtcp-window", nil)
}
