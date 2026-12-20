//go:build linux

package cdrspool

import (
	"bytes"
	"cmp"
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

func readRTCPBindingFixture(t *testing.T, dir, name string, output any) {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(dir, name))
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(raw, output); err != nil {
		t.Fatal(err)
	}
}

func readRTCPNativePackets(t *testing.T, dir, name string) [][]byte {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(dir, name))
	if err != nil {
		t.Fatal(err)
	}
	var packets [][]byte
	for _, line := range strings.Fields(string(raw)) {
		packet, err := hex.DecodeString(line)
		if err != nil {
			t.Fatal(err)
		}
		packets = append(packets, packet)
	}
	return packets
}

func encodeRTCPAdmission(t *testing.T, request rtcpAdmissionRequest) []byte {
	t.Helper()
	raw, err := json.Marshal(request)
	if err != nil {
		t.Fatal(err)
	}
	return raw
}

// Older packet fixtures do not carry a CDR journal. Seed their known outcome.
func persistRTCPFixtureOutcome(t *testing.T, ctx context.Context, cdr Sink, ref mediatrace.RTCPAttemptRef) {
	t.Helper()
	event := observedExample(t, 1, cdrEnded, 1, eviEgressLeg, ref.Attempt, 200)
	event.Identity.Node = ref.Node
	event.Identity.Boot = hex.EncodeToString(ref.Boot[:])
	event.Identity.Call = hex.EncodeToString(ref.LogicalCall[:])
	if err := cdr(ctx, event); err != nil {
		t.Fatal(err)
	}
}

