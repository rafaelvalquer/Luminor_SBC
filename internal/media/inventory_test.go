package media

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net"
	"reflect"
	"strings"
	"testing"
	"time"
)

func listFixture(t *testing.T, calls []string) uint16 {
	t.Helper()
	conn, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = conn.Close() })
	ticket, err := json.Marshal(ngReply{Result: "ok", Calls: calls})
	if err != nil {
		t.Fatal(err)
	}
	go func() {
		for {
			var packet [512]byte
			n, peer, err := conn.ReadFromUDP(packet[:])
			if err != nil {
				return
			}
			cookie, payload, ok := bytes.Cut(packet[:n], []byte(" "))
			if !ok || string(payload) != `{"command":"list","limit":64}` {
				t.Errorf("unexpected NG request: %q", payload)
				return
			}
			body := append(append([]byte{}, cookie...), ' ')
			_, _ = conn.WriteToUDP(append(body, ticket...), peer)
		}
	}()
	return uint16(conn.LocalAddr().(*net.UDPAddr).Port)
}

func TestConfiguredInventoryPreservesDaemonIdentity(t *testing.T) {
	a := listFixture(t, []string{"shared", "left"})
	b := listFixture(t, []string{"shared"})
	c := listFixture(t, []string{})
	t.Setenv(labSetsEnv, fmt.Sprintf("43:%d,45:%d,44:%d", a, c, b))
	reader := ConfiguredSessionReader()
	t.Setenv(labSetsEnv, "invalid")
	got, err := reader(t.Context())
	want := SessionList{
		Calls: []string{"shared", "left", "shared"}, Limit: 192,
		Instances: []SessionInstance{
			{SetID: 43, Offset: 0, Count: 2, Limit: 64},
			{SetID: 45, Offset: 2, Count: 0, Limit: 64},
			{SetID: 44, Offset: 2, Count: 1, Limit: 64},
		},
	}
	if err != nil || !reflect.DeepEqual(want, got) {
		t.Fatalf("inventory = %+v, %v; want %+v", got, err, want)
	}
}

func TestInventoryUnavailableDaemonAndEmptyAreDistinct(t *testing.T) {
	first := listFixture(t, []string{})
	second := listFixture(t, []string{})
	unavailable := listFixture(t, nil)
	got, err := listLabSets(t.Context(), []labSet{{43, first}, {44, second}})
	if err != nil || got.Calls == nil || len(got.Calls) != 0 || len(got.Instances) != 2 {
		t.Fatalf("valid empty inventory = %+v, %v", got, err)
	}
	if got, err := listLabSets(t.Context(), []labSet{{43, first}, {44, unavailable}}); err == nil ||
		!strings.Contains(err.Error(), "set 44") || !reflect.DeepEqual(got, SessionList{}) {
		t.Fatalf("unavailable daemon returned inventory: %+v, %v", got, err)
	}
	silent, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		t.Fatal(err)
	}
	defer silent.Close()
	ctx, cancel := context.WithTimeout(t.Context(), 100*time.Millisecond)
	defer cancel()
	if got, err := listLabSets(ctx, []labSet{{43, first}, {44, uint16(silent.LocalAddr().(*net.UDPAddr).Port)}}); err == nil ||
		!reflect.DeepEqual(got, SessionList{}) {
		t.Fatalf("silent daemon returned inventory: %+v, %v", got, err)
	}
}

func TestInventoryParsesLayoutStrictly(t *testing.T) {
	for _, value := range []string{"", "43", "0:22", "43:0", "43:65536", "43:127.0.0.1:22",
		"43:22,43:23", "43:22,44:22", "43:22,", "43:22,44:23,45:24,46:25,47:26,48:27,49:28,50:29,51:30"} {
		if _, err := parseLabSets(value); err == nil {
			t.Errorf("accepted invalid configuration %q", value)
		}
	}
}

func TestInventoryReportsPartialOrRejectsOversize(t *testing.T) {
	calls := make([]string, ListLimit)
	for i := range calls {
		calls[i] = fmt.Sprintf("session-%d", i)
	}
	one := listFixture(t, calls)
	two := listFixture(t, []string{})
	got, err := listLabSets(t.Context(), []labSet{{43, one}, {44, two}})
	if err != nil || !got.LimitReached || got.Limit != 128 || !got.Instances[0].LimitReached || got.Instances[1].LimitReached {
		t.Fatalf("partial result = %+v, %v", got, err)
	}
	large := make([]string, 32)
	for i := range large {
		large[i] = fmt.Sprintf("%d-%s", i, strings.Repeat("a", 1100))
	}
	var sets []labSet
	for id := uint16(43); id < 47; id++ {
		sets = append(sets, labSet{id, listFixture(t, large)})
	}
	if got, err := listLabSets(t.Context(), sets); err == nil || !reflect.DeepEqual(got, SessionList{}) {
		t.Fatalf("oversized inventory accepted: limit=%d, %v", got.Limit, err)
	}
}
