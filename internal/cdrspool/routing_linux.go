//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"encoding/json"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
	"github.com/rafaelvalquer/Luminor_SBC/internal/routingtrace"
)

func parseRoutingAttemptLine(line []byte, node string) (Event, error) {
	if len(line) > maxEVIDatagram {
		return Event{}, ErrInvalid
	}
	fields := strings.Split(string(line), "|")
	relayMode := ""
	if len(fields) > 2 && fields[0] == "r4" {
		relayMode = fields[len(fields)-1]
		if relayMode != "standard" && relayMode != "w2" {
			return Event{}, ErrInvalid
		}
		fields = fields[1 : len(fields)-1]
	}
	r1 := len(fields) == 16 && fields[0] == "r1"
	r2 := len(fields) == 18 && fields[0] == "r2"
	r3 := len(fields) == 20 && fields[0] == "r3"
	if (!r1 && !r2 && !r3) || fields[1] != node || !eviDigest(fields[2], 16) || !eviDigest(fields[3], 32) {
		return Event{}, ErrInvalid
	}
	attempt, aErr := strconv.ParseUint(fields[4], 10, 32)
	seconds, sErr := strconv.ParseInt(fields[5], 10, 64)
	microseconds, uErr := strconv.ParseUint(fields[6], 10, 20)
	port, pErr := strconv.ParseUint(fields[12], 10, 16)
	retry, rErr := strconv.ParseUint(fields[15], 10, 16)
	if aErr != nil || sErr != nil || uErr != nil || pErr != nil || rErr != nil ||
		seconds < 1 || seconds > 253402300799 || microseconds >= 1_000_000 {
		return Event{}, ErrInvalid
	}
	optional := func(value string) string {
		if value == "-" {
			return ""
		}
		return value
	}
	route := routingtrace.Attempt{
		Number: uint32(attempt), ObservedUS: seconds*1_000_000 + int64(microseconds),
		Ingress: fields[7], Route: fields[8], Group: optional(fields[9]), Strategy: fields[10],
		Host: fields[11], Port: uint16(port), Profile: optional(fields[13]), MediaEngine: optional(fields[14]), RetryCode: uint16(retry),
		MediaRelayMode: relayMode,
	}
	if r2 || r3 {
		if fields[16] == "" || !eviDigest(fields[17], 32) {
			return Event{}, ErrInvalid
		}
		route.EgressTrunk = optional(fields[16])
		route.ProfileSHA256 = fields[17]
	}
	if r3 {
		route.Evaluation = parseRoutingEvaluation(fields[18], fields[19])
	}
	if !route.Valid() {
		return Event{}, ErrInvalid
	}
	payload, err := json.Marshal(route)
	if err != nil {
		return Event{}, err
	}
	return Event{
		Identity: Identity{Node: node, Boot: fields[2], Call: fields[3], Sequence: routingSequence(route.Number)},
		Leg:      eviEgressLeg, Attempt: route.Number, Kind: routingtrace.AttemptKind, CDR: payload,
	}, nil
}

func parseRoutingEvaluation(excluded, passed string) *routingtrace.Evaluation {
	evaluation := &routingtrace.Evaluation{
		Excluded: []routingtrace.CandidateExclusion{},
		Passed:   []routingtrace.AdmissionCheck{},
	}
	if excluded != "-" {
		for _, entry := range routingEvaluationTokens(excluded) {
			trunk, reason, _ := strings.Cut(entry, ":")
			evaluation.Excluded = append(evaluation.Excluded, routingtrace.CandidateExclusion{Trunk: trunk, Reason: reason})
		}
	}
	if passed != "-" {
		for _, entry := range routingEvaluationTokens(passed) {
			policy, scope, _ := strings.Cut(entry, ":")
			evaluation.Passed = append(evaluation.Passed, routingtrace.AdmissionCheck{Policy: policy, Scope: scope})
		}
	}
	return evaluation
}

func routingEvaluationTokens(field string) []string {
	// Accept the comma-separated prototype rows as well as the wire format.
	if strings.Contains(field, ",") {
		return strings.Split(field, ",")
	}
	return strings.Split(field, " ")
}

func routingSequence(attempt uint32) uint64 {
	return (1 << 34) + uint64(attempt)
}

const routingAdmissionSequence = 1 << 35

func parseRoutingLine(line []byte, node string) (Event, error) {
	if bytes.HasPrefix(line, []byte("m1|")) || bytes.HasPrefix(line, []byte("m2|")) ||
		bytes.HasPrefix(line, []byte("m3|")) || bytes.HasPrefix(line, []byte("mf1|")) {
		return parseMediaAttemptLine(line, node)
	}
	if bytes.HasPrefix(line, []byte("a1|")) || bytes.HasPrefix(line, []byte("a2|")) || bytes.HasPrefix(line, []byte("a3|")) {
		return parseRoutingAdmissionLine(line, node)
	}
	return parseRoutingAttemptLine(line, node)
}

