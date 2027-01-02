package main

import (
	"slices"
	"strings"
	"testing"
)

func TestUsesRTPInterfaceOnlyForTrunkField(t *testing.T) {
	cases := []struct {
		profile string
		want    bool
	}{
		{`{"trunks":[{"id":"legacy"},{"id":"other"}]}`, false},
		{`{"trunks":[{"id":"legacy","description":"media_interface"}],"media_interface":"outside"}`, false},
		{`{"trunks":[{"id":"legacy"},{"id":"other","media_interface":"outside"}]}`, true},
		{`{"trunks":[{"id":"other","media_interface":null}]}`, true},
		{`{"trunks":[{"id":`, false},
	}
	for _, tc := range cases {
		if got := usesRTPInterface([]byte(tc.profile)); got != tc.want {
			t.Errorf("usesRTPInterface(%q) = %t, want %t", tc.profile, got, tc.want)
		}
	}
}

func TestParseProvisionedRTPInterfacesPreservesRelayOrder(t *testing.T) {
	inventory := `{"media_bind":"192.0.2.1","media_interfaces":[{"name":"z-default","bind":"192.0.2.1"},{"name":"a-alternate","bind":"192.0.2.2"}]}`
	names, err := parseProvisionedRTPInterfaces([]byte(inventory))
	if err != nil || !slices.Equal(names, []string{"z-default", "a-alternate"}) {
		t.Fatalf("unexpected relay interface order: %q, %v", names, err)
	}
	names, err = parseProvisionedRTPInterfaces([]byte(`{"media_bind":"192.0.2.1"}`))
	if err != nil || len(names) != 0 {
		t.Fatalf("legacy relay pair unexpectedly exposes names: %q, %v", names, err)
	}
	for _, invalid := range []string{
		`{"media_interfaces":[{"name":"default"},{"name":"default"}]}`,
		`{"media_interfaces":[{"name":"bad name"}]}`,
		`{"media_interfaces":[{"name":""}]}`,
		`{"media_interfaces":[{"name":99}]}`,
		`{"media_interfaces":{"name":"inside"}}`,
		inventory + "\n{}",
		inventory + strings.Repeat(" ", 4096),
	} {
		if _, err := parseProvisionedRTPInterfaces([]byte(invalid)); err == nil {
			t.Errorf("unexpectedly accepted invalid relay inventory %q", invalid)
		}
	}
}

func TestRTPInterfacesArtifactRequiresExactInstalledOrder(t *testing.T) {
	legacy := "route {\n}\n"
	exact := rtpInterfaceArtifactMarker + " inside,outside\n" + legacy
	installed := []string{"inside", "outside"}
	for _, tc := range []struct {
		name      string
		artifact  string
		installed []string
		valid     bool
	}{
		{"legacy", legacy, nil, true},
		{"exact order", exact, installed, true},
		{"wrong default", exact, []string{"outside", "inside"}, false},
		{"removed interface", exact, []string{"inside"}, false},
		{"missing marker", legacy, installed, false},
		{"unexpected marker", exact, nil, false},
		{"duplicate marker", exact + exact, installed, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := checkRTPInterfacesArtifact([]byte(tc.artifact), tc.installed); got != tc.valid {
				t.Fatalf("artifact validation = %t, want %t", got, tc.valid)
			}
		})
	}
}
