//go:build linux

package cdrspool

import (
	"bytes"
	"context"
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
	return Event{
		Identity: Identity{
			Node: node, Boot: row.identity.boot, Call: row.identity.call,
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
	compare := "SELECT record=$6 FROM " + table + " WHERE (node,boot,logical_call,attempt,serial)=($1,$2,$3,$4,$5)"
	return func(ctx context.Context, event Event) error {
		var line string
		if event.Kind != rtcpWindowReceiptKind || len(event.CDR) > maxEventBytes || json.Unmarshal(event.CDR, &line) != nil {
			return ErrInvalid
		}
		canonical, err := parseRTCPWindowEvent([]byte(line), event.Identity.Node)
		if err != nil || canonical.Identity != event.Identity || canonical.Leg != event.Leg ||
			canonical.Attempt != event.Attempt || !bytes.Equal(canonical.CDR, event.CDR) {
			return ErrInvalid
		}
		return persistRoutingFact(ctx, pool, insert, compare, event.Identity.Node, event.Identity.Boot,
			event.Identity.Call, int64(event.Attempt), int64(uint32(event.Identity.Sequence)), line)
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
