package mediatrace

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/netip"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

const reportJSON = `{"source_ssrc":9,"highest_seq_no":40,"ia_jitter":160,"lsr":1,"dlsr":2,"packets_lost":16777215,"fraction_lost":0}`
const receiverJSON = `{"type":201,"ssrc":6,"report_count":1,"report_blocks":[` + reportJSON + "]}"
const senderJSON = `{"type":200,"ssrc":6,"report_count":1,"report_blocks":[` + reportJSON + `],"sender_information":{"ntp_timestamp_sec":7,"ntp_timestamp_usec":2147483648,"rtp_timestamp":8,"packets":9,"octets":10},"sdes_information":[{"text":"private-fixture"}]}`

func rtcpHEP(payload string, protocol byte) []byte {
	return rtcpHEPAddresses(payload, protocol, netip.MustParseAddr("127.0.0.2"), netip.MustParseAddr("127.0.0.1"))
}

func rtcpHEPAddresses(payload string, protocol byte, source, destination netip.Addr) []byte {
	packet := []byte("HEP3\x00\x00")
	family, src, dst := byte(2), uint16(3), uint16(4)
	if source.Is6() {
		family, src, dst = 10, 5, 6
	}
	chunks := []struct {
		kind uint16
		data []byte
	}{
		{1, []byte{family}}, {2, []byte{17}}, {src, source.AsSlice()}, {dst, destination.AsSlice()},
		{7, []byte{0x10, 0x60}}, {8, []byte{0x4e, 0x20}}, {9, []byte{0, 0, 0, 10}},
		{10, []byte{0, 0, 0, 51}}, {11, []byte{protocol}}, {12, []byte{0, 0, 1, 15}},
		{15, []byte(payload)}, {17, []byte("fixture-call-id")},
	}
	for _, chunk := range chunks {
		packet = binary.BigEndian.AppendUint16(packet, 0)
		packet = binary.BigEndian.AppendUint16(packet, chunk.kind)
		packet = binary.BigEndian.AppendUint16(packet, uint16(len(chunk.data)+6))
		packet = append(packet, chunk.data...)
	}
	binary.BigEndian.PutUint16(packet[4:6], uint16(len(packet)))
	return packet
}

func TestDecodeRTCPHEPSenderWithSDES(t *testing.T) {
	packet := rtcpHEP(senderJSON, 5)
	event, err := DecodeRTCPHEP(packet, 271)
	if err != nil || event == nil {
		t.Fatalf("decode: %v", err)
	}
	if event.ObservedUS != 10_000_051 || event.ReporterSSRC != 6 ||
		event.SessionKey != sha256.Sum256([]byte("fixture-call-id")) ||
		event.SourceKey == event.DestinationKey {
		t.Fatal("unexpected identity or time")
	}
	if event.Sender == nil || *event.Sender != (RTCPSender{7, 2147483648, 8, 9, 10}) ||
		len(event.Reports) != 1 || event.Reports[0] != (RTCPReport{
		SourceSSRC: 9, HighestSequence: 40, JitterTicks: 160, LastSenderReport: 1,
		DelaySinceSenderReport: 2, CumulativeLoss: -1, FractionLost: 0,
	}) {
		t.Fatal("unexpected report metrics")
	}
	clear(packet)
	encoded, err := json.Marshal(event)
	if err != nil || bytes.Contains(encoded, []byte("private-fixture")) ||
		bytes.Contains(encoded, []byte("fixture-call-id")) || bytes.Contains(encoded, []byte("127.0.0.")) {
		t.Fatal("normalized observation retained raw data")
	}
}

func TestDecodeRTCPHEPBoundaries(t *testing.T) {
	event, err := DecodeRTCPHEP(rtcpHEP(receiverJSON, 5), 271)
	if err != nil || event == nil || event.Sender != nil || len(event.Reports) != 1 {
		t.Fatalf("receiver report rejected: %v", err)
	}
	event, err = DecodeRTCPHEP(rtcpHEP(`{"sdes_information":[{"text":"private-fixture"}]}`, 5), 271)
	if err != nil || event != nil {
		t.Fatal("SDES-only input should be dropped")
	}
	for _, test := range []struct {
		name, payload string
		protocol      byte
		capture       uint32
	}{
		{"sip", receiverJSON, 1, 271},
		{"ng", receiverJSON, 61, 271},
		{"capture", receiverJSON, 5, 272},
		{"wildcard_capture", receiverJSON, 5, 0},
		{"ambiguous_compound", strings.Replace(receiverJSON, "201", `200,"type":201`, 1), 5, 271},
		{"duplicate_source", strings.Replace(receiverJSON, `"source_ssrc":9`, `"source_ssrc":8,"source_ssrc":9`, 1), 5, 271},
		{"missing_source", strings.Replace(receiverJSON, `"source_ssrc":9,`, "", 1), 5, 271},
		{"wrong_count", strings.Replace(receiverJSON, "count\":1", "count\":2", 1), 5, 271},
		{"too_many_reports", strings.Replace(receiverJSON, "count\":1", "count\":32", 1), 5, 271},
		{"overflow_loss", strings.Replace(receiverJSON, "16777215", "16777216", 1), 5, 271},
		{"trailing_object", receiverJSON + "{}", 5, 271},
	} {
		t.Run(test.name, func(t *testing.T) {
			event, err := DecodeRTCPHEP(rtcpHEP(test.payload, test.protocol), test.capture)
			if event != nil || !errors.Is(err, ErrRTCPDatagram) {
				t.Fatal("invalid packet accepted")
			}
		})
	}
}

