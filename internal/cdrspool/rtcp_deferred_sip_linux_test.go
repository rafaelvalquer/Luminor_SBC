//go:build linux

package cdrspool

import (
	"bytes"
	"encoding/hex"
	"maps"
	"os"
	"path/filepath"
	"testing"

	"github.com/jackc/pgx/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

type deferredCommercial struct{ node, boot, call string }

type deferredWindow struct {
	start, end      int64
	ingress, egress uint32
	pending         bool
}

type deferredTimeline struct {
	id     deferredCommercial
	epochs map[int64]deferredWindow
}

type deferredIncarnation struct {
	session, generation string
	created             int64
}

func deferredProofLines(t *testing.T, proof, name string) [][]byte {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(proof, name))
	if err != nil {
		t.Fatal(err)
	}
	raw, complete := bytes.CutSuffix(raw, []byte{'\n'})
	if !complete {
		t.Fatalf("incomplete %s journal", name)
	}
	return bytes.Split(raw, []byte{'\n'})
}

func deferredTimelines(t *testing.T, proof string) map[deferredIncarnation]deferredTimeline {
	t.Helper()
	receipts := make(map[deferredCommercial][]rtcpWindowReceipt)
	for _, line := range deferredProofLines(t, proof, "windows.w2") {
		row, err := parseRTCPWindowLine(line, "fixture-node")
		if err != nil || row.sequence == 0 || row.identity.attempt != 1 || row.identity.branch != "" {
			t.Fatalf("expected a direct W2 receipt for attempt 1: %+v, %v", row, err)
		}
		id := deferredCommercial{row.identity.node, row.identity.boot, row.identity.call}
		receipts[id] = append(receipts[id], row)
	}
	if len(receipts) != 3 {
		t.Fatalf("want both offer directions and CANCEL, got %d identities", len(receipts))
	}
	answered, ended := make(map[deferredCommercial]bool), make(map[deferredCommercial]bool)
	for _, line := range deferredProofLines(t, proof, "journal") {
		event, err := parseJournalLine(line, "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		id := deferredCommercial{event.Identity.Node, event.Identity.Boot, event.Identity.Call}
		if event.Kind == "cdr.answered" && event.Attempt == 0 {
			answered[id] = true
		}
		if event.Kind == "cdr.ended" && event.Attempt == 1 {
			ended[id] = true
		}
	}
	if len(answered) != len(receipts) || len(ended) != len(receipts) {
		t.Fatal("CDR and W2 do not cover the same number of completed calls")
	}
	timelines := make(map[deferredIncarnation]deferredTimeline)
	for id, series := range receipts {
		if !answered[id] || !ended[id] {
			t.Fatalf("W2 attempt has no matching answered CDR: %+v", id)
		}
		bindings, err := coalesceRTCPWindowReceipts(series)
		if len(bindings) != 4 || err != nil {
			t.Fatalf("want initial OPEN and three deferred OPENs for %+v: %d, %v", id, len(bindings), err)
		}
		first := bindings[0]
		key := deferredIncarnation{first.Session, first.Generation, first.CreatedUS}
		if _, duplicate := timelines[key]; duplicate {
			t.Fatal("NG incarnation was attributed to more than one commercial attempt")
		}
		times := deferredTimeline{id: id, epochs: make(map[int64]deferredWindow, len(series)-1)}
		for i, binding := range bindings {
			times.epochs[binding.Epoch] = deferredWindow{binding.StartUS, binding.EndUS, binding.Ingress, binding.Egress, false}
			if i+1 < len(bindings) {
				// The CUT names the pending epoch until the following OPEN.
				cut := series[2*i+1]
				times.epochs[cut.next] = deferredWindow{cut.time, bindings[i+1].StartUS, binding.Ingress, binding.Egress, true}
			}
		}
		timelines[key] = times
	}
	return timelines
}

func TestPostgresRTCPDeferredSIPJournal(t *testing.T) {
	proof := os.Getenv("LUMINOR_RTCP_DEFERRED_SIP_PROOF_DIR")
	if proof == "" {
		t.Skip("requires the direct deferred SIP HEP and W2 capture")
	}
	binary := os.Getenv("LUMINOR_LAB_RTCP_ADMISSION_BINARY")
	if binary == "" {
		t.Fatal("set LUMINOR_LAB_RTCP_ADMISSION_BINARY for socket admission")
	}
	timelines := deferredTimelines(t, proof)
	type projected struct {
		id       deferredCommercial
		leg      string
		observed int64
		ssrc     int64
		kind     int16
	}
	type submission struct {
		frame []byte
		want  string
	}
	type coverage struct {
		id    deferredCommercial
		epoch int64
		leg   string
	}
	wantRows := make(map[projected]bool)
	seen := make(map[coverage]bool)
	var submissions []submission
	var firstAccepted []byte
	pending, ignored := 0, 0
	packets := readRTCPNativePackets(t, proof, "windows.hex")
	for _, packet := range packets {
		observation, err := mediatrace.DecodeRTCPHEP(packet, 271)
		if err != nil {
			t.Fatalf("invalid captured HEP observation: %v", err)
		}
		frame := encodeRTCPAdmission(t, rtcpAdmissionRequest{Version: 3, Packet: packet})
		if observation == nil {
			ignored++
			submissions = append(submissions, submission{frame, rtcpIgnored})
			continue
		}
		path := observation.Path
		if path == nil {
			t.Fatal("captured HEP report lacks a monologue path")
		}
		key := deferredIncarnation{hex.EncodeToString(observation.SessionKey[:]), hex.EncodeToString(path.Generation[:]), path.CreatedUS}
		times := timelines[key]
		interval, known := times.epochs[path.Epoch]
		if !known || observation.ObservedUS < interval.start || observation.ObservedUS >= interval.end {
			t.Fatalf("HEP epoch %d or observation time is outside the captured series", path.Epoch)
		}
		var leg string
		switch {
		case path.Source == interval.ingress && path.Destination == interval.egress:
			leg = "ingress"
		case path.Source == interval.egress && path.Destination == interval.ingress:
			leg = "egress"
		default:
			t.Fatalf("HEP epoch %d did not preserve the ordered monologue pair", path.Epoch)
		}
		seen[coverage{times.id, path.Epoch, leg}] = true
		if interval.pending {
			pending++
			submissions = append(submissions, submission{frame, rtcpRejected})
			continue
		}
		kind := int16(201)
		if observation.Sender != nil {
			kind = 200
		}
		wantRows[projected{times.id, leg, observation.ObservedUS, int64(observation.ReporterSSRC), kind}] = true
		if firstAccepted == nil {
			firstAccepted = frame
		}
		submissions = append(submissions, submission{frame, rtcpAccepted})
	}
	for _, times := range timelines {
		for epoch, interval := range times.epochs {
			for _, leg := range []string{"ingress", "egress"} {
				if !seen[coverage{times.id, epoch, leg}] {
					t.Fatalf("missing HEP for %+v on %s in epoch %d (pending=%v)", times.id, leg, epoch, interval.pending)
				}
			}
		}
	}

	ctx, pool, schema := rtcpPostgresProof(t)
	installRTCPWindowMigration(t, ctx, pool, schema)
	var writerRole bool
	if err := pool.QueryRow(ctx, "SELECT EXISTS (SELECT FROM pg_roles WHERE rolname='luminor_cdr_writer')").Scan(&writerRole); err != nil || !writerRole {
		t.Fatalf("provision luminor_cdr_writer before running the PostgreSQL proof: %v", err)
	}
	writer := rtcpWriterProof(t, ctx, pool, schema)
	if err := writer.Ping(ctx); err != nil {
		t.Fatalf("cannot use the CDR writer role: %v", err)
	}
	socket := rtcpAdmissionCommandProof(t, binary, schema, "--w2-journal")
	if got := rtcpExchange(t, socket, firstAccepted, nil, false); got != rtcpRetry {
		t.Fatalf("expected retry until the captured facts exist, got %q", got)
	}
	loadRTCPCaptureProofFacts(t, ctx, pool, writer, schema, proof)

	verifyRows := func() {
		t.Helper()
		table := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
		rows, err := pool.Query(ctx, "SELECT node,boot,logical_call,attempt,leg,capture_id,observed_us,reporter_ssrc,packet_type FROM "+table)
		if err != nil {
			t.Fatal(err)
		}
		defer rows.Close()
		got := make(map[projected]bool)
		for rows.Next() {
			var row projected
			var attempt, captureID int64
			if err := rows.Scan(&row.id.node, &row.id.boot, &row.id.call, &attempt, &row.leg, &captureID,
				&row.observed, &row.ssrc, &row.kind); err != nil {
				t.Fatal(err)
			}
			if attempt != 1 || captureID != 271 || !wantRows[row] || got[row] {
				t.Fatalf("unexpected PostgreSQL attribution: %+v on attempt %d, capture %d", row, attempt, captureID)
			}
			got[row] = true
		}
		if err := rows.Err(); err != nil {
			t.Fatal(err)
		}
		if !maps.Equal(got, wantRows) {
			t.Fatalf("stored %d unique observations, want %d from the confirmed windows", len(got), len(wantRows))
		}
	}
	for pass := 0; pass < 2; pass++ {
		for i, submission := range submissions {
			if got := rtcpExchange(t, socket, submission.frame, nil, false); got != submission.want {
				observation, err := mediatrace.DecodeRTCPHEP(packets[i], 271)
				if err == nil && observation != nil {
					err = rtcpW2Sink(writer, schema, "fixture-node")(ctx, *observation, nil)
					t.Logf("same-role W2 sink diagnostic at observed_us=%d, epoch=%d: %v",
						observation.ObservedUS, observation.Path.Epoch, err)
				}
				t.Fatalf("pass %d packet %d: admission replied %q, want %q", pass+1, i+1, got, submission.want)
			}
		}
		verifyRows()
	}
	t.Logf("%d HEP datagrams: %d admitted, %d pending rejected, %d ignored, %d unique PostgreSQL rows across %d CDRs; replay idempotent",
		len(submissions), len(submissions)-pending-ignored, pending, ignored, len(wantRows), len(timelines))
}