func TestPostgresRTCPNativeAdmission(t *testing.T) {
	dir := os.Getenv("LUMINOR_RTCP_NATIVE_PROOF_DIR")
	if dir == "" {
		t.Skip("requires verified RTCP monologue capture")
	}
	ctx, pool, schema := rtcpPostgresProof(t)
	var bindings []rtcpAdmissionBinding
	readRTCPBindingFixture(t, dir, "bindings.json", &bindings)
	if len(bindings) != 2 {
		t.Fatal("expected exactly two witnessed failovers")
	}
	bySession := make(map[string]rtcpAdmissionBinding)
	for _, binding := range bindings {
		var session [32]byte
		ref := mediatrace.RTCPAttemptRef{Node: "fixture-node", Attempt: binding.Attempt, NGBranch: binding.NGBranch}
		if _, err := hex.Decode(session[:], []byte(binding.Session)); err != nil ||
			!decodeRTCPCallRef(&ref, binding.Boot, binding.LogicalCall) || ref.Attempt != 2 || ref.NGBranch != "br2" {
			t.Fatalf("invalid native binding: %+v", binding)
		}
		bySession[binding.Session] = binding
		insertRTCPParent(t, ctx, pool, schema, ref, session)
		persistRTCPFixtureOutcome(t, ctx, PostgresSink(pool, schema), ref)
		ref.Attempt, ref.NGBranch = 1, ""
		insertRTCPParent(t, ctx, pool, schema, ref, session)
	}
	deliver := RTCPObservationSink(rtcpWriterProof(t, ctx, pool, schema), schema)
	var socket string
	if binary := os.Getenv("LUMINOR_LAB_RTCP_ADMISSION_BINARY"); binary != "" {
		socket = rtcpAdmissionCommandProof(t, binary, schema)
	} else {
		socket, _, _ = rtcpAdmissionProof(t, ctx, deliver)
	}
	table := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
	packets := readRTCPNativePackets(t, dir, "switch.hex")
	if len(packets) != 12 {
		t.Fatalf("unexpected capture size: %d", len(packets))
	}
	for index, packet := range packets {
		event, err := mediatrace.DecodeRTCPHEP(packet, 271)
		if err != nil || event == nil || event.Path == nil {
			t.Fatalf("missing native path: %v", err)
		}
		binding, exists := bySession[hex.EncodeToString(event.SessionKey[:])]
		if !exists {
			t.Fatal("unexpected session")
		}
		request := func(rows ...rtcpAdmissionBinding) []byte {
			return encodeRTCPAdmission(t, rtcpAdmissionRequest{Version: 2, Packet: packet, Bindings: &rows})
		}
		if index == 0 {
			legacy := encodeRTCPAdmission(t, rtcpAdmissionRequest{Version: 1, Packet: packet, Intervals: &[]rtcpAdmissionWindow{}})
			if got := rtcpExchange(t, socket, legacy, nil, false); got != rtcpRejected {
				t.Fatalf("V1 admitted a native path: %q", got)
			}
			wrongBranch := binding
			wrongBranch.Attempt = 1
			wrongGeneration := binding
			wrongGeneration.Generation = strings.Repeat("f", 32)
			wrongEpoch := binding
			wrongEpoch.Epoch++
			wrongCreation := binding
			wrongCreation.CreatedUS--
			wrongPair := binding
			wrongPair.Egress++
			outside := binding
			outside.EndUS = event.ObservedUS
			otherCall := binding
			otherCall.LogicalCall = strings.Repeat("1", 64)
			for _, test := range []struct {
				name, want string
				frame      []byte
			}{
				{"wrong-branch", rtcpRetry, request(wrongBranch)},
				{"wrong-generation", rtcpRejected, request(wrongGeneration)},
				{"wrong-epoch", rtcpRejected, request(wrongEpoch)},
				{"wrong-incarnation", rtcpRejected, request(wrongCreation)},
				{"wrong-pair", rtcpRejected, request(wrongPair)},
				{"overlapping-conflict", rtcpRejected, request(binding, wrongPair)},
				{"ambiguous-call", rtcpRejected, request(binding, otherCall)},
				{"exclusive-end", rtcpRejected, request(outside)},
			} {
				t.Run(test.name, func(t *testing.T) {
					if got := rtcpExchange(t, socket, test.frame, nil, false); got != test.want {
						t.Fatalf("got %q, want %q", got, test.want)
					}
				})
			}
		}
		for range 2 {
			if got := rtcpExchange(t, socket, request(binding), nil, false); got != rtcpAccepted {
				t.Fatalf("native replay rejected: %q", got)
			}
		}
		wantLeg := "egress"
		if event.Path.Source == binding.Ingress {
			wantLeg = "ingress"
		}
		packetType := int16(201)
		if event.Sender != nil {
			packetType = 200
		}
		var gotLeg string
		err = pool.QueryRow(ctx, "SELECT leg FROM "+table+
			" WHERE logical_call=$1 AND observed_us=$2 AND reporter_ssrc=$3 AND packet_type=$4",
			binding.LogicalCall, event.ObservedUS, int64(event.ReporterSSRC), packetType).Scan(&gotLeg)
		if err != nil || gotLeg != wantLeg {
			t.Fatalf("bad persisted direction: got %q, want %q (%v)", gotLeg, wantLeg, err)
		}
	}
	rows, err := pool.Query(ctx, "SELECT attempt, count(*), count(*) FILTER (WHERE leg='ingress') FROM "+table+
		" GROUP BY logical_call, attempt ORDER BY count(*)")
	if err != nil {
		t.Fatal(err)
	}
	counts, err := pgx.CollectRows(rows, pgx.RowToStructByPos[struct {
		Attempt        int64
		Total, Ingress int64
	}])
	if err != nil || len(counts) != 2 || counts[0].Attempt != 2 || counts[1].Attempt != 2 ||
		counts[0].Total != 4 || counts[0].Ingress != 2 || counts[1].Total != 8 || counts[1].Ingress != 4 {
		t.Fatalf("incorrect attribution: %+v (%v)", counts, err)
	}
}

