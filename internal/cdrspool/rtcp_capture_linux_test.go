//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"net"
	"net/netip"
	"os"
	"path/filepath"
	"syscall"
	"testing"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/hepframe"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

func captureTestPacket(when time.Time, call string) []byte {
	packet := []byte("HEP3\x00\x00")
	chunks := []struct {
		kind uint16
		data []byte
	}{
		{1, []byte{2}}, {2, []byte{17}}, {3, []byte{127, 0, 0, 2}}, {4, []byte{127, 0, 0, 1}},
		{7, []byte{0x10, 0x60}}, {8, []byte{0x4e, 0x20}},
		{9, binary.BigEndian.AppendUint32(nil, uint32(when.Unix()))},
		{10, binary.BigEndian.AppendUint32(nil, uint32(when.Nanosecond()/1000))},
		{11, []byte{5}}, {12, binary.BigEndian.AppendUint32(nil, 271)},
		{15, []byte(`{"type":201,"ssrc":6,"report_count":1,"report_blocks":[{"source_ssrc":9,"highest_seq_no":40,"ia_jitter":160,"lsr":1,"dlsr":2,"packets_lost":0,"fraction_lost":0}],"luminor_path":{"version":3,"created_sec":9,"created_usec":321,"source_monologue":0,"destination_monologue":2,"generation":"12121212121212121212121212121212","epoch":1}}`)},
		{17, []byte(call)},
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

func TestRTCPCaptureIngressDeduplicatesAcrossRestart(t *testing.T) {
	state := exampleDir(t)
	config := RTCPCaptureConfig{
		Node: "fixture-node", Source: netip.MustParseAddr("127.0.0.1"), CaptureID: 271,
		Limits: Limits{Events: 2, Bytes: 1 << 20}, MaxAge: time.Minute,
	}
	spool, err := Open(state, config.Limits)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if spool != nil {
			_ = spool.Close()
		}
	})
	udp, err := net.ListenUDP("udp4", net.UDPAddrFromAddrPort(netip.MustParseAddrPort("127.0.0.1:0")))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = udp.Close() })
	dial := func(local string) *net.UDPConn {
		t.Helper()
		client, err := net.DialUDP("udp4", net.UDPAddrFromAddrPort(netip.MustParseAddrPort(local)), udp.LocalAddr().(*net.UDPAddr))
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _ = client.Close() })
		return client
	}
	trusted, other := dial("127.0.0.1:0"), dial("127.0.0.2:0")
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	stop := context.AfterFunc(ctx, func() { _ = udp.Close() })
	defer stop()
	type result struct {
		stats rtcpCaptureIngress
		err   error
	}
	done := make(chan result, 1)
	runSpool := spool
	go func() {
		stats, err := receiveRTCPPackets(ctx, config, rtcpUDPRead(udp, config), runSpool)
		done <- result{stats, err}
	}()

	now := time.Now()
	good := captureTestPacket(now, "same-packet")
	last := captureTestPacket(now, "end-of-fixture")
	send := func(conn *net.UDPConn, packet []byte) {
		t.Helper()
		if _, err := conn.Write(packet); err != nil {
			t.Fatal(err)
		}
	}
	send(other, captureTestPacket(now, "wrong-source"))
	send(trusted, make([]byte, hepframe.MaxDatagram+7))
	send(trusted, captureTestPacket(now.Add(-2*time.Minute), "expired"))
	send(trusted, good)
	send(trusted, good)
	send(trusted, last)

	tick := time.NewTicker(time.Millisecond)
	defer tick.Stop()
	deadline := time.NewTimer(3 * time.Second)
	defer deadline.Stop()
	for {
		usage, err := spool.Usage()
		if err != nil {
			t.Fatal(err)
		}
		if usage.PendingEvents == 2 {
			break
		}
		select {
		case <-tick.C:
		case early := <-done:
			t.Fatalf("receiver stopped before collecting both reports: %+v", early)
		case <-deadline.C:
			t.Fatal("receiver did not store both accepted reports")
		}
	}
	cancel()
	select {
	case result := <-done:
		want := rtcpCaptureIngress{durable: 3, wrongSource: 1, invalid: 1, expired: 1}
		if result.err != nil || result.stats != want {
			t.Fatalf("ingress = %+v, want %+v, error = %v", result.stats, want, result.err)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("receiver did not stop")
	}
	if err := spool.Close(); err != nil {
		t.Fatal(err)
	}
	spool = nil
	reopened := openExample(t, state, config.Limits)
	received := make(map[string]int)
	if err := reopened.Replay(t.Context(), func(_ context.Context, event Event) error {
		var packet []byte
		if err := json.Unmarshal(event.CDR, &packet); err != nil {
			return err
		}
		received[string(packet)]++
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	if len(received) != 2 || received[string(good)] != 1 || received[string(last)] != 1 {
		t.Fatal("reopened queue did not preserve exactly the valid unique packets")
	}
}

func captureTestQueue(t *testing.T, node string, packets ...[]byte) *Spool {
	t.Helper()
	spool := openExample(t, exampleDir(t), Limits{Events: len(packets), Bytes: 1 << 20})
	for _, packet := range packets {
		event, err := rtcpCaptureEvent(node, packet)
		if err != nil {
			t.Fatal(err)
		}
		if err := spool.Put(event); err != nil {
			t.Fatal(err)
		}
	}
	return spool
}

func captureTestPass(t *testing.T, cfg RTCPCaptureConfig, spool *Spool) rtcpCaptureDelivery {
	t.Helper()
	ctx, cancel := context.WithTimeout(t.Context(), 3*time.Second)
	defer cancel()
	var stats rtcpCaptureDelivery
	var unavailable, contacted bool
	if err := spool.replayEvents(ctx, func(ctx context.Context, event Event) error {
		return deliverRTCPCapture(ctx, cfg, event, &stats, &unavailable, &contacted)
	}, errRTCPDeliveryDeferred); err != nil {
		t.Fatal(err)
	}
	return stats
}

func TestRTCPCaptureRetryDoesNotBlockLaterReport(t *testing.T) {
	now := time.Now()
	node := "fixture-node"
	first, second := captureTestPacket(now, "first"), captureTestPacket(now, "second")
	firstEvent, _ := rtcpCaptureEvent(node, first)
	secondEvent, _ := rtcpCaptureEvent(node, second)
	if eventName(firstEvent.Identity) > eventName(secondEvent.Identity) {
		first, second = second, first
	}
	path := filepath.Join(t.TempDir(), "admit.sock")
	server, err := net.ListenUnix("unixpacket", &net.UnixAddr{Name: path, Net: "unixpacket"})
	if err != nil {
		t.Fatal(err)
	}
	defer server.Close()
	if err := server.SetDeadline(time.Now().Add(3 * time.Second)); err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() {
		for i, packet := range [][]byte{first, second} {
			conn, err := server.AcceptUnix()
			if err != nil {
				done <- err
				return
			}
			err = captureTestRespond(conn, packet, [...]string{rtcpRetry, rtcpAccepted}[i])
			_ = conn.Close()
			if err != nil {
				done <- err
				return
			}
		}
		done <- nil
	}()
	spool := captureTestQueue(t, node, first, second)
	cfg := RTCPCaptureConfig{Node: node, AdmissionSocket: path, CaptureID: 271, MaxAge: time.Minute}
	stats := captureTestPass(t, cfg, spool)
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("server did not receive both requests")
	}
	if stats.retry != 1 || stats.accepted != 1 {
		t.Fatalf("replay stats = %+v, want one retry and one accepted", stats)
	}
	replayed := 0
	if err := spool.Replay(t.Context(), func(_ context.Context, event Event) error {
		var packet []byte
		if err := json.Unmarshal(event.CDR, &packet); err != nil {
			return err
		}
		if !bytes.Equal(packet, first) {
			return fmt.Errorf("deferred packet changed or was removed")
		}
		replayed++
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	if replayed != 1 {
		t.Fatalf("queue retained %d packets, want one retry", replayed)
	}
}

func captureTestRespond(conn *net.UnixConn, expected []byte, reply string) error {
	if err := conn.SetDeadline(time.Now().Add(2 * time.Second)); err != nil {
		return err
	}
	frame := make([]byte, maxEventBytes)
	n, err := conn.Read(frame)
	if err != nil {
		return err
	}
	var request rtcpAdmissionRequest
	if err := json.Unmarshal(frame[:n], &request); err != nil {
		return err
	}
	if request.Version != rtcpCaptureVersion || request.CaptureNode != "fixture-node" || request.CaptureID != 271 ||
		request.Bindings != nil || request.Intervals != nil || !bytes.Equal(request.Packet, expected) {
		return fmt.Errorf("unexpected capture admission request")
	}
	_, err = conn.Write([]byte(rtcpCaptureReplyPrefix(request.CaptureNode, request.CaptureID) + reply))
	return err
}

func TestRTCPCaptureRetainsPacketsOnWrongAdmissionMode(t *testing.T) {
	node, captureID := "fixture-node", uint32(271)
	packet := captureTestPacket(time.Now(), "legacy-destination")
	dir, err := os.MkdirTemp("", "rtcp-peer-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(dir) })
	path := filepath.Join(dir, "admit.sock")
	config := RTCPCaptureConfig{Node: node, AdmissionSocket: path, CaptureID: captureID, MaxAge: time.Minute}
	spool := captureTestQueue(t, node, packet)
	for _, mode := range []struct {
		w2   bool
		node string
		id   uint32
		want int
	}{
		{false, node, captureID, 1},
		{true, "another-node", captureID, 1},
		{true, node, captureID + 1, 1},
		{true, node, captureID, 0},
	} {
		ctx, cancel := context.WithCancel(t.Context())
		done := make(chan error, 1)
		go func() {
			done <- serveRTCPAdmission(ctx, path, mode.node, mode.id,
				func(context.Context, mediatrace.RTCPObservation, []mediatrace.RTCPAttemptInterval) error { return nil }, mode.w2)
		}()
		t.Cleanup(cancel)
		waitRTCPReady(t, path)
		stats := captureTestPass(t, config, spool)
		cancel()
		select {
		case err := <-done:
			if err != nil {
				t.Fatal(err)
			}
		case <-time.After(3 * time.Second):
			t.Fatal("admission mode did not stop")
		}
		usage, err := spool.Usage()
		if err != nil || usage.PendingEvents != mode.want {
			t.Fatalf("unexpected remaining queue in mode w2=%t node=%q: %+v %v", mode.w2, mode.node, usage, err)
		}
		if (mode.want == 0 && stats.accepted != 1) || (mode.want == 1 && stats.transportErrors != 1) {
			t.Fatalf("unexpected outcome in mode w2=%t node=%q: %+v", mode.w2, mode.node, stats)
		}
	}
}

func TestRTCPCaptureExpiryWhileAdmissionUnavailable(t *testing.T) {
	now := time.Now()
	node := "fixture-node"
	var fresh, expired []byte
	for nonce := range 64 {
		fresh = captureTestPacket(now, fmt.Sprintf("fresh-%d", nonce))
		freshEvent, _ := rtcpCaptureEvent(node, fresh)
		packet := captureTestPacket(now.Add(-2*time.Minute), fmt.Sprintf("expired-%d", nonce))
		event, _ := rtcpCaptureEvent(node, packet)
		if eventName(event.Identity) > eventName(freshEvent.Identity) {
			expired = packet
			break
		}
	}
	if expired == nil {
		t.Fatal("could not arrange expiry proof after the unavailable transport")
	}

	spool := captureTestQueue(t, node, fresh, expired)
	cfg := RTCPCaptureConfig{
		Node: node, AdmissionSocket: filepath.Join(t.TempDir(), "unavailable.sock"), CaptureID: 271, MaxAge: time.Minute,
	}
	stats := captureTestPass(t, cfg, spool)
	if stats.transportErrors != 1 || stats.expired != 1 {
		t.Fatalf("replay stats = %+v, want one transport error and one expiration", stats)
	}
	usage, err := spool.Usage()
	if err != nil || usage.PendingEvents != 1 {
		t.Fatalf("queue after replay = %+v, error = %v, want one recent report", usage, err)
	}
}

func TestRTCPUnixInputUsesKernelPublisherCredentials(t *testing.T) {
	dir, err := os.MkdirTemp("", "rtcp-hep-uid-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(dir) })
	uid, gid := uint32(os.Geteuid()), uint32(os.Getegid())
	expectedUID := uid + 1
	if expectedUID == ^uint32(0) {
		expectedUID = uid - 1
	}
	if gid == 0 {
		if uid != 0 {
			t.Skip("test requires a non-root group or root directory setup")
		}
		gid = 65534
	}
	config := RTCPCaptureConfig{UnixListen: filepath.Join(dir, "hep.sock"), PublisherUID: expectedUID, PublisherGID: gid}
	if !validRTCPCaptureSource(config) {
		t.Fatal("valid Unix configuration refused")
	}
	input, err := openRTCPCaptureInput(t.Context(), config)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = input.close() })
	client, err := net.DialUnix("unixgram", nil, &net.UnixAddr{Name: config.UnixListen, Net: "unixgram"})
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()

	packet := captureTestPacket(time.Now(), "same-payload")
	if _, err := client.Write(packet); err != nil {
		t.Fatal(err)
	}
	buffer := make([]byte, hepframe.MaxDatagram+1)
	n, _, trusted, err := input.read(buffer)
	if err != nil || trusted || !bytes.Equal(buffer[:n], packet) {
		t.Fatalf("credential rejection did not occur: trusted=%t error=%v", trusted, err)
	}
	if err := input.close(); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Lstat(config.UnixListen); !os.IsNotExist(err) {
		t.Fatalf("socket remained after close: %v", err)
	}

	// Compare the actual credentials on another socket with the real UID,
	// including the root-only test case (production rejects root publishers).
	receiver, err := listenEVI(t.Context(), config.UnixListen, expectedUID, gid)
	if err != nil {
		t.Fatal(err)
	}
	defer receiver.close()
	if err := receiver.conn.SetReadDeadline(time.Now().Add(time.Second)); err != nil {
		t.Fatal(err)
	}
	client2, err := net.ListenUnixgram("unixgram", &net.UnixAddr{Name: filepath.Join(dir, "sender.sock"), Net: "unixgram"})
	if err != nil {
		t.Fatal(err)
	}
	defer client2.Close()
	read := rtcpUnixRead(receiver.conn, uid)
	fd, err := os.Open(os.DevNull)
	if err != nil {
		t.Fatal(err)
	}
	defer fd.Close()
	target := &net.UnixAddr{Name: config.UnixListen, Net: "unixgram"}
	if _, _, err := client2.WriteMsgUnix(packet, syscall.UnixRights(int(fd.Fd())), target); err != nil {
		t.Fatal(err)
	}
	if _, _, trusted, err := read(buffer); err != nil || trusted {
		t.Fatalf("datagram with ancillary descriptors accepted: %t %v", trusted, err)
	}
	if _, err := client2.WriteToUnix(packet, target); err != nil {
		t.Fatal(err)
	}
	n, flags, trusted, err := read(buffer)
	if err != nil || !trusted || flags&(syscall.MSG_TRUNC|syscall.MSG_CTRUNC) != 0 || !bytes.Equal(buffer[:n], packet) {
		t.Fatalf("legitimate credentials or payload rejected: %t %v", trusted, err)
	}
}
