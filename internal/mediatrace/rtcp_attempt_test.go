package mediatrace

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/netip"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

func TestResolveRTCPAttemptEpochs(t *testing.T) {
	source := netip.MustParseAddrPort("192.0.2.1:20001")
	relay := netip.MustParseAddrPort("192.0.2.2:20003")
	session := sha256.Sum256([]byte("fixture-reused-session"))
	first := RTCPAttemptRef{Node: "lab", Attempt: 1, Leg: RTCPIngress}
	second := RTCPAttemptRef{Node: "lab", Attempt: 2, Leg: RTCPEgress}
	build := func(ref RTCPAttemptRef, capture uint32, source, relay netip.AddrPort, start, end int64) RTCPAttemptInterval {
		t.Helper()
		interval, err := NewRTCPAttemptInterval(ref, capture, session, source, relay, start, end)
		if err != nil {
			t.Fatal(err)
		}
		return interval
	}
	a := build(first, 271, source, relay, 10, 20)
	b := build(second, 271, source, relay, 20, 40)
	overlap := build(second, 271, source, relay, 19, 25)
	reversed := build(first, 271, relay, source, 10, 40)
	otherRelay := build(first, 271, source, netip.MustParseAddrPort("192.0.2.2:20005"), 10, 40)
	otherCapture := build(first, 272, source, relay, 10, 40)
	wrongLeg := first
	wrongLeg.Leg = RTCPEgress
	sameAttemptOtherLeg := build(wrongLeg, 271, source, relay, 10, 20)
	observation := RTCPObservation{
		CaptureID: 271, SessionKey: session, SourceKey: rtcpEndpointKey(session, source),
		DestinationKey: rtcpEndpointKey(session, relay),
	}
	for _, test := range []struct {
		name      string
		at        int64
		intervals []RTCPAttemptInterval
		want      RTCPAttemptRef
		err       error
	}{
		{"start_included", 10, []RTCPAttemptInterval{a, b}, first, nil},
		{"same_path_reassigned", 20, []RTCPAttemptInterval{a, b}, second, nil},
		{"end_excluded", 40, []RTCPAttemptInterval{a, b}, RTCPAttemptRef{}, ErrRTCPUnmatched},
		{"before_start", 9, []RTCPAttemptInterval{a}, RTCPAttemptRef{}, ErrRTCPUnmatched},
		{"source_and_relay_reversed", 15, []RTCPAttemptInterval{reversed}, RTCPAttemptRef{}, ErrRTCPUnmatched},
		{"same_ip_wrong_port", 15, []RTCPAttemptInterval{otherRelay}, RTCPAttemptRef{}, ErrRTCPUnmatched},
		{"other_capture", 15, []RTCPAttemptInterval{otherCapture}, RTCPAttemptRef{}, ErrRTCPUnmatched},
		{"overlap", 19, []RTCPAttemptInterval{overlap, a}, RTCPAttemptRef{}, ErrRTCPAmbiguous},
		{"conflicting_leg", 15, []RTCPAttemptInterval{a, sameAttemptOtherLeg}, RTCPAttemptRef{}, ErrRTCPAmbiguous},
		{"duplicate_binding", 15, []RTCPAttemptInterval{a, a}, first, nil},
	} {
		t.Run(test.name, func(t *testing.T) {
			observation.ObservedUS = test.at
			ref, err := ResolveRTCPAttempt(observation, test.intervals)
			if ref != test.want || !errors.Is(err, test.err) {
				t.Fatalf("attribution = %v, %v", ref, err)
			}
		})
	}
	observation.ObservedUS = 15
	observation.SessionKey = sha256.Sum256([]byte("other-session"))
	if _, err := ResolveRTCPAttempt(observation, []RTCPAttemptInterval{a}); !errors.Is(err, ErrRTCPUnmatched) {
		t.Fatal("unexpected session resolved to an attempt")
	}
	if _, err := NewRTCPAttemptInterval(first, 271, session, source, relay, 20, 20); !errors.Is(err, ErrRTCPInterval) {
		t.Fatal("empty interval accepted")
	}
}