func TestRTCPMonologueAdmissionExcludesMirror(t *testing.T) {
	dir := os.Getenv("LUMINOR_RTCP_NATIVE_PROOF_DIR")
	if dir == "" {
		t.Skip("requires verified RTCP monologue capture")
	}
	var fixture struct {
		Monologues [3]uint32
		Generation string
		Epochs     map[string]int64
		Created    [2]int64
	}
	readRTCPBindingFixture(t, dir, "fanout.json", &fixture)
	packets := readRTCPNativePackets(t, dir, "fanout.hex")
	if len(packets) != 5 || fixture.Created[0] <= 0 {
		t.Fatal("missing verified mirror fixture")
	}
	store := func(_ context.Context, event mediatrace.RTCPObservation, intervals []mediatrace.RTCPAttemptInterval) error {
		_, err := mediatrace.ResolveRTCPAttempt(event, intervals)
		return err
	}
	socket, _, _ := rtcpAdmissionProof(t, context.Background(), store)
	mirrors := 0
	for _, packet := range packets {
		event, err := mediatrace.DecodeRTCPHEP(packet, 271)
		if err != nil || event == nil || event.Path == nil {
			t.Fatalf("unexpected capture: %v", err)
		}
		start := fixture.Created[0]*1_000_000 + fixture.Created[1]
		bindings := []rtcpAdmissionBinding{{
			Session: hex.EncodeToString(event.SessionKey[:]), Boot: strings.Repeat("1", 32),
			LogicalCall: strings.Repeat("2", 64), Attempt: 1, CreatedUS: start, Generation: fixture.Generation, Epoch: fixture.Epochs[strconv.FormatUint(uint64(event.Sender.RTPTimestamp), 10)],
			Ingress: fixture.Monologues[0], Egress: fixture.Monologues[1], StartUS: start, EndUS: start + 60_000_000,
		}}
		request := rtcpAdmissionRequest{Version: 2, Packet: packet, Bindings: &bindings}
		want := rtcpAccepted
		if event.Path.Destination == fixture.Monologues[2] {
			mirrors++
			want = rtcpRejected
		}
		if got := rtcpExchange(t, socket, encodeRTCPAdmission(t, request), nil, false); got != want {
			t.Fatalf("unexpected mirror admission: %q, want %q", got, want)
		}
	}
	if mirrors != 1 {
		t.Fatalf("expected one rejected mirror and four accepted reports, saw %d mirror copies", mirrors)
	}
}

type rtcpEpochReceiptFixture struct {
	Generation   string `json:"generation"`
	Epoch        int64  `json:"epoch"`
	CreatedSec   int64  `json:"created_sec"`
	CreatedUSec  int64  `json:"created_usec"`
	ObservedSec  int64  `json:"observed_sec"`
	ObservedUSec int64  `json:"observed_usec"`
	From         uint32 `json:"from_monologue"`
	To           uint32 `json:"to_monologue"`
}

func (r rtcpEpochReceiptFixture) timestamp() int64 {
	return r.ObservedSec*1_000_000 + r.ObservedUSec
}

