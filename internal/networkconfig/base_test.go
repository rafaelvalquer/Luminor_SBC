package networkconfig

import "testing"

func TestCanonicalBasePreservesNativeDefaultIdentity(t *testing.T) {
	input := Configuration{Base: &BaseConfiguration{
		Addresses:       []BaseAddress{{Interface: "eth0", Address: "2001:0db8:1::20/64", Replaces: "2001:db8:1::10/64"}},
		Defaults:        []Route{{Destination: "::/0", Interface: "eth0", Gateway: "2001:db8:1::1", Metric: 10}},
		RemovedDefaults: []Route{{Destination: "::/0", Interface: "eth0", Gateway: "2001:db8:1::2"}},
	}}
	value, err := Normalize(input)
	if err != nil {
		t.Fatal(err)
	}
	if value.Base.Addresses[0].Address != "2001:db8:1::20/64" || value.Base.RemovedDefaults[0].Metric != 0 {
		t.Fatalf("perfil normalizado: %+v", value.Base)
	}
	if value.Base == input.Base {
		t.Fatal("normalização reutilizou dados mutáveis")
	}
	legacy, _ := Normalize(Configuration{})
	empty, _ := Normalize(Configuration{Base: &BaseConfiguration{}})
	if empty.Base != nil || Revision(empty) != Revision(legacy) {
		t.Fatal("uma extensão vazia alterou a revisão legada")
	}
}

func TestCanonicalBaseRejectsAmbiguousAddressesAndMetrics(t *testing.T) {
	cases := []BaseConfiguration{
		{Addresses: []BaseAddress{{Interface: "eth0", Address: "10.81.1.5/24", Replaces: "fd81::2/64"}}},
		{Addresses: []BaseAddress{{Interface: "eth0", Address: "10.81.1.5/24"}, {Interface: "eth1", Address: "10.81.1.5/28"}}},
		{Defaults: []Route{
			{Destination: "0.0.0.0/0", Interface: "eth0", Gateway: "10.81.1.1", Metric: 7},
			{Destination: "0.0.0.0/0", Interface: "eth1", Gateway: "10.81.2.1", Metric: 7},
		}},
	}
	for _, test := range cases {
		if _, err := CanonicalBase(&test); err == nil {
			t.Errorf("configuração inválida aceita: %+v", test)
		}
	}
}
