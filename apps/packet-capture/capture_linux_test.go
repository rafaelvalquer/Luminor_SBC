package main

import (
	"bytes"
	"encoding/binary"
	"errors"
	"io"
	"os"
	"strings"
	"testing"
	"time"
)

func TestFiltersUseAuthorizedPortsAndRejectInput(t *testing.T) {
	rtp := portRange{From: 43000, To: 43020}
	rtcp := portRange{From: 43021, To: 43041}
	bindings := map[string][]binding{"eth0.100": {{Interface: "eth0.100", Address: "192.0.2.5", SIPUDP: []uint16{5072}, RTP: []portRange{rtp}, RTCP: []portRange{rtcp}}}}
	p := policy{Node: "node-a", MaxSeconds: 300, MaxBytes: maxBytes, DefaultSeconds: 60, DefaultBytes: defaultBytes}
	req := captureRequest{Node: "node-a", Interface: "eth0.100", Profile: "sip", Filters: captureFilters{CIDR: "198.51.100.1/24"}}
	filter, err := p.expression(&req, false, bindings)
	if err != nil || !strings.Contains(filter, "src host 192.0.2.5 and (src port 5072)") ||
		!strings.Contains(filter, "net 198.51.100.0/24") || strings.Contains(filter, "5060") {
		t.Fatalf("unexpected SIP filter %q, %v", filter, err)
	}
	req.Profile = "rtp"
	if _, err := p.expression(&req, false, bindings); !errors.Is(err, errPermission) {
		t.Fatal(err)
	}
	if filter, err := p.expression(&req, true, bindings); err != nil || !strings.Contains(filter, "43000-43020") || strings.Contains(filter, "43021-43041") {
		t.Fatalf("unexpected RTP filter %q, %v", filter, err)
	}
	bindings["eth0.100"][0].RTP = []portRange{{From: 43000, To: 43040}}
	if _, err := p.expression(&req, true, bindings); err == nil {
		t.Fatal("accepted overlapping RTP/RTCP ranges")
	}
	req.Profile = "sip"
	for _, filters := range []captureFilters{{SourceIP: "192.0.2.1 or ip"}, {HostIP: "fe80::1%eth0"}, {Protocol: "-w"}, {PortTo: 44}} {
		req.Filters = filters
		if _, err := p.expression(&req, false, bindings); err == nil {
			t.Fatalf("accepted invalid filters: %+v", filters)
		}
	}
	req.Filters, req.Interface = captureFilters{}, "any"
	if _, err := p.expression(&req, true, bindings); !errors.Is(err, errPermission) {
		t.Fatal(err)
	}
}

func packetFixture() []byte {
	order := binary.LittleEndian
	pcap := make([]byte, 24+2*(16+12))
	order.PutUint32(pcap[0:4], 0xa1b2c3d4)
	order.PutUint16(pcap[4:6], 2)
	order.PutUint16(pcap[6:8], 4)
	order.PutUint32(pcap[16:20], 65535)
	order.PutUint32(pcap[20:24], 1)
	for at := 24; at < len(pcap); at += 28 {
		order.PutUint32(pcap[at+8:at+12], 12)
		order.PutUint32(pcap[at+12:at+16], 12)
	}
	return pcap
}

func TestCopyPCAPKeepsCompleteRecordsWithinLimit(t *testing.T) {
	input := packetFixture()
	var out bytes.Buffer
	progress, err := copyPCAP(&out, bytes.NewReader(input), 55, func() bool { return true }, func(packetProgress) {})
	if !errors.Is(err, errSizeLimit) || progress.packets != 1 || progress.bytes != 52 || !bytes.Equal(out.Bytes(), input[:52]) {
		t.Fatalf("unexpected bounded PCAP %+v, %v", progress, err)
	}
	if _, err := copyPCAP(io.Discard, bytes.NewReader(input[:len(input)-1]), 128, func() bool { return true }, func(packetProgress) {}); !errors.Is(err, io.ErrUnexpectedEOF) {
		t.Fatalf("accepted truncated record: %v", err)
	}
	if _, err := copyPCAP(io.Discard, bytes.NewReader(input), 128, func() bool { return false }, func(packetProgress) {}); !errors.Is(err, errDiskLimit) {
		t.Fatalf("ignored disk reserve: %v", err)
	}
	if progress, err := copyPCAP(io.Discard, bytes.NewReader(input[:52]), 52, func() bool { return true }, func(packetProgress) {}); !errors.Is(err, errSizeLimit) || progress.packets != 1 {
		t.Fatalf("did not stop at the exact limit: %+v, %v", progress, err)
	}
}

func TestBindingsMustAgreeWithDeployedPorts(t *testing.T) {
	p := policy{Bindings: []binding{{Interface: "eth0", Address: "192.0.2.5", SIPUDP: []uint16{5072}, RTP: []portRange{{From: 43100, To: 43110}}}}}
	sip := "socket=udp:192.0.2.5:5072\n"
	media := "[rtpengine]\ninterface=192.0.2.5\nport-min=43100\nport-max=43120\n"
	if err := p.verifyBindings(sip, media); err != nil {
		t.Fatal(err)
	}
	if err := p.verifyBindings("socket=udp:192.0.2.5:43100\n", media); !errors.Is(err, errPolicy) {
		t.Fatal("accepted an undeclared SIP listener")
	}
	if err := p.verifyBindings(sip, "[rtpengine]\ninterface=192.0.2.5\nport-min=43150\nport-max=43170\n"); !errors.Is(err, errPolicy) {
		t.Fatal("accepted an undeclared media range")
	}
}

func TestStorePreventsCrossOwnerAndSymlinkAndExpires(t *testing.T) {
	root, err := os.OpenRoot(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	dir, err := root.Open(".")
	if err != nil {
		t.Fatal(err)
	}
	s := &captureStore{root: root, dir: dir, records: make(map[string]record), downloads: make(map[string]int), p: policy{RetentionSeconds: retention}}
	defer s.close()
	id := strings.Repeat("a", 32)
	end := time.Now().UTC().Add(time.Minute)
	r := record{ID: id, Owner: 11, Status: "completed", Downloadable: true, Size: 24, Expires: &end, captureRequest: captureRequest{Profile: "rtp"}}
	s.records[id] = r
	if _, _, err := s.download(22, true, id); !errors.Is(err, errMissing) {
		t.Fatal(err)
	}
	if _, _, err := s.download(11, false, id); !errors.Is(err, errPermission) {
		t.Fatal(err)
	}
	if err := root.Symlink("/etc/passwd", id+".pcap"); err != nil {
		t.Fatal(err)
	}
	if f, _, err := s.download(11, true, id); !errors.Is(err, errStorage) || f != nil {
		t.Fatal("accepted symlink")
	}
	s.expire(end.Add(time.Second))
	if record := s.records[id]; record.Downloadable || record.Status != "expired" {
		t.Fatal(record)
	}
	if _, err := root.Lstat(id + ".pcap"); !errors.Is(err, os.ErrNotExist) {
		t.Fatal(err)
	}
}
