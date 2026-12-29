package media

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net"
	"reflect"
	"strings"
	"testing"
)

func testRelay(t *testing.T, calls []string, stats string) *net.UDPConn {
	t.Helper()
	conn, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		t.Fatal(err)
	}
	sessionList, err := json.Marshal(ngReply{Result: "ok", Calls: calls})
	if err != nil {
		conn.Close()
		t.Fatal(err)
	}
	statistics, err := json.Marshal(ngReply{Result: "ok", Statistics: json.RawMessage(stats)})
	if err != nil {
		conn.Close()
		t.Fatal(err)
	}
	done := make(chan struct{})
	go func() {
		defer close(done)
		packet := make([]byte, 65535)
		for {
			size, peer, err := conn.ReadFromUDP(packet)
			if err != nil {
				return
			}
			cookie, data, ok := bytes.Cut(packet[:size], []byte(" "))
			var input ngRequest
			if !ok || json.Unmarshal(data, &input) != nil {
				continue
			}
			var response []byte
			switch input.Command {
			case "ping":
				response = []byte(`{"result":"pong"}`)
			case "list":
				response = sessionList
			case "statistics":
				response = statistics
			default:
				continue
			}
			wire := bytes.Join([][]byte{cookie, response}, []byte(" "))
			_, _ = conn.WriteToUDP(wire, peer)
		}
	}()
	t.Cleanup(func() {
		_ = conn.Close()
		<-done
	})
	return conn
}

func TestReaderIncludesStandardRelayAndReportsItsLoss(t *testing.T) {
	primary := testRelay(t, []string{}, statisticsSample)
	standardStats := strings.NewReplacer(`"sessionstotal": 0`, `"sessionstotal": 1`,
		`"relayedpackets": 9007199254740993`, `"relayedpackets": 10`).Replace(statisticsSample)
	standard := testRelay(t, []string{"standard-call"}, standardStats)
	reader := Reader{primary: primary.LocalAddr().String(), standard: standard.LocalAddr().String()}

	list, err := reader.List(t.Context())
	if err != nil || !reflect.DeepEqual(list.Calls, []string{"standard-call"}) || list.Limit != ListLimit || list.LimitReached {
		t.Fatalf("combined list = %+v, %v", list, err)
	}
	stats, err := reader.ReadStatistics(t.Context())
	wantStats := Statistics{
		Sessions: 1, TranscodedMedia: 4, PacketsPerSecond: 6, BytesPerSecond: 8,
		RelayedPackets: 9007199254740993, RelayErrors: 6, RejectedSessions: 7,
		StandardTotals: &RelayTotals{RelayedPackets: 10, RelayErrors: 6, RejectedSessions: 7},
	}
	if err != nil || !reflect.DeepEqual(stats, wantStats) {
		t.Fatalf("combined statistics = %+v, %v; want %+v", stats, err, wantStats)
	}
	if health := reader.StandardHealth(t.Context()); health != "pong" {
		t.Fatalf("available Standard relay returned health %q", health)
	}

	if err := standard.Close(); err != nil {
		t.Fatal(err)
	}
	if list, err := reader.List(t.Context()); err == nil || list.Calls != nil {
		t.Fatalf("unavailable Standard relay returned list %+v, %v", list, err)
	}
	if stats, err := reader.ReadStatistics(t.Context()); err == nil || stats != (Statistics{}) {
		t.Fatalf("unavailable Standard relay returned statistics %+v, %v", stats, err)
	}
	if health := reader.StandardHealth(t.Context()); health != "unavailable" {
		t.Fatalf("unavailable Standard relay returned health %q", health)
	}
}

func TestReaderKeepsListLimitAndRejectsDuplicateSession(t *testing.T) {
	calls := make([]string, ListLimit)
	for index := range calls {
		calls[index] = fmt.Sprintf("primary-%d", index)
	}
	primary := testRelay(t, calls, statisticsSample)
	standard := testRelay(t, []string{"standard"}, statisticsSample)
	reader := Reader{primary: primary.LocalAddr().String(), standard: standard.LocalAddr().String()}
	list, err := reader.List(t.Context())
	if err != nil || len(list.Calls) != ListLimit || !list.LimitReached || list.Calls[1] != "standard" {
		t.Fatalf("bounded combined list = %+v, %v", list, err)
	}

	duplicate := testRelay(t, []string{calls[ListLimit-1]}, statisticsSample)
	reader.standard = duplicate.LocalAddr().String()
	if list, err := reader.List(t.Context()); err == nil || list.Calls != nil {
		t.Fatalf("inconsistent relay lists returned %+v, %v", list, err)
	}
}

func TestNewReaderKeepsPrimaryAndStandardPortsDistinct(t *testing.T) {
	if _, err := NewReader(2223); err == nil {
		t.Fatal("accepted the primary port as a separate relay")
	}
	if reader, err := NewReader(0); err != nil || reader != (Reader{}) || reader.StandardHealth(t.Context()) != "" {
		t.Fatalf("disabled Standard relay = %+v, %v", reader, err)
	}
}
