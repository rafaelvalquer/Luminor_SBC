//go:build linux

package cdrspool

import (
	"context"
	"errors"
	"net"
	"testing"
	"time"
)

func heldSupervisorAdmission(t *testing.T, endpoint *admissionEndpoint, spool *Spool) func(Event) []byte {
	t.Helper()
	deadline := time.Now().Add(admissionIOTimeout)
	if err := endpoint.listener.SetDeadline(deadline); err != nil {
		t.Fatal(err)
	}
	producer, err := net.DialUnix("unixpacket", nil, endpoint.listener.Addr().(*net.UnixAddr))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { producer.Close() })
	if err := producer.SetDeadline(deadline); err != nil {
		t.Fatal(err)
	}
	conn, err := endpoint.accept()
	if err != nil {
		t.Fatal(err)
	}
	served := make(chan error, 1)
	go func() { served <- endpoint.serveAccepted(conn, spool) }()
	return func(event Event) []byte {
		packet, record := admissionPacket(t, event)
		if n, err := producer.Write(packet); n != len(packet) || err != nil {
			t.Fatalf("sending while draining = %d, %v", n, err)
		}
		var reply [64]byte
		if n, err := producer.Read(reply[:]); string(reply[:n]) != admissionAck || err != nil {
			t.Fatalf("reply while draining = %q, %v", reply[:n], err)
		}
		if err := <-served; err != nil {
			t.Fatal(err)
		}
		return record
	}
}

func TestAdmissionSupervisorReplacesListenerBeforeClosingDurableQueue(t *testing.T) {
	path := exampleDir(t)
	socket := admissionPath(t)
	limits := Limits{Events: 2, Bytes: 8192}
	supervisor, err := startAdmissionSupervisor(socket, "sbc-a", path, limits)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), admissionIOTimeout)
	defer cancel()
	t.Cleanup(func() {
		cleanup, stop := context.WithTimeout(context.Background(), admissionIOTimeout)
		defer stop()
		if err := supervisor.shutdown(cleanup); err != nil {
			t.Error(err)
		}
	})
	canceled, abandon := context.WithCancel(context.Background())
	abandon()

	first := supervisor.current
	firstEvent := admissionEvent(first)
	finishFirst := heldSupervisorAdmission(t, first, supervisor.spool)
	if got := supervisor.admissionSnapshot(); got != (admissionCounts{}) {
		t.Fatalf("pending connection counted as completed: %v", got)
	}
	if _, err := supervisor.replace(canceled); !errors.Is(err, context.Canceled) {
		t.Fatalf("replace while old connection holds the drain = %v", err)
	}
	if conn, err := net.DialUnix("unixpacket", nil, &net.UnixAddr{Name: socket, Net: "unixpacket"}); err == nil {
		conn.Close()
		t.Fatal("a replacement listener started before the old drain finished")
	}

	type replacement struct {
		endpoint *admissionEndpoint
		err      error
	}
	result := make(chan replacement, 1)
	go func() {
		endpoint, err := supervisor.replace(ctx)
		result <- replacement{endpoint: endpoint, err: err}
	}()
	firstRecord := finishFirst(firstEvent)
	checkAdmissionRecord(t, path, firstEvent, firstRecord)

	swapped := <-result
	if swapped.err != nil {
		t.Fatal(swapped.err)
	}
	second := swapped.endpoint
	secondEvent := admissionEvent(second)
	if firstEvent.Identity.Node != secondEvent.Identity.Node || firstEvent.Identity.Boot == secondEvent.Identity.Boot {
		t.Fatal("replacement must preserve the node and issue a new generation")
	}
	firstPacket, _ := admissionPacket(t, firstEvent)
	if err := exchangeAdmission(t, second.listener, supervisor.admitNext, firstPacket, false); !errors.Is(err, errAdmissionIdentity) {
		t.Fatalf("old generation accepted after replacement: %v", err)
	}

	finishSecond := heldSupervisorAdmission(t, second, supervisor.spool)
	// A replacement requesting the second drain must yield to terminal stop.
	if _, err := supervisor.replace(canceled); !errors.Is(err, context.Canceled) {
		t.Fatalf("second replacement before drain = %v", err)
	}
	go func() {
		endpoint, err := supervisor.replace(ctx)
		result <- replacement{endpoint: endpoint, err: err}
	}()
	if err := supervisor.shutdown(canceled); !errors.Is(err, context.Canceled) {
		t.Fatalf("terminal stop while the second connection holds the drain = %v", err)
	}
	if err := supervisor.admitNext(); !errors.Is(err, net.ErrClosed) {
		t.Fatalf("admission during terminal stop = %v", err)
	}
	secondRecord := finishSecond(secondEvent)
	checkAdmissionRecord(t, path, secondEvent, secondRecord)
	if replaced := <-result; replaced.endpoint != nil || !errors.Is(replaced.err, net.ErrClosed) {
		t.Fatalf("replacement after terminal stop = %+v", replaced)
	}
	if err := supervisor.shutdown(ctx); err != nil {
		t.Fatal(err)
	}
	if _, err := supervisor.replace(ctx); !errors.Is(err, net.ErrClosed) {
		t.Fatalf("replacement of terminal supervisor = %v", err)
	}

	if got, want := supervisor.admissionSnapshot(), (admissionCounts{admissionAckSent: 2, admissionRejected: 1}); got != want {
		t.Fatalf("snapshot after rotation and shutdown = %v, want %v", got, want)
	}

	reopened := openExample(t, path, limits)
	checkAdmissionRecord(t, path, firstEvent, firstRecord)
	checkAdmissionRecord(t, path, secondEvent, secondRecord)
	t.Run("PostgreSQL", func(t *testing.T) {
		ctx, pool, schema := postgresExample(t)
		if err := reopened.Replay(ctx, PostgresSink(pool, schema)); err != nil {
			t.Fatal(err)
		}
		expectPostgresEvents(t, ctx, pool, schema, firstEvent, secondEvent)
	})
}
