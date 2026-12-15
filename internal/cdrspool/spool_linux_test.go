//go:build linux

package cdrspool

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"
)

func eventExample(sequence uint64) Event {
	return Event{
		Identity: Identity{Node: "sbc-a", Boot: "engine-1", Call: "logical-3", Sequence: sequence},
		Leg:      "egress-2",
		Attempt:  2,
		Kind:     "attempt.ended",
		CDR:      json.RawMessage(`{"response":486}`),
	}
}

func exampleDir(t *testing.T) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "spool")
	if err := os.Mkdir(path, 0700); err != nil {
		t.Fatal(err)
	}
	return path
}

func openExample(t *testing.T, path string, limits Limits) *Spool {
	t.Helper()
	spool, err := Open(path, limits)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := spool.Close(); err != nil {
			t.Error(err)
		}
	})
	return spool
}

func TestPutBatchConfirmsOnlyDurablePrefix(t *testing.T) {
	first, second, third := eventExample(1), eventExample(2), eventExample(3)
	conflict := second
	conflict.CDR = json.RawMessage(`{"response":480}`)
	for _, tc := range []struct {
		name string
		stop Event
		want error
	}{
		{"divergent duplicate", conflict, ErrConflict},
		{"quota exhausted", third, ErrFull},
	} {
		t.Run(tc.name, func(t *testing.T) {
			path := exampleDir(t)
			limits := Limits{Events: 2, Bytes: 4096}
			spool := openExample(t, path, limits)
			confirmed, err := spool.putBatch([]Event{first, first, second, tc.stop, eventExample(4)})
			if confirmed != 3 || !errors.Is(err, tc.want) {
				t.Fatalf("confirmed = %d, err = %v", confirmed, err)
			}
			if err := spool.Close(); err != nil {
				t.Fatal(err)
			}
			reopened := openExample(t, path, limits)
			got := make(map[uint64]bool)
			if err := reopened.Replay(context.Background(), func(_ context.Context, event Event) error {
				got[event.Identity.Sequence] = true
				return nil
			}); err != nil {
				t.Fatal(err)
			}
			if len(got) != 2 || !got[1] || !got[2] {
				t.Fatalf("unexpected restart projection: %v", got)
			}
		})
	}
}

func TestReplayAfterLostAcknowledgment(t *testing.T) {
	ctx := context.Background()
	path := exampleDir(t)
	limits := Limits{Events: 4, Bytes: 4096}
	event := eventExample(1)
	first := openExample(t, path, limits)
	if err := first.Put(event); err != nil {
		t.Fatal(err)
	}
	// Keep the transaction result across spool closes, like a separate sink.
	committed := map[Identity]Event{}
	offline := errors.New("storage offline")
	if err := first.Replay(ctx, func(context.Context, Event) error { return offline }); !errors.Is(err, offline) {
		t.Fatalf("outage result = %v", err)
	}
	if err := first.Close(); err != nil {
		t.Fatal(err)
	}
	second := openExample(t, path, limits)
	ackLost := errors.New("commit acknowledgment lost")
	if err := second.Replay(ctx, func(_ context.Context, got Event) error {
		committed[got.Identity] = got
		return ackLost
	}); !errors.Is(err, ackLost) {
		t.Fatalf("uncertain commit result = %v", err)
	}
	if err := second.Close(); err != nil {
		t.Fatal(err)
	}

	third := openExample(t, path, limits)
	replayed := 0
	if err := third.Replay(ctx, func(_ context.Context, got Event) error {
		replayed++
		prior, exists := committed[got.Identity]
		if !exists || prior.Kind != got.Kind || prior.Leg != got.Leg ||
			prior.Attempt != got.Attempt || string(prior.CDR) != string(got.CDR) {
			t.Errorf("retry did not match committed event: %#v", got)
		}
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	if replayed != 1 || len(committed) != 1 {
		t.Fatalf("replayed %d times, maintained %d committed events", replayed, len(committed))
	}
	if err := third.Close(); err != nil {
		t.Fatal(err)
	}
	fourth := openExample(t, path, limits)
	if err := fourth.Replay(ctx, func(context.Context, Event) error {
		t.Error("acknowledged event was still pending")
		return nil
	}); err != nil {
		t.Fatal(err)
	}
}

func TestLimitsAndPendingDuplicateAcrossRestart(t *testing.T) {
	event := eventExample(1)
	_, raw, err := encode(event)
	if err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		name   string
		limits Limits
	}{
		{"events", Limits{Events: 1, Bytes: 4096}},
		{"bytes", Limits{Events: 5, Bytes: int64(len(raw))}},
	} {
		t.Run(test.name, func(t *testing.T) {
			path := exampleDir(t)
			spool := openExample(t, path, test.limits)
			if err := spool.Put(event); err != nil {
				t.Fatal(err)
			}
			if _, err := Open(path, test.limits); !errors.Is(err, ErrBusy) {
				t.Fatalf("second writer result = %v", err)
			}
			if err := spool.Close(); err != nil {
				t.Fatal(err)
			}
			reopened := openExample(t, path, test.limits)
			checkUsage := func(events int, size int64) {
				t.Helper()
				want := QueueUsage{PendingEvents: events, PendingBytes: size, Limits: test.limits}
				got, err := reopened.Usage()
				if err != nil || got != want {
					t.Fatalf("usage = %+v, %v; want %+v", got, err, want)
				}
			}
			checkUsage(1, int64(len(raw)))
			if err := reopened.Put(event); err != nil {
				t.Fatalf("duplicate pending event: %v", err)
			}
			conflict := event
			conflict.CDR = json.RawMessage(`{"response":503}`)
			if err := reopened.Put(conflict); !errors.Is(err, ErrConflict) {
				t.Fatalf("conflicting event result = %v", err)
			}
			later := eventExample(2)
			if err := reopened.Put(later); !errors.Is(err, ErrFull) {
				t.Fatalf("exceeded limit result = %v", err)
			}
			checkUsage(1, int64(len(raw)))
			if err := reopened.Replay(context.Background(), func(context.Context, Event) error { return nil }); err != nil {
				t.Fatal(err)
			}
			checkUsage(0, 0)
			if err := reopened.Put(later); err != nil {
				t.Fatalf("accepted event after freeing capacity: %v", err)
			}
		})
	}
}

func TestInterruptedStageAndDamagedEvent(t *testing.T) {
	path := exampleDir(t)
	if err := os.WriteFile(filepath.Join(path, staged), []byte("unpublished"), 0600); err != nil {
		t.Fatal(err)
	}
	spool := openExample(t, path, Limits{Events: 2, Bytes: 4096})
	if _, err := os.Stat(filepath.Join(path, staged)); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("interrupted staged write result = %v", err)
	}
	event := eventExample(1)
	if err := spool.Put(event); err != nil {
		t.Fatal(err)
	}
	if err := spool.Close(); err != nil {
		t.Fatal(err)
	}
	filename := filepath.Join(path, eventName(event.Identity))
	_, raw, err := encode(event)
	if err != nil {
		t.Fatal(err)
	}
	raw[0] ^= 1
	if err := os.WriteFile(filename, raw, 0600); err != nil {
		t.Fatal(err)
	}
	reopened := openExample(t, path, Limits{Events: 2, Bytes: 4096})
	if err := reopened.Replay(context.Background(), func(context.Context, Event) error {
		t.Error("damaged event reached the sink")
		return nil
	}); !errors.Is(err, ErrInvalid) {
		t.Fatalf("damaged replay result = %v", err)
	}
	if _, err := os.Stat(filename); err != nil {
		t.Fatalf("damaged event was removed: %v", err)
	}
}