func TestDecodeRTCPHEPAddressNormalization(t *testing.T) {
	destination := netip.MustParseAddr("::ffff:127.0.0.1")
	packet := rtcpHEPAddresses(receiverJSON, 5, netip.MustParseAddr("::ffff:0.0.0.0"), destination)
	if event, err := DecodeRTCPHEP(packet, 271); event != nil || !errors.Is(err, ErrRTCPDatagram) {
		t.Fatal("accepted an unspecified mapped address")
	}
	packet = rtcpHEPAddresses(receiverJSON, 5, netip.MustParseAddr("::ffff:127.0.0.2"), destination)
	ipv6, err := DecodeRTCPHEP(packet, 271)
	if err != nil {
		t.Fatal(err)
	}
	ipv4, err := DecodeRTCPHEP(rtcpHEP(receiverJSON, 5), 271)
	if err != nil {
		t.Fatal(err)
	}
	if ipv4.SourceKey != ipv6.SourceKey || ipv4.DestinationKey != ipv6.DestinationKey {
		t.Fatal("mapped and native IPv4 endpoints received distinct digests")
	}
}

func TestDecodeRTCPHEPCaptures(t *testing.T) {
	directory := os.Getenv("LUMINOR_RTCP_HEP_CAPTURE_DIR")
	if directory == "" {
		t.Skip("standalone and failover HEP captures are not configured")
	}
	for _, test := range []struct {
		name       string
		sender     int
		discarded  int
		perSession []int
	}{
		{"cq", 4, 1, []int{4}},
		{"lq", 4, 1, []int{4}},
		{"switch", 6, 0, []int{2, 4}},
	} {
		t.Run(test.name, func(t *testing.T) {
			content, err := os.ReadFile(filepath.Join(directory, test.name+".hex"))
			if err != nil {
				t.Fatal(err)
			}
			type pair struct{ reporter, source uint32 }
			calls := make(map[[32]byte]map[pair]bool)
			var senders, dropped int
			for _, line := range strings.Fields(string(content)) {
				packet, err := hex.DecodeString(line)
				if err != nil {
					t.Fatal("capture data is not hex")
				}
				event, err := DecodeRTCPHEP(packet, 271)
				if err != nil {
					t.Fatal(err)
				}
				if event == nil {
					dropped++
					continue
				}
				if event.Sender != nil {
					senders++
				}
				session := calls[event.SessionKey]
				if session == nil {
					session = make(map[pair]bool)
					calls[event.SessionKey] = session
				}
				for _, report := range event.Reports {
					key := pair{event.ReporterSSRC, report.SourceSSRC}
					if session[key] {
						t.Fatal("duplicate reporter and source pair")
					}
					session[key] = true
				}
			}
			perSession := make([]int, 0, len(calls))
			for _, pairs := range calls {
				perSession = append(perSession, len(pairs))
			}
			slices.Sort(perSession)
			if senders != test.sender || dropped != test.discarded || !slices.Equal(perSession, test.perSession) {
				t.Fatalf("sender=%d discarded=%d pairs per session=%v", senders, dropped, perSession)
			}
		})
	}
}

func TestDecodeRTCPHEPMonologuePath(t *testing.T) {
	const path = `{"version":1,"created_sec":9,"created_usec":321,"source_monologue":0,"destination_monologue":2}`
	makePacket := func(value string) []byte {
		return rtcpHEP(strings.TrimSuffix(receiverJSON, "}")+`,"luminor_path":`+value+"}", 5)
	}
	event, err := DecodeRTCPHEP(makePacket(path), 271)
	if err != nil || event == nil || event.Path == nil ||
		*event.Path != (RTCPMonologuePath{CreatedUS: 9_000_321, Source: 0, Destination: 2}) {
		t.Fatalf("native path was not preserved: event=%v err=%v", event, err)
	}
	generation := strings.Repeat("12", 16)
	updated := strings.Replace(path, `"version":1`, `"version":2,"generation":"`+generation+`"`, 1)
	event, err = DecodeRTCPHEP(makePacket(updated), 271)
	if err != nil || event == nil || event.Path == nil || hex.EncodeToString(event.Path.Generation[:]) != generation {
		t.Fatalf("generated path was not preserved: event=%v err=%v", event, err)
	}
	withEpoch := strings.Replace(updated, `"version":2`, `"version":3,"epoch":9223372036854775807`, 1)
	event, err = DecodeRTCPHEP(makePacket(withEpoch), 271)
	if err != nil || event == nil || event.Path == nil || event.Path.Epoch != 9223372036854775807 {
		t.Fatalf("epoch lost precision: event=%v err=%v", event, err)
	}
	for _, bad := range []string{
		strings.Replace(withEpoch, "9223372036854775807", "9223372036854775808", 1),
		strings.Replace(withEpoch, "9223372036854775807", "0", 1),
		strings.Replace(updated, generation, strings.Repeat("0", 32), 1),
		"null", strings.Replace(path, `version":1`, `version":2`, 1),
		strings.Replace(path, `created_usec":321`, `created_usec":1000000`, 1),
		strings.Replace(path, `source_monologue":0`, `source_monologue":0,"source_monologue":1`, 1),
		strings.Replace(path, `source_monologue":0`, `unknown":0`, 1),
		strings.Replace(path, `destination_monologue":2`, `destination_monologue":4294967296`, 1),
	} {
		if event, err := DecodeRTCPHEP(makePacket(bad), 271); event != nil || !errors.Is(err, ErrRTCPDatagram) {
			t.Errorf("invalid native path accepted: %s", bad)
		}
	}
}