func parseRoutingAdmissionLine(line []byte, node string) (Event, error) {
	fields := strings.Split(string(line), "|")
	if len(fields) != 13 || fields[1] != node ||
		!eviDigest(fields[2], 16) || !eviDigest(fields[3], 32) {
		return Event{}, ErrInvalid
	}
	seconds, secErr := strconv.ParseInt(fields[4], 10, 64)
	microseconds, usecErr := strconv.ParseUint(fields[5], 10, 20)
	code, codeErr := strconv.ParseUint(fields[12], 10, 16)
	if secErr != nil || usecErr != nil || codeErr != nil ||
		seconds < 1 || seconds > 253402300799 || microseconds >= 1_000_000 {
		return Event{}, ErrInvalid
	}
	admission := routingtrace.Admission{
		ObservedUS: seconds*1_000_000 + int64(microseconds), Ingress: fields[6], Route: fields[7],
		Group: fields[8], Policy: fields[9], Scope: fields[10], Cause: fields[11], SIPCode: uint16(code),
	}
	if admission.Route == "-" {
		admission.Route = ""
	}
	if admission.Group == "-" {
		admission.Group = ""
	}
	version := "a1"
	if admission.Policy == "routing" {
		switch admission.Cause {
		case "no_matching_route":
			version = "a2"
		case "no_healthy_trunk":
			version = "a3"
		}
	}
	if !admission.Valid() || fields[0] != version {
		return Event{}, ErrInvalid
	}
	payload, err := json.Marshal(admission)
	if err != nil {
		return Event{}, err
	}
	return Event{
		Identity: Identity{Node: node, Boot: fields[2], Call: fields[3], Sequence: admissionSequence(admission)},
		Kind:     routingtrace.AdmissionKind, CDR: payload,
	}, nil
}

func admissionSequence(admission routingtrace.Admission) uint64 {
	if admission.Policy == "routing" {
		// Separate physical observations in the local spool. PostgreSQL keeps
		// one projection per stateless transaction.
		return (1 << 40) + uint64(admission.ObservedUS)
	}
	return routingAdmissionSequence
}

// RoutingSink persists immutable facts independently from the commercial CDR rows.
func RoutingSink(pool *pgxpool.Pool, schema string) Sink {
	table := pgx.Identifier{schema, "call_routing_attempt"}.Sanitize()
	admissions := pgx.Identifier{schema, "routing_admission"}.Sanitize()
	media := pgx.Identifier{schema, "call_media_attempt"}.Sanitize()
	return func(ctx context.Context, event Event) error {
		key := event.Identity
		if event.Kind == mediatrace.AttemptKind {
			return persistMediaAttempt(ctx, pool, media, event)
		}
		if event.Kind == routingtrace.AdmissionKind {
			var admission routingtrace.Admission
			if event.Leg != "" || event.Attempt != 0 || json.Unmarshal(event.CDR, &admission) != nil ||
				!admission.Valid() || key.Sequence != admissionSequence(admission) {
				return ErrInvalid
			}
			identical := "observed_us=$4 AND facts=$5::jsonb"
			if admission.Policy == "routing" {
				identical = "$4::bigint > 0 AND (facts - 'observed_us')=($5::jsonb - 'observed_us')"
			}
			return persistRoutingFact(ctx, pool,
				"INSERT INTO "+admissions+" (node,boot,transaction_digest,observed_us,facts) VALUES ($1,$2,$3,$4,$5::jsonb) ON CONFLICT DO NOTHING",
				"SELECT "+identical+" FROM "+admissions+" WHERE (node,boot,transaction_digest)=($1,$2,$3)",
				key.Node, key.Boot, key.Call, admission.ObservedUS, event.CDR)
		}
		var attempt routingtrace.Attempt
		if event.Kind != routingtrace.AttemptKind || event.Leg != eviEgressLeg ||
			json.Unmarshal(event.CDR, &attempt) != nil || !attempt.Valid() ||
			event.Attempt != attempt.Number || event.Identity.Sequence != routingSequence(attempt.Number) {
			return ErrInvalid
		}
		return persistRoutingFact(ctx, pool,
			"INSERT INTO "+table+" (node,boot,logical_call,attempt,observed_us,facts) VALUES ($1,$2,$3,$4,$5,$6::jsonb) ON CONFLICT DO NOTHING",
			"SELECT observed_us=$5 AND facts=$6::jsonb FROM "+table+" WHERE (node,boot,logical_call,attempt)=($1,$2,$3,$4)",
			key.Node, key.Boot, key.Call, int64(attempt.Number), attempt.ObservedUS, event.CDR)
	}
}

func persistRoutingFact(ctx context.Context, pool *pgxpool.Pool, insert, compare string, args ...any) error {
	tx, err := pool.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if _, err := tx.Exec(ctx, "SET LOCAL synchronous_commit = on"); err != nil {
		return err
	}
	if err := writeImmutableFact(ctx, tx, insert, compare, args...); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func writeImmutableFact(ctx context.Context, tx pgx.Tx, insert, compare string, args ...any) error {
	tag, err := tx.Exec(ctx, insert, args...)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		var identical bool
		if err := tx.QueryRow(ctx, compare, args...).Scan(&identical); err != nil {
			return err
		}
		if !identical {
			return ErrConflict
		}
	}
	return nil
}