func TestAdmissionWhileSinkIsWaiting(t *testing.T) {
	spool := openExample(t, exampleDir(t), Limits{Events: 2, Bytes: 4096})
	if err := spool.Put(eventExample(1)); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	waiting := make(chan struct{})
	stopped := make(chan error, 1)
	go func() {
		stopped <- spool.Replay(ctx, func(ctx context.Context, _ Event) error {
			close(waiting)
			<-ctx.Done()
			return ctx.Err()
		})
	}()
	<-waiting
	if err := spool.Put(eventExample(2)); err != nil {
		t.Errorf("concurrent enqueue while sink waits: %v", err)
	}
	cancel()
	if err := <-stopped; !errors.Is(err, context.Canceled) {
		t.Fatalf("canceled sink result = %v", err)
	}
	var replayed int
	if err := spool.Replay(context.Background(), func(context.Context, Event) error {
		replayed++
		return nil
	}); err != nil || replayed != 2 {
		t.Fatalf("replayed %d, error = %v", replayed, err)
	}
}

func TestReplayAfterProcessExitWithoutClose(t *testing.T) {
	const marker = "LUMINOR_CDR_TEST_EXIT_DIR"
	limits := Limits{Events: 2, Bytes: 4096}
	event := eventExample(1)
	if path := os.Getenv(marker); path != "" {
		spool := openExample(t, path, limits)
		if err := spool.Put(event); err != nil {
			t.Fatal(err)
		}
		// Bypass test cleanup and release the flock only through process exit.
		os.Exit(0)
	}

	path := exampleDir(t)
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	child := exec.CommandContext(ctx, executable, "-test.run=^TestReplayAfterProcessExitWithoutClose$")
	child.Env = append(os.Environ(), marker+"="+path)
	if output, err := child.CombinedOutput(); err != nil {
		t.Fatalf("collector subprocess: %v\n%s", err, output)
	}
	spool := openExample(t, path, limits)
	replayed := 0
	if err := spool.Replay(ctx, func(_ context.Context, got Event) error {
		if got.Identity != event.Identity {
			t.Errorf("replayed wrong identity: %#v", got.Identity)
		}
		replayed++
		return nil
	}); err != nil || replayed != 1 {
		t.Fatalf("replayed %d after collector exit, error = %v", replayed, err)
	}
}

func TestRejectInvalidUTF8WithoutConsumingValidIdentity(t *testing.T) {
	for _, test := range []struct {
		name   string
		assign func(*Event, string)
	}{
		{"node", func(event *Event, value string) { event.Identity.Node = value }},
		{"boot", func(event *Event, value string) { event.Identity.Boot = value }},
		{"call", func(event *Event, value string) { event.Identity.Call = value }},
		{"leg", func(event *Event, value string) { event.Leg = value }},
		{"kind", func(event *Event, value string) { event.Kind = value }},
	} {
		t.Run(test.name, func(t *testing.T) {
			spool := openExample(t, exampleDir(t), Limits{Events: 1, Bytes: 4096})
			event := eventExample(1)
			legitimate := event
			test.assign(&event, "source\xff")
			test.assign(&legitimate, "source\uFFFD")
			if err := spool.Put(event); !errors.Is(err, ErrInvalid) {
				t.Fatalf("invalid UTF-8 result = %v", err)
			}
			if err := spool.Put(legitimate); err != nil {
				t.Fatalf("legitimate Unicode event: %v", err)
			}
			seen := 0
			if err := spool.Replay(context.Background(), func(_ context.Context, got Event) error {
				seen++
				if got.Identity != legitimate.Identity || got.Leg != legitimate.Leg || got.Kind != legitimate.Kind {
					t.Errorf("unexpected event %#v", got)
				}
				return nil
			}); err != nil || seen != 1 {
				t.Fatalf("replayed %d events, error = %v", seen, err)
			}
		})
	}
}
