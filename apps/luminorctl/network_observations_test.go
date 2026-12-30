package main

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
)

func TestRevisionSocketsCompareExactAndWildcard(t *testing.T) {
	want, err := revisionSockets("socket=tls:192.0.2.20:5061\nsocket=udp:127.0.0.1:15060\nsocket=hep_udp:127.0.0.1:9061\n")
	if err != nil {
		t.Fatal(err)
	}
	inventory := &network.Inventory{Interfaces: []network.Interface{
		{Addresses: []network.Address{{Address: "127.0.0.1"}, {Address: "::ffff:192.0.2.20"}}},
	}}
	listeners := []listener{
		{Transport: "tcp", Address: "::ffff:192.0.2.20", Port: 5061},
		{Transport: "udp", Address: "0.0.0.0", Port: 15060},
		{Transport: "udp", Address: "::", Port: 9061},
	}
	rows := compareRevisionSockets(want, inventory, listeners)
	if rows[0].Binding != "exact" || rows[1].Binding != "wildcard_observed" || rows[2].Binding != "absent" {
		t.Fatalf("unexpected bindings: %+v", rows)
	}
	for _, row := range rows {
		if row.Local == nil || !*row.Local {
			t.Fatalf("configured address should be present: %+v", row)
		}
	}
}

func TestNamedRevisionSocketsUseDeclaredBinds(t *testing.T) {
	artifact := "socket=udp:192.0.2.20:5062 as 198.51.100.20:6062\n" +
		"socket=tls:192.0.2.21:5072 as 198.51.100.21:6072\n" +
		"socket=tcp:192.0.2.22:5072\n"
	sockets, err := revisionSockets(artifact)
	if err != nil {
		t.Fatal(err)
	}
	filter := listenerFilter(true, sockets)
	if strings.Count(filter, "sport = :5062") != 1 || strings.Count(filter, "sport = :5072") != 1 ||
		strings.Contains(filter, ":6062") || strings.Contains(filter, ":6072") {
		t.Fatalf("unexpected listener filter: %s", filter)
	}
	listeners := []listener{
		{Transport: "udp", Address: "192.0.2.20", Port: 5062},
		{Transport: "tcp", Address: "192.0.2.21", Port: 5072},
	}
	rows := compareRevisionSockets(sockets, nil, listeners)
	if rows[0].Binding != "exact" || rows[1].Binding != "exact" || rows[2].Binding != "absent" {
		t.Fatalf("unexpected named bindings: %+v", rows)
	}
}

func TestStandardNGListenerPolicy(t *testing.T) {
	const standard = 2224
	if filter := listenerFilter(false, nil); !strings.Contains(filter, "sport = :2224") {
		t.Fatalf("Standard NG is missing from the listener inventory: %s", filter)
	}
	for _, test := range []struct {
		name      string
		listeners []listener
		want      string
	}{
		{"W2 alone", []listener{{Port: 2223, Loopback: true}}, "observed_loopback"},
		{"loopback", []listener{{Port: standard, Loopback: true}}, "observed_loopback"},
		{"exposure", []listener{{Port: 2223, Loopback: true}, {Port: standard}}, "non_loopback_listener_observed"},
		{"telephone listener", []listener{{Port: 5060}}, "unknown"},
	} {
		t.Run(test.name, func(t *testing.T) {
			if got := internalListenerState(test.listeners); got != test.want {
				t.Fatalf("internal listener state = %q, want %q", got, test.want)
			}
		})
	}
}

func TestRevisionSocketsUnavailableAndInvalid(t *testing.T) {
	rows, err := revisionSockets("socket=udp:192.0.2.20:5060")
	if err != nil {
		t.Fatal(err)
	}
	got := compareRevisionSockets(rows, nil, nil)
	if got[0].Local != nil || got[0].Binding != "unknown" {
		t.Fatalf("missing inventory should stay unknown: %+v", got)
	}
	for _, wire := range []string{
		"",
		"socket=udp:0.0.0.0:5060",
		"socket=tls:hostname:5061",
		"socket=unsupported:127.0.0.1:5060",
		"socket=tls:192.0.2.20:80",
		"socket=hep_udp:127.0.0.1:7500",
		"socket=udp:192.0.2.20:5062 as 198.51.100.20:6062 extra",
		"socket=udp:192.0.2.20:5062 as 224.0.0.1:6062",
	} {
		if _, err := revisionSockets(wire); err == nil {
			t.Fatalf("unsupported or unavailable socket was accepted: %q", wire)
		}
	}
}

func TestAssessLinkCounters(t *testing.T) {
	for _, tt := range []struct{ wire, want string }{
		{`[{"ifindex":1,"ifname":"lo","stats64":{"rx":{"errors":0,"dropped":0},"tx":{"errors":0,"dropped":0}}}]`, "PASS"},
		{`[{"ifindex":1,"ifname":"lo","stats64":{"rx":{"errors":0,"dropped":0},"tx":{"errors":0}}}]`, "UNKNOWN"},
		{`[{"ifindex":1,"ifname":"lo","stats64":{"rx":{"errors":0,"dropped":5},"tx":{"errors":0}}}]`, "WARN"},
		{`[{"ifindex":1,"ifname":"lo"}]`, "UNKNOWN"},
		{`[]`, "UNKNOWN"},
	} {
		state, _, _ := assessLinkCounters(json.RawMessage(tt.wire))
		if state != tt.want {
			t.Fatalf("%s: got %s, want %s", tt.wire, state, tt.want)
		}
	}
}