func TestPostgresRTCPEpochTransitions(t *testing.T) {
	dir := os.Getenv("LUMINOR_RTCP_NATIVE_PROOF_DIR")
	if dir == "" {
		t.Skip("requires verified RTCP renegotiation capture")
	}
	if _, err := os.Stat(filepath.Join(dir, "epochs.json")); os.IsNotExist(err) {
		t.Skip("requires the epoch fixture")
	}
	var fixture struct {
		Opened, Invalidated, Resumed rtcpEpochReceiptFixture
		Closed                       int64 `json:"closed_us"`
	}
	readRTCPBindingFixture(t, dir, "epochs.json", &fixture)
	packets := readRTCPNativePackets(t, dir, "epochs.hex")
	if len(packets) != 6 {
		t.Fatal("expected six captured RTCP reports")
	}
	ctx, pool, schema := rtcpPostgresProof(t)
	deliver := RTCPObservationSink(rtcpWriterProof(t, ctx, pool, schema), schema)
	var socket string
	if binary := os.Getenv("LUMINOR_LAB_RTCP_ADMISSION_BINARY"); binary != "" {
		socket = rtcpAdmissionCommandProof(t, binary, schema)
	} else {
		socket, _, _ = rtcpAdmissionProof(t, ctx, deliver)
	}
	ref := mediatrace.RTCPAttemptRef{Node: "fixture-node", Boot: [16]byte{1}, LogicalCall: [32]byte{2}, Attempt: 1}
	for index, packet := range packets {
		event, err := mediatrace.DecodeRTCPHEP(packet, 271)
		if err != nil || event == nil || event.Path == nil || event.Sender == nil {
			t.Fatalf("invalid fixture: %v", err)
		}
		if index == 0 {
			insertRTCPParent(t, ctx, pool, schema, ref, event.SessionKey)
			persistRTCPFixtureOutcome(t, ctx, PostgresSink(pool, schema), ref)
		}
		open := fixture.Opened
		binding := rtcpAdmissionBinding{
			Session: hex.EncodeToString(event.SessionKey[:]), Boot: hex.EncodeToString(ref.Boot[:]),
			LogicalCall: hex.EncodeToString(ref.LogicalCall[:]), Attempt: ref.Attempt,
			Generation: open.Generation, Epoch: open.Epoch, CreatedUS: open.CreatedSec*1_000_000 + open.CreatedUSec,
			Ingress: open.From, Egress: open.To, StartUS: open.timestamp(), EndUS: fixture.Invalidated.timestamp(),
		}
		resumed := binding
		resumed.Epoch, resumed.StartUS, resumed.EndUS = fixture.Resumed.Epoch, fixture.Resumed.timestamp(), fixture.Closed
		rows := []rtcpAdmissionBinding{binding, resumed}
		frame := encodeRTCPAdmission(t, rtcpAdmissionRequest{Version: 2, Packet: packet, Bindings: &rows})
		want := rtcpAccepted
		marker := event.Sender.RTPTimestamp
		if marker == 203 || marker == 204 {
			want = rtcpRejected
			// A stale collector window can still cover the event in time.
			// The producer's revision, not the timestamp alone, rejects it.
			stale := binding
			stale.EndUS = fixture.Closed
			staleRows := []rtcpAdmissionBinding{stale}
			staleFrame := encodeRTCPAdmission(t, rtcpAdmissionRequest{Version: 2, Packet: packet, Bindings: &staleRows})
			if got := rtcpExchange(t, socket, staleFrame, nil, false); got != rtcpRejected {
				t.Fatalf("pending report matched the stale revision: %q", got)
			}
		}
		if got := rtcpExchange(t, socket, frame, nil, false); got != want {
			t.Fatalf("marker %d: got %q, want %q", marker, got, want)
		}
	}
	table := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
	var total int
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+table).Scan(&total); err != nil || total != 4 {
		t.Fatalf("expected four attributed reports: count=%d err=%v", total, err)
	}
}

