//go:build linux

package cdrspool

import (
	"context"
	"encoding/json"
	"reflect"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

var proofCallStart = time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)

func observedExample(t *testing.T, sequence uint64, kind string, seconds int, leg string, attempt uint32, response int16) Event {
	t.Helper()
	event := eventExample(sequence)
	event.Kind, event.Leg, event.Attempt = kind, leg, attempt
	payload := struct {
		ObservedAt  time.Time `json:"observed_at"`
		SIPResponse int16     `json:"sip_response,omitempty"`
	}{proofCallStart.Add(time.Duration(seconds) * time.Second), response}
	var err error
	event.CDR, err = json.Marshal(payload)
	if err != nil {
		t.Fatal(err)
	}
	return event
}

func readProjection(t *testing.T, ctx context.Context, pool *pgxpool.Pool, schema string, event Event) milestoneProjection {
	t.Helper()
	got, err := loadMilestones(ctx, pool, schema, event.Identity, event.Leg, event.Attempt)
	if err != nil {
		t.Fatal(err)
	}
	return got
}

func appendAndReplay(t *testing.T, ctx context.Context, spool *Spool, sink Sink, events ...Event) {
	t.Helper()
	for _, event := range events {
		if err := spool.Put(event); err != nil {
			t.Fatal(err)
		}
	}
	if err := spool.Replay(ctx, sink); err != nil {
		t.Fatal(err)
	}
}

func TestPostgresProjectsObservedMilestonesRegardlessOfArrivalOrder(t *testing.T) {
	t.Parallel()
	started := observedExample(t, 1, cdrStarted, 0, "", 0, 0)
	progressed := observedExample(t, 2, cdrProgressed, 3, "", 0, 180)
	progressedTie := observedExample(t, 3, cdrProgressed, 3, "", 0, 183)
	leg := observedExample(t, 4, cdrStarted, 1, "leg-a", 0, 0)
	failed := observedExample(t, 5, cdrEnded, 6, "leg-a", 1, 486)
	selectedStart := observedExample(t, 6, cdrStarted, 8, "leg-b", 2, 0)
	selected := observedExample(t, 7, cdrAnswered, 9, "leg-b", 2, 200)
	answered := observedExample(t, 8, cdrAnswered, 9, "", 0, 200)
	lost := observedExample(t, 9, cdrObservationLost, 12, "", 0, 0)
	selectedEnd := observedExample(t, 10, cdrEnded, 19, "leg-b", 2, 0)
	ended := observedExample(t, 11, cdrEnded, 20, "", 0, 0)
	inOrder := []Event{started, progressed, progressedTie, leg, failed, selectedStart, selected, answered, lost, selectedEnd, ended}
	scopes := []Event{started, leg, failed, selected}

	var ordered [4]milestoneProjection
	t.Run("ordered", func(t *testing.T) {
		ctx, pool, schema := postgresExample(t)
		sink := PostgresSink(pool, schema)
		for _, event := range inOrder {
			if err := sink(ctx, event); err != nil {
				t.Fatal(err)
			}
		}
		for index, scope := range scopes {
			ordered[index] = readProjection(t, ctx, pool, schema, scope)
		}
		expectPostgresEvents(t, ctx, pool, schema, started, inOrder[1:]...)
	})

	t.Run("late facts and restart", func(t *testing.T) {
		ctx, pool, schema := postgresExample(t)
		sink := PostgresSink(pool, schema)
		path := exampleDir(t)
		limits := Limits{Events: 8, Bytes: 8192}
		first := openExample(t, path, limits)
		appendAndReplay(t, ctx, first, sink, answered, progressedTie)
		if err := first.Close(); err != nil {
			t.Fatal(err)
		}
		reopened := openExample(t, path, limits)
		appendAndReplay(t, ctx, reopened, sink, lost)
		partial := readProjection(t, ctx, pool, schema, started)
		if partial.Answered == nil || partial.ObservationLost == nil || partial.Ended != nil ||
			partial.TotalMicros != nil || partial.BillableMicros != nil {
			t.Fatalf("the resumed collector invented a commercial end or duration: %+v", partial)
		}

		appendAndReplay(t, ctx, reopened, sink, ended)
		partial = readProjection(t, ctx, pool, schema, started)
		if partial.Started != nil || partial.TotalMicros != nil || partial.BillableMicros == nil || *partial.BillableMicros != 11_000_000 {
			t.Fatalf("an end without a start establishes only observed billable duration: %+v", partial)
		}
		appendAndReplay(t, ctx, reopened, sink, selectedEnd, selected, selectedStart, failed, leg, progressed, started)
		// Redelivery after an acknowledged replay stays idempotent.
		appendAndReplay(t, ctx, reopened, sink, ended, progressed)
		expectPostgresEvents(t, ctx, pool, schema, started, inOrder[1:]...)
		for index, scope := range scopes {
			projection := readProjection(t, ctx, pool, schema, scope)
			if !reflect.DeepEqual(projection, ordered[index]) {
				t.Errorf("arrival order changed projection for leg %q and attempt %d", scope.Leg, scope.Attempt)
			}
		}
		if session := readProjection(t, ctx, pool, schema, started); session.TotalMicros == nil || *session.TotalMicros != 20_000_000 ||
			session.BillableMicros == nil || *session.BillableMicros != 11_000_000 || session.Progressed == nil ||
			session.Progressed.SIPResponse == nil || *session.Progressed.SIPResponse != 180 || session.Ended == nil ||
			session.Ended.SIPResponse != nil {
			t.Errorf("commercial milestones did not preserve the observed duration, tie break and absent SIP code: %+v", session)
		}
		if projection := readProjection(t, ctx, pool, schema, leg); projection.Started == nil || projection.Ended != nil {
			t.Errorf("the failed attempt was incorrectly projected onto its whole leg: %+v", projection)
		}
		if projection := readProjection(t, ctx, pool, schema, failed); projection.Ended == nil || projection.Ended.SIPResponse == nil ||
			*projection.Ended.SIPResponse != 486 || projection.BillableMicros != nil {
			t.Errorf("the rejected attempt must keep its failure without inventing billing: %+v", projection)
		}
		if projection := readProjection(t, ctx, pool, schema, selected); projection.Answered == nil || projection.Ended == nil ||
			projection.Ended.UnixMicros != proofCallStart.Add(19*time.Second).UnixMicro() ||
			projection.TotalMicros == nil || *projection.TotalMicros != 11_000_000 || projection.BillableMicros != nil {
			t.Errorf("the selected attempt must keep its own end and total without commercial billing: %+v", projection)
		}
	})
}

