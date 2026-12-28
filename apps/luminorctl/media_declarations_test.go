package main

import (
	"encoding/json"
	"net/netip"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
)

func TestDeclaredMediaAddresses(t *testing.T) {
	file := `[other]
interface = ignored/192.0.2.99
[rtpengine]
interface = external/192.0.2.20!198.51.100.20;external/2001:db8::20;lan/eth0;remote/rtp.example;edge=external;
redis-password = test-private-marker
`
	got, err := parseMediaDeclarations(file)
	if err != nil || len(got.Interfaces) != 5 || got.Overrides != 1 {
		t.Fatalf("unexpected declarations: %+v / %v", got, err)
	}
	got.compare(&network.Inventory{Interfaces: []network.Interface{{
		Name:      "eth0",
		Addresses: []network.Address{{Address: "192.0.2.20"}, {Address: "2001:db8::20"}},
	}}}, []mediaBinding{{Name: "external", Address: netip.MustParseAddr("192.0.2.20")}})
	rows := got.Interfaces
	if rows[0].Advertised == nil || rows[0].Advertised.String() != "198.51.100.20" ||
		rows[0].InInventory == nil || !*rows[0].InInventory || rows[0].InNG == nil || !*rows[0].InNG {
		t.Fatalf("unexpected literal mapping: %+v", rows[0])
	}
	if rows[1].InNG == nil || *rows[1].InNG || rows[2].InInventory == nil || !*rows[2].InInventory ||
		rows[2].InNG != nil || rows[3].InInventory != nil || rows[3].InNG != nil || rows[4].AliasOf != "external" {
		t.Fatalf("unexpected dynamic or dual-stack projection: %+v", rows)
	}
	body, err := json.Marshal(got)
	if err != nil || strings.Contains(string(body), "test-private-marker") {
		t.Fatalf("configuration content leaked: %s / %v", body, err)
	}
}

func TestInvalidMediaDeclarations(t *testing.T) {
	for _, value := range []string{
		"interface=0.0.0.0",
		"interface=external/192.0.2.20!2001:db8::20",
		"interface=external/192.0.2.20!unresolved.example",
		"interface=alias=missing",
		"interface=192.0.2.20\ninterface=198.51.100.20",
	} {
		if _, err := parseMediaDeclarations("[rtpengine]\n" + value); err == nil {
			t.Fatalf("unsupported declaration accepted: %q", value)
		}
	}
}
