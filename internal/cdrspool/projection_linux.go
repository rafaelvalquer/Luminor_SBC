//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"encoding/json"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const (
	cdrStarted         = "cdr.started"
	cdrProgressed      = "cdr.progressed"
	cdrAnswered        = "cdr.answered"
	cdrEnded           = "cdr.ended"
	cdrObservationLost = "cdr.observation_lost"
)

// milestone carries one observed fact at UTC microsecond resolution. The phase
// stored with it tells which milestone was observed, including observation loss.
type milestone struct {
	UnixMicros  int64
	SIPResponse *int16
}

type milestoneProjection struct {
	Started         *milestone
	Progressed      *milestone
	Answered        *milestone
	Ended           *milestone
	ObservationLost *milestone
	TotalMicros     *int64
	BillableMicros  *int64
}

func decodeMilestone(event Event) (*milestone, error) {
	var firstCode, lastCode int16
	switch event.Kind {
	case cdrStarted, cdrObservationLost:
	case cdrProgressed:
		firstCode, lastCode = 100, 199
	case cdrAnswered:
		firstCode, lastCode = 200, 299
	case cdrEnded:
		firstCode, lastCode = 200, 699
	default:
		if strings.HasPrefix(event.Kind, "cdr.") {
			return nil, ErrInvalid
		}
		return nil, nil
	}

	var payload struct {
		ObservedAt  time.Time `json:"observed_at"`
		SIPResponse *int16    `json:"sip_response"`
	}
	decoder := json.NewDecoder(bytes.NewReader(event.CDR))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&payload); err != nil || payload.ObservedAt.IsZero() {
		return nil, ErrInvalid
	}
	if payload.SIPResponse != nil && (firstCode == 0 || *payload.SIPResponse < firstCode || *payload.SIPResponse > lastCode) {
		return nil, ErrInvalid
	}
	return &milestone{UnixMicros: payload.ObservedAt.UnixMicro(), SIPResponse: payload.SIPResponse}, nil
}

// The minimum (observed time, producer sequence) is deterministic across arrival
// orders. At equal precision, the earlier producer observation supplies the code.
func storeMilestone(ctx context.Context, tx pgx.Tx, table string, event Event, fact milestone) error {
	_, err := tx.Exec(ctx, "INSERT INTO "+table+" AS current_fact "+
		"(node, boot, logical_call, leg, attempt, phase, observed_us, sip_response, producer_sequence) "+
		"VALUES ($1, $2, $3, $4, $5, $6, $7, $8, ($9::text)::numeric) "+
		"ON CONFLICT (node, boot, logical_call, leg, attempt, phase) DO UPDATE "+
		"SET observed_us = EXCLUDED.observed_us, sip_response = EXCLUDED.sip_response, producer_sequence = EXCLUDED.producer_sequence "+
		"WHERE (EXCLUDED.observed_us, EXCLUDED.producer_sequence) < (current_fact.observed_us, current_fact.producer_sequence)",
		event.Identity.Node, event.Identity.Boot, event.Identity.Call, event.Leg, int64(event.Attempt), event.Kind,
		fact.UnixMicros, fact.SIPResponse, strconv.FormatUint(event.Identity.Sequence, 10))
	return err
}

// A blank leg and zero attempt identify the session. A named leg with zero
// attempt identifies the leg itself. An attempt belongs to its own named leg.
func loadMilestones(ctx context.Context, pool *pgxpool.Pool, schema string, id Identity, leg string, attempt uint32) (milestoneProjection, error) {
	var projection milestoneProjection
	table := pgx.Identifier{schema, "cdr_milestone"}.Sanitize()
	rows, err := pool.Query(ctx, "SELECT phase, observed_us, sip_response FROM "+table+
		" WHERE node = $1 AND boot = $2 AND logical_call = $3 AND leg = $4 AND attempt = $5",
		id.Node, id.Boot, id.Call, leg, int64(attempt))
	if err != nil {
		return projection, err
	}
	defer rows.Close()
	for rows.Next() {
		var phase string
		var fact milestone
		if err := rows.Scan(&phase, &fact.UnixMicros, &fact.SIPResponse); err != nil {
			return milestoneProjection{}, err
		}
		switch phase {
		case cdrStarted:
			projection.Started = &fact
		case cdrProgressed:
			projection.Progressed = &fact
		case cdrAnswered:
			projection.Answered = &fact
		case cdrEnded:
			projection.Ended = &fact
		case cdrObservationLost:
			projection.ObservationLost = &fact
		default:
			return milestoneProjection{}, ErrInvalid
		}
	}
	if err := rows.Err(); err != nil {
		return milestoneProjection{}, err
	}
	projection.TotalMicros = durationMicros(projection.Started, projection.Ended)
	if leg == "" && attempt == 0 && (projection.Started == nil || projection.Answered == nil ||
		projection.Started.UnixMicros <= projection.Answered.UnixMicros) {
		projection.BillableMicros = durationMicros(projection.Answered, projection.Ended)
	}
	return projection, nil
}

func durationMicros(start, end *milestone) *int64 {
	if start == nil || end == nil || end.UnixMicros < start.UnixMicros {
		return nil
	}
	duration := end.UnixMicros - start.UnixMicros
	return &duration
}
