package network

import (
	"encoding/json"
	"net"
	"testing"
)

func TestInterfaceVLANJSONIsOptional(t *testing.T) {
	for _, tt := range []struct {
		vlan *VLAN
		want string
	}{
		{nil, ""},
		{&VLAN{ID: 0}, `{"id":0}`},
		{&VLAN{ID: 40, Parent: "ens5"}, `{"id":40,"parent":"ens5"}`},
	} {
		data, err := json.Marshal(Interface{Name: "fixture", VLAN: tt.vlan})
		if err != nil {
			t.Fatal(err)
		}
		var fields map[string]json.RawMessage
		if err := json.Unmarshal(data, &fields); err != nil {
			t.Fatal(err)
		}
		if got := string(fields["vlan"]); got != tt.want {
			t.Fatalf("VLAN JSON = %q, want %q", got, tt.want)
		}
	}
}

func TestParseInterfaceAddressKeepsHostBitsAndFamily(t *testing.T) {
	tests := []struct {
		name string
		ip   net.IP
		mask net.IPMask
		want Address
	}{
		{"IPv4", net.ParseIP("192.0.2.47"), net.CIDRMask(24, 32), Address{"ipv4", "192.0.2.47", 24}},
		{"IPv6", net.ParseIP("2001:db8::2a"), net.CIDRMask(64, 128), Address{"ipv6", "2001:db8::2a", 64}},
		{"IPv4 mapped in IPv6", net.ParseIP("::ffff:192.0.2.47"), net.CIDRMask(128, 128),
			Address{"ipv6", "::ffff:192.0.2.47", 128}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			got, err := parseInterfaceAddress(&net.IPNet{IP: tt.ip, Mask: tt.mask})
			if err != nil || got != tt.want {
				t.Fatalf("parseInterfaceAddress() = %#v, %v; want %#v", got, err, tt.want)
			}
		})
	}
}