func TestResolveRTCPAttemptCapture(t *testing.T) {
	directory := os.Getenv("LUMINOR_RTCP_HEP_ATTEMPT_DIR")
	if directory == "" {
		t.Skip("RTCP failover capture is not configured")
	}
	manifest, err := os.ReadFile(filepath.Join(directory, "attempts.json"))
	if err != nil {
		t.Fatal(err)
	}
	var rows []struct {
		Node, Generation, Session, Source, Relay, Leg string
		LogicalCall                                   string `json:"logical_call"`
		Attempt                                       uint32
		CaptureID                                     uint32 `json:"capture_id"`
		StartUS                                       int64  `json:"start_us"`
		EndUS                                         int64  `json:"end_us"`
	}
	if err := json.Unmarshal(manifest, &rows); err != nil || len(rows) != 4 {
		t.Fatalf("invalid interval evidence: %v", err)
	}
	entries := make([]RTCPAttemptInterval, 0, len(rows))
	decode := func(out []byte, value string) {
		t.Helper()
		if len(value) != 2*len(out) {
			t.Fatal("invalid digest length in fixture")
		}
		if _, err := hex.Decode(out, []byte(value)); err != nil {
			t.Fatal("invalid digest in fixture")
		}
	}
	for _, row := range rows {
		ref := RTCPAttemptRef{Node: row.Node, Attempt: row.Attempt}
		if row.Leg == "ingress" {
			ref.Leg = RTCPIngress
		} else if row.Leg == "egress" {
			ref.Leg = RTCPEgress
		}
		decode(ref.Boot[:], row.Generation)
		decode(ref.LogicalCall[:], row.LogicalCall)
		var session [32]byte
		decode(session[:], row.Session)
		entry, err := NewRTCPAttemptInterval(ref, row.CaptureID, session, netip.MustParseAddrPort(row.Source),
			netip.MustParseAddrPort(row.Relay), row.StartUS, row.EndUS)
		if err != nil {
			t.Fatal(err)
		}
		entries = append(entries, entry)
	}

	// The independent SIP/NG audit supplies the expected identity and leg.
	correlation, err := os.ReadFile(filepath.Join(directory, "correlation.json"))
	if err != nil {
		t.Fatal(err)
	}
	var evidence struct {
		Calls []struct {
			Call struct {
				Node, Generation string
				LogicalCall      string `json:"logical_call"`
			}
			Session  string `json:"ng_id_sha256"`
			Attempts []struct {
				Attempt     uint32
				RTCPQuality map[string]struct {
					Reporter uint32 `json:"reporter_ssrc"`
				} `json:"rtcp_quality"`
				Switch map[string]int `json:"rtcp_source_switch"`
			}
		}
	}
	if err := json.Unmarshal(correlation, &evidence); err != nil || len(evidence.Calls) != 2 {
		t.Fatalf("invalid SIP/NG correlation: %v", err)
	}
	expected := make(map[[32]byte]map[uint32]RTCPAttemptRef)
	wantReports := make(map[RTCPAttemptRef]int)
	for _, call := range evidence.Calls {
		var session [32]byte
		decode(session[:], call.Session)
		if len(call.Attempts) != 2 || call.Attempts[0].Attempt != 1 || call.Attempts[1].Attempt != 2 {
			t.Fatal("unexpected attempts in source evidence")
		}
		answered := call.Attempts[1]
		ref := RTCPAttemptRef{Node: call.Call.Node, Attempt: answered.Attempt}
		decode(ref.Boot[:], call.Call.Generation)
		decode(ref.LogicalCall[:], call.Call.LogicalCall)
		reporters := make(map[uint32]RTCPAttemptRef)
		expected[session] = reporters
		for tag, quality := range answered.RTCPQuality {
			ref.Leg = RTCPEgress
			if tag == "from_tag" {
				ref.Leg = RTCPIngress
			} else if tag != "to_tag" {
				t.Fatal("unexpected media tag in source evidence")
			}
			reporters[quality.Reporter] = ref
			wantReports[ref]++
		}
		// The fixture changes ingress. Only the stable egress reporter
		// contributes twice under one SSRC.
		for ssrc, samples := range answered.Switch {
			number, err := strconv.ParseUint(ssrc, 10, 32)
			if err != nil || (samples != 1 && samples != 2) {
				t.Fatal("invalid switched reporter evidence")
			}
			ref.Leg = RTCPIngress
			if samples == 2 {
				ref.Leg = RTCPEgress
			}
			reporters[uint32(number)] = ref
			wantReports[ref] += samples
		}
	}
	if len(expected) != 2 || len(wantReports) != 4 {
		t.Fatal("incomplete source evidence")
	}
	swapped := append([]RTCPAttemptInterval(nil), entries...)
	flipped := append([]RTCPAttemptInterval(nil), entries...)
	for index := range entries {
		for session, reporters := range expected {
			if session != entries[index].session {
				for _, other := range reporters {
					swapped[index].ref.LogicalCall = other.LogicalCall
					break
				}
			}
		}
		flipped[index].ref.Leg = RTCPLeg(3) - entries[index].ref.Leg
	}

	capture, err := os.ReadFile(filepath.Join(directory, "switch.hex"))
	if err != nil {
		t.Fatal(err)
	}
	reports := make(map[RTCPAttemptRef]int)
	for _, line := range strings.Fields(string(capture)) {
		packet, err := hex.DecodeString(line)
		if err != nil {
			t.Fatal(err)
		}
		event, err := DecodeRTCPHEP(packet, 271)
		if err != nil || event == nil {
			t.Fatalf("unexpected decode result: %v", err)
		}
		ref, err := ResolveRTCPAttempt(*event, entries)
		want, known := expected[event.SessionKey][event.ReporterSSRC]
		if err != nil || !known || ref != want {
			t.Fatalf("event did not match the independently verified call and reporter leg: %v", err)
		}
		for _, corrupt := range [][]RTCPAttemptInterval{swapped, flipped} {
			if wrong, err := ResolveRTCPAttempt(*event, corrupt); err == nil && wrong == want {
				t.Fatal("permuted identity or leg passed the independent attribution check")
			}
		}
		reports[ref] += len(event.Reports)
	}
	if len(reports) != len(wantReports) {
		t.Fatal("unexpected count of matched legs")
	}
	for ref, expected := range wantReports {
		if reports[ref] != expected {
			t.Fatal("incorrect report count for matched leg")
		}
	}
}
