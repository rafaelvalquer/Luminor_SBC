package siptrace

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"net/netip"
	"strings"
	"testing"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/hepframe"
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
	src := netip.MustParseAddrPort("192.0.2.10:5060")
	dst := netip.MustParseAddrPort("192.0.2.20:5060")
	if response {
		src, dst = dst, src
	}
	return packetForEndpoints(payload, identity, 17, src, dst)
}

func packetForEndpoints(payload, identity string, protocol byte, src, dst netip.AddrPort) []byte {
	return withChunks([]byte("HEP3\x00\x00"),
		chunk(1, []byte{2}), chunk(2, []byte{protocol}), chunk(3, src.Addr().AsSlice()), chunk(4, dst.Addr().AsSlice()),
		chunk(7, binary.BigEndian.AppendUint16(nil, src.Port())), chunk(8, binary.BigEndian.AppendUint16(nil, dst.Port())),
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

func TestListenerContextTracksGenerationWithoutChangingTraceIdentity(t *testing.T) {
	previous := map[netip.AddrPort]bool{netip.MustParseAddrPort("192.0.2.19:5060"): true}
	current := map[netip.AddrPort]bool{netip.MustParseAddrPort("192.0.2.20:5060"): true}
	legacy, err := decodeHEP(packetFor(initial, fixtureID, false), current)
	if err != nil {
		t.Fatal(err)
	}
	classified, err := decodeHEP(packetFor(initial, fixtureID+":b1:192.0.2.20:1", false), previous)
	if err != nil || classified.ID != legacy.ID || classified.Node != legacy.Node || classified.Boot != legacy.Boot ||
		classified.Direction != "in" || classified.TransactionKey != legacy.TransactionKey {
		t.Fatalf("issued listener context changed trace identity or classification: %+v %v", classified, err)
	}
	response, err := decodeHEP(packetFor(initial, fixtureID+":b1:192.0.2.20:1", true), previous)
	if err != nil || response.Direction != "out" || response.TransactionKey != classified.TransactionKey {
		t.Fatalf("response direction or pairing used the legacy listener: %+v %v", response, err)
	}
	unrelated, err := decodeHEP(packetFor(initial, fixtureID+":b1:192.0.2.21:1", false), current)
	if err != nil || unrelated.Direction != "unknown" {
		t.Fatalf("unrelated listener context used the legacy inventory: %+v %v", unrelated, err)
	}
}

func TestListenerContextRejectsMalformedHints(t *testing.T) {
	for _, suffix := range []string{
		":", ":b1:192.0.2.20:8", ":b1:0.0.0.0:1", ":b1:192.0.2.20:0",
		":b2:", ":b2:192.0.2.20:1", ":b2:u192.0.2.20/5060,", ":b2:x192.0.2.20/5060",
		":b2:u192.000.2.20/5060", ":b2:u192.0.2.20/05060", ":b2:u192.0.2.20/1023",
		":b2:u192.0.2.20/65536", ":b2:u224.0.0.1/5060", ":b2:u0.0.0.0/5060",
		":b2:u192.0.2.20/5060,u192.0.2.20/5060",
	} {
		if _, err := decodeHEP(packetFor(initial, fixtureID+suffix, false), nil); err == nil {
			t.Errorf("accepted malformed listener context %q", suffix)
		}
	}
}

func TestListenerContextB2MatchesMultipleListenersAndPreservesIdentity(t *testing.T) {
	peer := netip.MustParseAddrPort("192.0.2.10:5060")
	const suffix = ":b2:u192.0.2.20/5062,t192.0.2.21/5072,s192.0.2.22/5061,u198.51.100.20/5064"
	for _, test := range []struct {
		local     string
		protocol  byte
		direction string
	}{
		{"192.0.2.20:5062", protocolUDP, "in"},
		{"198.51.100.20:5064", protocolUDP, "in"},
		{"198.51.100.20:5062", protocolUDP, "unknown"},
		{"192.0.2.21:49154", protocolTCP, "in"},
		{"192.0.2.21:49154", protocolOpenSIPSTLS, "unknown"},
		{"192.0.2.22:49155", protocolOpenSIPSTLS, "in"},
		{"192.0.2.22:49155", protocolTCP, "in"},
	} {
		t.Run(fmt.Sprintf("%s/%d", test.local, test.protocol), func(t *testing.T) {
			local := netip.MustParseAddrPort(test.local)
			legacyPacket := packetForEndpoints(initial, fixtureID, test.protocol, peer, local)
			legacy, err := decodeHEP(legacyPacket, map[netip.AddrPort]bool{local: test.direction == "in"})
			if err != nil {
				t.Fatal(err)
			}
			request, err := decodeHEP(packetForEndpoints(initial, fixtureID+suffix, test.protocol, peer, local), nil)
			if err != nil || request.Direction != test.direction || request.ID != legacy.ID ||
				request.TransactionKey != legacy.TransactionKey {
				t.Fatalf("b2 request direction or identity differs: %+v %v", request, err)
			}
			if test.direction == "in" {
				reply, err := decodeHEP(packetForEndpoints(initial, fixtureID+suffix, test.protocol, local, peer), nil)
				if err != nil || reply.Direction != "out" || reply.TransactionKey != request.TransactionKey {
					t.Fatalf("b2 reply direction or identity differs: %+v %v", reply, err)
				}
			}
		})
	}
	first := netip.MustParseAddrPort("192.0.2.21:49154")
	second := netip.MustParseAddrPort("192.0.2.22:49155")
	ambiguous, err := decodeHEP(packetForEndpoints(initial, fixtureID+suffix, protocolTCP, first, second), nil)
	if err != nil || ambiguous.Direction != "unknown" {
		t.Fatalf("b2 stream direction with two local endpoints = %q, error = %v", ambiguous.Direction, err)
	}
}

func TestListenerContextSeparatesSignalingTransports(t *testing.T) {
	peer := netip.MustParseAddrPort("192.0.2.10:5060")
	bound := netip.MustParseAddrPort("192.0.2.20:5060")
	ephemeral := netip.MustParseAddrPort("192.0.2.20:49154")
	for _, test := range []struct {
		name      string
		mask      string
		protocol  byte
		src, dst  netip.AddrPort
		direction string
	}{
		{"stream egress on ephemeral port", "3", 6, ephemeral, peer, "out"},
		{"stream response to ephemeral port", "3", 6, peer, ephemeral, "in"},
		{"historical TLS event marked as TCP", "4", 6, peer, ephemeral, "in"},
		{"OpenSIPS TLS ingress", "4", 22, peer, netip.MustParseAddrPort("192.0.2.20:5061"), "in"},
		{"OpenSIPS TLS egress on ephemeral port", "4", 22, ephemeral, peer, "out"},
		{"OpenSIPS TLS response on ephemeral port", "4", 22, peer, ephemeral, "in"},
		{"OpenSIPS TLS requires a TLS listener", "2", 22, peer, ephemeral, "unknown"},
		{"same IP on both stream endpoints", "3", 6, ephemeral, bound, "unknown"},
		{"UDP listener remains port specific", "3", 17, peer, ephemeral, "unknown"},
		{"UDP listener matches its declared socket", "3", 17, peer, bound, "in"},
		{"stream requires a declared stream transport", "1", 6, peer, bound, "unknown"},
		{"UDP requires a declared UDP transport", "2", 17, peer, bound, "unknown"},
	} {
		t.Run(test.name, func(t *testing.T) {
			packet := packetForEndpoints(initial, fixtureID+":b1:192.0.2.20:"+test.mask, test.protocol, test.src, test.dst)
			result, err := decodeHEP(packet, nil)
			if err != nil || result.Direction != test.direction {
				t.Fatalf("direction = %q, want %q, error = %v", result.Direction, test.direction, err)
			}
		})
	}
}

func TestListenerContextPreservesLegacyDatagramBudget(t *testing.T) {
	legacy := packetFor(initial, fixtureID, false)
	padding := make([]byte, hepframe.MaxDatagram-len(legacy)-6)
	if _, err := decodeHEP(withChunks(legacy, chunk(99, padding)), nil); err != nil {
		t.Fatal("legacy datagram at the limit was rejected", err)
	}
	rich := packetFor(initial, fixtureID+":b1:192.0.2.20:1", false)
	if _, err := decodeHEP(withChunks(rich, chunk(99, padding)), nil); err != nil {
		t.Fatal("listener metadata consumed the legacy packet budget", err)
	}
	if _, err := decodeHEP(withChunks(rich, chunk(99, append(padding, 0))), nil); err == nil {
		t.Fatal("listener context accepted an oversized canonical datagram")
	}
	var maximum []string
	for i := range maxListenerEndpoints {
		maximum = append(maximum, fmt.Sprintf("u192.168.100.%03d/65535", 100+i))
	}
	suffix := ":b2:" + strings.Join(maximum, ",")
	if len(suffix) != listenerContextOverhead || listenerContextOverhead != 1475 {
		t.Fatal("b2 wire limit does not match longest canonical encoding")
	}
	rich = packetFor(initial, fixtureID+suffix, false)
	if _, err := decodeHEP(withChunks(rich, chunk(99, padding)), nil); err != nil {
		t.Fatal("maximum b2 context consumed the legacy packet budget", err)
	}
	if _, err := decodeHEP(withChunks(rich, chunk(99, append(padding, 0))), nil); err == nil {
		t.Fatal("maximum b2 context accepted an oversized canonical datagram")
	}
	var short []string
	for i := range 65 {
		short = append(short, fmt.Sprintf("u10.0.0.%d/1024", i+1))
	}
	tooMany := packetFor(initial, fixtureID+":b2:"+strings.Join(short, ","), false)
	if _, err := decodeHEP(tooMany, nil); err == nil {
		t.Fatal("b2 context accepted more than 64 endpoints")
	}
}

func FuzzDecodeHEP(f *testing.F) {
	f.Add(packetFor(initial, fixtureID, false))
	f.Add([]byte("HEP3"))
	f.Fuzz(func(t *testing.T, packet []byte) { _, _ = decodeHEP(packet, nil) })
}
