package siptrace

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"net/netip"
	"strings"
	"testing"
	"time"
)

const (
	fixtureID = "fixture-node:0123456789abcdef0123456789abcdef:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
	initial   = "INVITE sip:private-caller@example.invalid SIP/2.0\r\n" +
		"Via: SIP/2.0/UDP 192.0.2.10:5060;branch=z9hG4bKprivate\r\n" +
		"From: <sip:private-caller@example.invalid>;tag=private-from\r\n" +
		"To: \";tag=fake\" <sip:private-destination@example.invalid;tag=fake>\r\n" +
		"Call-ID: private-call-id\r\nCSeq: 42 INVITE\r\n" +
		"Authorization: Digest private-password\r\n\r\na=crypto:private-srtp-key\r\n"
)

func packetFor(payload, identity string, response bool) []byte {
	src := []byte{192, 0, 2, 10}
	dst := []byte{192, 0, 2, 20}
	if response {
		src, dst = dst, src
	}
	return withChunks([]byte("HEP3\x00\x00"),
		chunk(1, []byte{2}), chunk(2, []byte{17}), chunk(3, src), chunk(4, dst),
		chunk(7, binary.BigEndian.AppendUint16(nil, 5060)), chunk(8, binary.BigEndian.AppendUint16(nil, 5060)),
		chunk(9, binary.BigEndian.AppendUint32(nil, uint32(time.Now().Unix()))),
		chunk(10, binary.BigEndian.AppendUint32(nil, 123456)), chunk(11, []byte{1}),
		chunk(15, []byte(payload)), chunk(17, []byte(identity)))
}

func chunk(kind uint16, value []byte) []byte {
	header := binary.BigEndian.AppendUint16(nil, 0)
	header = binary.BigEndian.AppendUint16(header, kind)
	header = binary.BigEndian.AppendUint16(header, uint16(6+len(value)))
	return append(header, value...)
}

func withChunks(packet []byte, chunks ...[]byte) []byte {
	for _, chunk := range chunks {
		packet = append(packet, chunk...)
	}
	binary.BigEndian.PutUint16(packet[4:6], uint16(len(packet)))
	return packet
}

func TestHEPOnlyRetainsMetadata(t *testing.T) {
	listeners := map[netip.AddrPort]bool{netip.MustParseAddrPort("192.0.2.20:5060"): true}
	inv, err := decodeHEP(packetFor(initial, fixtureID, false), listeners)
	if err != nil || inv.Direction != "in" || !inv.Initial || inv.Method != "INVITE" || inv.CSeq != 42 || inv.Status != nil || inv.DialogKey != nil {
		t.Fatalf("incorrect INVITE metadata: %+v %v", inv, err)
	}
	response := strings.Replace(initial, "INVITE sip:private-caller@example.invalid SIP/2.0", "SIP/2.0 200 private-reason", 1)
	response = strings.Replace(response, "<sip:private-destination@example.invalid;tag=fake>", "<sip:private-destination@example.invalid>;tag=private-to", 1)
	resp, err := decodeHEP(packetFor(response, fixtureID, true), listeners)
	if err != nil || resp.Direction != "out" || resp.Initial || resp.Status == nil || *resp.Status != 200 || resp.TransactionKey != inv.TransactionKey || resp.DialogKey == nil {
		t.Fatalf("incorrect response metadata: %+v %v", resp, err)
	}
	raw, err := json.Marshal([]Event{inv, resp})
	if err != nil || bytes.Contains(raw, []byte("private-")) || bytes.Contains(raw, []byte("192.0.2")) {
		t.Fatalf("sensitive data survived extraction: %s %v", raw, err)
	}
	again, err := decodeHEP(packetFor(strings.Replace(initial, "z9hG4bKprivate", "z9hG4bKsecond", 1), fixtureID, false), listeners)
	if err != nil || again.TransactionKey == inv.TransactionKey {
		t.Fatalf("separate attempt reused transaction key: %v", err)
	}
	unknown, err := decodeHEP(packetFor(initial, fixtureID, false), nil)
	if err != nil || unknown.Direction != "unknown" {
		t.Fatalf("unconfigured peer supplied a direction: %+v %v", unknown, err)
	}
	extension, err := decodeHEP(packetFor(strings.ReplaceAll(initial, "INVITE", "CUSTOM-SECRET"), fixtureID, false), listeners)
	if err != nil || extension.Method != "OTHER" || extension.Initial {
		t.Fatalf("arbitrary method escaped the allowlist: %+v %v", extension, err)
	}
}

func TestInvalidDatagrams(t *testing.T) {
	for name, packet := range map[string][]byte{
		"missing correlation": packetFor(initial, "", false),
		"invalid node":        packetFor(initial, "bad:node:"+fixtureID, false),
		"duplicate chunk":     withChunks(packetFor(initial, fixtureID, false), chunk(17, []byte(fixtureID))),
		"compressed payload":  withChunks(packetFor(initial, fixtureID, false), chunk(16, []byte{1, 2})),
		"no SIP headers":      packetFor("INVITE sip:office@example.invalid SIP/2.0", fixtureID, false),
		"method mismatch":     packetFor(strings.Replace(initial, "42 INVITE", "42 BYE", 1), fixtureID, false),
		"invalid CSeq":        packetFor(strings.Replace(initial, "42 INVITE", "+42 INVITE", 1), fixtureID, false),
		"truncated chunk":     withChunks(packetFor(initial, fixtureID, false), []byte{0, 0, 0, 99, 0, 7}),
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := decodeHEP(packet, nil); err == nil {
				t.Fatal("accepted invalid packet")
			}
		})
	}
}

func FuzzDecodeHEP(f *testing.F) {
	f.Add(packetFor(initial, fixtureID, false))
	f.Add([]byte("HEP3"))
	f.Fuzz(func(t *testing.T, packet []byte) { _, _ = decodeHEP(packet, nil) })
}
