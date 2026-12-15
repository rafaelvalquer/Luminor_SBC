//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"encoding/json"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

func parseMediaAttemptLine(line []byte, node string) (Event, error) {
	fields := strings.Split(string(line), "|")
	if len(fields) != 21 || fields[0] != "m1" || fields[1] != node ||
		!eviDigest(fields[2], 16) || !eviDigest(fields[3], 32) {
		return Event{}, ErrInvalid
	}
	attempt, attemptErr := strconv.ParseUint(fields[4], 10, 32)
	seconds, secondsErr := strconv.ParseUint(fields[5], 10, 64)
	microseconds, microsecondsErr := strconv.ParseUint(fields[6], 10, 20)
	if attemptErr != nil || secondsErr != nil || microsecondsErr != nil ||
		seconds < 1 || seconds > 253402300799 || microseconds >= 1_000_000 {
		return Event{}, ErrInvalid
	}
	var streams [4]*mediatrace.Counters
	for i := range streams {
		offset := 9 + i*3
		stream, err := parseMediaCounters(fields[offset], fields[offset+1], fields[offset+2])
		if err != nil {
			return Event{}, err
		}
		streams[i] = stream
	}
	branch := fields[8]
	if branch == "-" {
		branch = ""
	} else if branch == "" {
		return Event{}, ErrInvalid
	}
	observation := mediatrace.Attempt{
		Number: uint32(attempt), ObservedUS: int64(seconds*1_000_000 + microseconds),
		NGSessionSHA256: fields[7], Branch: branch,
		Ingress: mediatrace.Direction{RTP: streams[0], RTCP: streams[1]},
		Egress:  mediatrace.Direction{RTP: streams[2], RTCP: streams[3]},
	}
	if !observation.Valid() {
		return Event{}, ErrInvalid
	}
	payload, err := json.Marshal(observation)
	if err != nil {
		return Event{}, err
	}
	return Event{
		Identity: Identity{Node: node, Boot: fields[2], Call: fields[3], Sequence: mediaSequence(observation.Number)},
		Leg:      eviEgressLeg, Attempt: observation.Number, Kind: mediatrace.AttemptKind, CDR: payload,
	}, nil
}

func parseMediaCounters(packets, octets, errors string) (*mediatrace.Counters, error) {
	if packets == "-" && octets == "-" && errors == "-" {
		return nil, nil
	}
	p, pErr := strconv.ParseUint(packets, 10, 63)
	b, bErr := strconv.ParseUint(octets, 10, 63)
	e, eErr := strconv.ParseUint(errors, 10, 63)
	if pErr != nil || bErr != nil || eErr != nil {
		return nil, ErrInvalid
	}
	return &mediatrace.Counters{Packets: int64(p), Bytes: int64(b), Errors: int64(e)}, nil
}

func mediaSequence(attempt uint32) uint64 {
	return (1 << 36) + uint64(attempt)
}

func persistMediaAttempt(ctx context.Context, pool *pgxpool.Pool, table string, event Event) error {
	key := event.Identity
	var attempt mediatrace.Attempt
	if event.Leg != eviEgressLeg || !eviDigest(key.Boot, 16) || !eviDigest(key.Call, 32) ||
		json.Unmarshal(event.CDR, &attempt) != nil || !attempt.Valid() ||
		event.Attempt != attempt.Number || key.Sequence != mediaSequence(attempt.Number) {
		return ErrInvalid
	}
	// The m1 parser emits this canonical JSON. Verify it again after reading
	// the spool to reject unrecognized fields and incomplete counter triples.
	canonical, err := json.Marshal(attempt)
	if err != nil || !bytes.Equal(event.CDR, canonical) {
		return ErrInvalid
	}
	return persistRoutingFact(ctx, pool,
		"INSERT INTO "+table+" (node,boot,logical_call,attempt,observed_us,facts) VALUES ($1,$2,$3,$4,$5,$6::jsonb) ON CONFLICT DO NOTHING",
		"SELECT observed_us=$5 AND facts=$6::jsonb FROM "+table+" WHERE (node,boot,logical_call,attempt)=($1,$2,$3,$4)",
		key.Node, key.Boot, key.Call, int64(attempt.Number), attempt.ObservedUS, canonical)
}
