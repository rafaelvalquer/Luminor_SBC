package networkconfig

import (
	"slices"
	"testing"
)

func TestNormalizeDNSKeepsOperatorOrderAndCopiesServers(t *testing.T) {
	input := []string{" 2606:4700:4700:0::1111 ", "1.1.1.1"}
	profile, err := Normalize(Configuration{DNS: &DNSConfiguration{Mode: DNSManual, Servers: input}})
	if err != nil {
		t.Fatal(err)
	}
	input[0] = "8.8.8.8"
	if !slices.Equal(profile.DNS.Servers, []string{"2606:4700:4700::1111", "1.1.1.1"}) {
		t.Fatalf("ordem ou independência da lista de DNS incorreta: %v", profile.DNS.Servers)
	}
	automatic, err := Normalize(Configuration{DNS: &DNSConfiguration{Mode: DNSAutomatic}})
	if err != nil || automatic.DNS == nil || automatic.DNS.Servers == nil || len(automatic.DNS.Servers) != 0 {
		t.Fatalf("modo automático precisa ser explícito: %#v, %v", automatic.DNS, err)
	}
	legacy, err := Normalize(Configuration{})
	if err != nil || legacy.DNS != nil {
		t.Fatalf("perfil anterior deve omitir DNS: %#v, %v", legacy.DNS, err)
	}
}

func TestNormalizeDNSRejectsInvalidServers(t *testing.T) {
	for _, dns := range []DNSConfiguration{
		{Mode: DNSManual}, {Mode: DNSAutomatic, Servers: []string{"1.1.1.1"}}, {Mode: "unknown"},
		{Mode: DNSManual, Servers: []string{"1.1.1.1", "8.8.8.8", "8.8.4.4", "9.9.9.9"}},
		{Mode: DNSManual, Servers: []string{"2606:4700:4700::1111", "2606:4700:4700:0::1111"}},
		{Mode: DNSManual, Servers: []string{"127.0.0.53"}},
		{Mode: DNSManual, Servers: []string{"::"}},
		{Mode: DNSManual, Servers: []string{"1.1.1.1#53"}},
		{Mode: DNSManual, Servers: []string{"fe80::1%eth0"}},
	} {
		if _, err := Normalize(Configuration{DNS: &dns}); err == nil {
			t.Errorf("DNS inválido aceito: %+v", dns)
		}
	}
}