func TestPostgresProjectsEVIOutcomesAndRetries(t *testing.T) {
	t.Parallel()
	for _, test := range []struct {
		name                 string
		final, first, second int16
	}{
		{"answered after failover", 200, 503, 200},
		{"both attempts fail", 486, 503, 486},
	} {
		t.Run(test.name, func(t *testing.T) {
			ctx, pool, schema := postgresExample(t)
			sink := PostgresSink(pool, schema)
			spool := openExample(t, exampleDir(t), Limits{Events: 8, Bytes: 8192})
			const start = 1796550000
			outcome := func(kind string, sequence uint64, offset int, status int16, scope string) Event {
				t.Helper()
				raw := eviOutcomeFixture(kind, sequence, start+offset, status, scope)
				event, err := parseEVINotification([]byte(raw), "sbc-a")
				if err != nil {
					t.Fatal(err)
				}
				return event
			}
			const first = `,"leg":"egress","attempt":1`
			const second = `,"leg":"egress","attempt":2`
			session := outcome(cdrStarted, 1, 0, 0, "")
			terminal := outcome(cdrEnded, 3, 12, test.final, "")
			attemptOne := outcome(cdrStarted, 4, 1, 0, first)
			attemptTwo := outcome(cdrStarted, 6, 4, 0, second)
			firstEnd := outcome(cdrEnded, 5, 4, test.first, first)
			secondEnd := outcome(cdrEnded, 7, 7, test.second, second)
			appendAndReplay(t, ctx, spool, sink, attemptTwo, firstEnd, terminal)
			appendAndReplay(t, ctx, spool, sink, session, attemptOne, secondEnd, terminal)
			expected := []Event{terminal, attemptOne, firstEnd, attemptTwo, secondEnd}
			if test.final == 200 {
				answered := outcome(cdrAnswered, 2, 7, 200, "")
				appendAndReplay(t, ctx, spool, sink, answered)
				expected = append(expected, answered)
			}
			expectPostgresEvents(t, ctx, pool, schema, session, expected...)

			projected := readProjection(t, ctx, pool, schema, session)
			if projected.Ended == nil || projected.Ended.SIPResponse == nil ||
				*projected.Ended.SIPResponse != test.final || projected.TotalMicros == nil || *projected.TotalMicros != 12_000_000 {
				t.Fatalf("unexpected commercial session: %+v", projected)
			}
			if test.final == 200 {
				if projected.BillableMicros == nil || *projected.BillableMicros != 5_000_000 {
					t.Fatalf("answered session has incorrect billable duration: %+v", projected)
				}
			} else if projected.Answered != nil || projected.BillableMicros != nil {
				t.Fatalf("failed session invented an answer or billable duration: %+v", projected)
			}
			for _, end := range []Event{firstEnd, secondEnd} {
				projected := readProjection(t, ctx, pool, schema, end)
				fact, err := decodeMilestone(end)
				if err != nil {
					t.Fatal(err)
				}
				if projected.Ended == nil || !reflect.DeepEqual(projected.Ended, fact) ||
					projected.TotalMicros == nil || *projected.TotalMicros != 3_000_000 || projected.BillableMicros != nil {
					t.Fatalf("unexpected projection for egress attempt %d: %+v", end.Attempt, projected)
				}
			}
		})
	}
}