// TestPostgresRTCPWindowJournalReinvite consumes bindings witnessed by the
// OpenSIPS journal and cross-checked with the SIP/NG capture.
func TestPostgresRTCPWindowJournalReinvite(t *testing.T) {
	dir := os.Getenv("LUMINOR_RTCP_WINDOW_JOURNAL_PROOF_DIR")
	if dir == "" {
		t.Skip("requires the verified OpenSIPS journal and re-INVITE capture")
	}
	ctx, pool, schema := rtcpPostgresProof(t)
	facts, err := os.ReadFile(filepath.Join(dir, "routing"))
	if err != nil {
		t.Fatal(err)
	}
	mediaTable := pgx.Identifier{schema, "call_media_attempt"}.Sanitize()
	parents := 0
	for _, line := range bytes.Split(facts, []byte{'\n'}) {
		if !bytes.HasPrefix(line, []byte("m1|")) && !bytes.HasPrefix(line, []byte("m2|")) {
			continue
		}
		event, err := parseMediaAttemptLine(line, "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		if err := persistMediaAttempt(ctx, pool, mediaTable, event); err != nil {
			t.Fatal(err)
		}
		parents++
	}
	if parents != 4 {
		t.Fatalf("expected terminal media facts from both failed and answered attempts, got %d", parents)
	}
	raw, err := os.ReadFile(filepath.Join(dir, "windows.w2"))
	sequenced := err == nil
	if os.IsNotExist(err) {
		raw, err = os.ReadFile(filepath.Join(dir, "windows.w1"))
	}
	if err != nil {
		t.Fatal(err)
	}
	lines, complete := bytes.CutSuffix(raw, []byte{'\n'})
	if !complete {
		t.Fatal("journal ends with a partial record")
	}
	type attemptIdentity struct {
		boot, call string
		attempt    uint32
	}
	sequences := make(map[attemptIdentity][]rtcpWindowReceipt)
	for _, line := range bytes.Split(lines, []byte{'\n'}) {
		row, err := parseRTCPWindowLine(line, "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		key := attemptIdentity{row.identity.boot, row.identity.call, row.identity.attempt}
		sequences[key] = append(sequences[key], row)
	}
	var rows []rtcpAdmissionBinding
	for _, sequence := range sequences {
		if sequenced {
			if len(sequence) != 4 || sequence[0].sequence != 1 {
				t.Fatal("expected two sequenced intervals per attempt")
			}
			if got, err := coalesceRTCPWindowReceipts(sequence[2:]); err == nil || got != nil {
				t.Fatal("a remaining open/close pair did not prove the missing prefix")
			}
		}
		bindings, err := coalesceRTCPWindowReceipts(sequence)
		if err != nil {
			t.Fatal(err)
		}
		rows = append(rows, bindings...)
	}
	// The packet-capture oracle and production-format parser must agree.
	var expected []rtcpAdmissionBinding
	readRTCPBindingFixture(t, dir, "bindings.json", &expected)
	slices.SortFunc(rows, compareRTCPFixtureBinding)
	slices.SortFunc(expected, compareRTCPFixtureBinding)
	if !slices.Equal(rows, expected) {
		t.Fatal("coalesced journal disagrees with the independent packet-capture oracle")
	}
	bySession := make(map[string][]rtcpAdmissionBinding)
	for _, row := range rows {
		if row.Attempt != 2 || row.NGBranch != "br2" || row.Epoch <= 0 || row.Generation == "" {
			t.Fatalf("unexpected answer binding: %+v", row)
		}
		bySession[row.Session] = append(bySession[row.Session], row)
	}
	if len(rows) != 4 || len(bySession) != 2 {
		t.Fatal("expected four verified epochs across two sessions")
	}
	writer := rtcpWriterProof(t, ctx, pool, schema)
	packets := readRTCPNativePackets(t, dir, "windows.hex")
	var socket string
	if sequenced {
		installRTCPWindowMigration(t, ctx, pool, schema)
		binary := os.Getenv("LUMINOR_LAB_RTCP_ADMISSION_BINARY")
		if binary == "" {
			t.Skip("requires the Linux spool executable to verify packet-only W2 admission")
		}
		socket = rtcpAdmissionCommandProof(t, binary, schema, "--w2-journal")
		frame := encodeRTCPAdmission(t, rtcpAdmissionRequest{Version: 3, Packet: packets[0]})
		if got := rtcpExchange(t, socket, frame, nil, false); got != rtcpRetry {
			t.Fatalf("expected retry before W2 import, got %q", got)
		}
		write := RTCPWindowSink(writer, schema)
		for _, line := range bytes.Split(lines, []byte{'\n'}) {
			event, err := parseRTCPWindowEvent(line, "fixture-node")
			if err != nil {
				t.Fatal(err)
			}
			if err := write(ctx, event); err != nil {
				t.Fatal(err)
			}
		}
		for _, request := range []rtcpAdmissionRequest{
			{Version: 2, Packet: packets[0], Bindings: &rows},
			{Version: 3, Packet: packets[0], Bindings: &rows},
		} {
			if got := rtcpExchange(t, socket, encodeRTCPAdmission(t, request), nil, false); got != rtcpRejected {
				t.Fatalf("W2 socket accepted external binding: %q", got)
			}
		}
	} else if binary := os.Getenv("LUMINOR_LAB_RTCP_ADMISSION_BINARY"); binary != "" {
		socket = rtcpAdmissionCommandProof(t, binary, schema)
	} else {
		socket, _, _ = rtcpAdmissionProof(t, ctx, RTCPObservationSink(writer, schema))
	}
	terminalRows, err := os.ReadFile(filepath.Join(dir, "journal"))
	if err != nil {
		t.Fatal(err)
	}
	terminalLines, complete := bytes.CutSuffix(terminalRows, []byte{'\n'})
	if !complete {
		t.Fatal("CDR journal ends with a partial record")
	}
	var cdrEvents []Event
	for _, line := range bytes.Split(terminalLines, []byte{'\n'}) {
		event, err := parseJournalLine(line, "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		cdrEvents = append(cdrEvents, event)
	}
	if len(cdrEvents) != 14 {
		t.Fatalf("expected 14 CDR records, got %d", len(cdrEvents))
	}
	cdr := PostgresSink(pool, schema)
	accepted, pending := 0, 0
	acceptedFrames := make(map[string][]byte)
	for _, packet := range packets {
		observation, err := mediatrace.DecodeRTCPHEP(packet, 271)
		if err != nil || observation == nil || observation.Path == nil {
			t.Fatalf("invalid captured observation: %v", err)
		}
		bindings := bySession[hex.EncodeToString(observation.SessionKey[:])]
		if len(bindings) != 2 {
			t.Fatal("report escaped the two expected windows of its session")
		}
		want := rtcpRejected
		for _, binding := range bindings {
			if binding.Epoch == observation.Path.Epoch {
				want = rtcpAccepted
			}
		}
		request := rtcpAdmissionRequest{Version: 2, Packet: packet, Bindings: &bindings}
		if sequenced {
			request = rtcpAdmissionRequest{Version: 3, Packet: packet}
		}
		frame := encodeRTCPAdmission(t, request)
		if want == rtcpAccepted && accepted == 0 {
			if got := rtcpExchange(t, socket, frame, nil, false); got != rtcpRetry {
				t.Fatalf("expected retry before the CDR was committed, got %q", got)
			}
			for _, event := range cdrEvents {
				if err := cdr(ctx, event); err != nil {
					t.Fatal(err)
				}
			}
		}
		if got := rtcpExchange(t, socket, frame, nil, false); got != want {
			t.Fatalf("epoch %d: got %q, want %q", observation.Path.Epoch, got, want)
		}
		if want == rtcpAccepted {
			accepted++
			acceptedFrames[hex.EncodeToString(observation.SessionKey[:])] = frame
		} else {
			pending++
		}
	}
	table := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
	var persisted, refused int
	err = pool.QueryRow(ctx, "SELECT count(*),count(*) FILTER(WHERE attempt<>2) FROM "+table).Scan(&persisted, &refused)
	if err != nil || accepted != 20 || pending != 8 || persisted != accepted || refused != 0 {
		t.Fatalf("expected 20 accepted and 8 pending reports, got accepted=%d pending=%d persisted=%d refused=%d: %v",
			accepted, pending, persisted, refused, err)
	}
	t.Logf("after CDR replay: %d accepted, %d pending revisions rejected, %d rows attributed to failed attempts", persisted, pending, refused)
	if !sequenced {
		return
	}

	// Keep the already persisted observation, but withdraw the ACK when a
	// later CDR observation-loss marker or conflicting W2 variant is known.
	first := strings.Split(string(bytes.SplitN(lines, []byte{'\n'}, 2)[0]), "|")
	originalDigest := first[5]
	checkRTCPW2CandidateBounds(t, ctx, pool, writer, schema, socket, first, acceptedFrames[originalDigest])
	other := rows[len(rows)-1]
	if other.Session == originalDigest {
		other = rows[0]
	}
	lost := observedExample(t, 99, cdrObservationLost, 20, "", 0, 0)
	lost.Identity.Node, lost.Identity.Boot, lost.Identity.Call = "fixture-node", other.Boot, other.LogicalCall
	if err := cdr(ctx, lost); err != nil {
		t.Fatal(err)
	}
	if got := rtcpExchange(t, socket, acceptedFrames[other.Session], nil, false); got != rtcpRetry {
		t.Fatalf("replay after a late loss: %q, want RETRY", got)
	}

	// An additional incomplete series with the same digest could become a
	// competitor. The complete first attempt may not win prematurely.
	windowTable := pgx.Identifier{schema, "call_media_rtcp_window"}.Sanitize()
	receipt := append([]string(nil), first...)
	incompleteCall := strings.Repeat("f", 64)
	receipt[3] = incompleteCall
	event, err := parseRTCPWindowEvent([]byte(strings.Join(receipt, "|")), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	write := RTCPWindowSink(writer, schema)
	if err := write(ctx, event); err != nil {
		t.Fatal(err)
	}
	if got := rtcpExchange(t, socket, acceptedFrames[originalDigest], nil, false); got != rtcpRetry {
		t.Fatalf("replay with a competing incomplete series: %q, want RETRY", got)
	}
	if _, err := pool.Exec(ctx, "DELETE FROM "+windowTable+" WHERE logical_call=$1", incompleteCall); err != nil {
		t.Fatal(err)
	}

	var alternate [32]byte
	alternate[0] = 0xee
	receipt = append([]string(nil), first...)
	receipt[5] = hex.EncodeToString(alternate[:])
	variant, err := parseRTCPWindowEvent([]byte(strings.Join(receipt, "|")), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	if err := write(ctx, variant); err != nil {
		t.Fatal(err)
	}
	if got := rtcpExchange(t, socket, acceptedFrames[originalDigest], nil, false); got != rtcpConflict {
		t.Fatalf("replay after W2 conflict: %q, want CONFLICT", got)
	}
	observation, err := mediatrace.DecodeRTCPHEP(packets[0], 271)
	if err != nil || observation == nil {
		t.Fatalf("invalid capture for alternate digest check: %v", err)
	}
	observation.SessionKey = alternate
	if err := rtcpW2Sink(writer, schema, "fixture-node")(ctx, *observation, nil); !errors.Is(err, ErrConflict) {
		t.Fatalf("alternate conflict digest escaped the veto: %v", err)
	}
	var after int
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+table).Scan(&after); err != nil || after != 20 {
		t.Fatalf("late evidence changed the persisted history: %d %v", after, err)
	}
	t.Log("late CDR loss, competing incomplete series, and both conflict digests vetoed re-attribution")
}

func checkRTCPW2CandidateBounds(t *testing.T, ctx context.Context, pool, writer *pgxpool.Pool,
	schema, socket string, first []string, frame []byte,
) {
	t.Helper()
	write := RTCPWindowSink(writer, schema)
	var candidates []string
	created, err := strconv.ParseInt(first[11], 10, 64)
	if err != nil {
		t.Fatal(err)
	}
	for i := 1; i <= 15; i++ {
		line := slices.Clone(first)
		line[3] = fmt.Sprintf("%064x", i)
		candidates = append(candidates, line[3])
		// Keep the native creation identity so these attempts are actually
		// candidates, while their short historical windows do not match the report.
		line[7], line[9], line[10], line[12] = "open", "1", "0", strconv.FormatInt(created+1, 10)
		line[13], line[14], line[15] = "0", "1", "1"
		open := strings.Join(line, "|")
		line[7], line[12], line[14], line[15] = "close", strconv.FormatInt(created+2, 10), "0", "2"
		for _, record := range []string{open, strings.Join(line, "|")} {
			event, err := parseRTCPWindowEvent([]byte(record), "fixture-node")
			if err != nil {
				t.Fatal(err)
			}
			if err := write(ctx, event); err != nil {
				t.Fatal(err)
			}
		}
		if i == 14 {
			if got := rtcpExchange(t, socket, frame, nil, false); got != rtcpAccepted {
				t.Fatalf("32 candidate rows: got %q, want ACCEPTED", got)
			}
		}
	}
	if got := rtcpExchange(t, socket, frame, nil, false); got != rtcpRetry {
		t.Fatalf("candidate query overflow: got %q, want RETRY", got)
	}
	table := pgx.Identifier{schema, "call_media_rtcp_window"}.Sanitize()
	if _, err := pool.Exec(ctx, "DELETE FROM "+table+" WHERE logical_call=ANY($1::text[])", candidates); err != nil {
		t.Fatal(err)
	}
}

func compareRTCPFixtureBinding(a, b rtcpAdmissionBinding) int {
	if order := strings.Compare(a.Session, b.Session); order != 0 {
		return order
	}
	return cmp.Compare(a.Epoch, b.Epoch)
}
