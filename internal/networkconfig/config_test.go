package networkconfig

import (
	"encoding/json"
	"reflect"
	"slices"
	"strings"
	"testing"
)

func example() Configuration {
	return Configuration{
		Interfaces: []Interface{
			{Name: "lum-vlan20", Kind: KindVLAN, Parent: "enp1s0", VLANID: 20, Up: true,
				Addresses: []string{"fd00:AC01:0000:0000:0000:0000:0000:0002/64", "192.0.2.2/24"}},
			{Name: "lum-dummy", Kind: KindDummy, Up: true, Addresses: []string{"198.51.100.10/32"}},
		},
		Routes: []Route{
			{Destination: "::/0", Interface: "lum-vlan20", Gateway: "fd00:AC01:0:0:0:0:0:1", Metric: 200},
			{Destination: "0.0.0.0/0", Interface: "lum-vlan20", Gateway: "192.0.2.1", Metric: 300},
			{Destination: "0.0.0.0/0", Interface: "lum-vlan20", Gateway: "192.0.2.4", Metric: 600},
			{Destination: "203.0.113.0/24", Interface: "lum-dummy", Metric: 80},
		},
	}
}

func TestNormalizeCanonicalAndIndependent(t *testing.T) {
	input := example()
	initial, err := Normalize(input)
	if err != nil {
		t.Fatal(err)
	}
	if initial.Interfaces[0].Name != "lum-dummy" ||
		!slices.Equal(initial.Interfaces[1].Addresses, []string{"192.0.2.2/24", "fd00:ac01::2/64"}) ||
		initial.Routes[3].Gateway != "fd00:ac01::1" {
		t.Fatalf("configuration not canonical: %+v", initial)
	}
	if input.Interfaces[0].Addresses[0] != "fd00:AC01:0000:0000:0000:0000:0000:0002/64" {
		t.Fatal("normalization altered the input")
	}
	slices.Reverse(input.Interfaces[0].Addresses)
	slices.Reverse(input.Interfaces)
	slices.Reverse(input.Routes)
	next, err := Normalize(input)
	if err != nil || !reflect.DeepEqual(initial, next) || Revision(initial) != Revision(next) {
		t.Fatalf("reordered configuration changed revision: %+v %v", next, err)
	}
	next.Routes[0].Metric++
	if Revision(next) == Revision(initial) {
		t.Fatal("the changed metric did not change the revision")
	}
}

func TestNormalizeEmptyDocument(t *testing.T) {
	normalized, err := Normalize(Configuration{})
	if err != nil {
		t.Fatal(err)
	}
	data, err := json.Marshal(normalized)
	if err != nil || string(data) != `{"interfaces":[],"routes":[]}` {
		t.Fatalf("wrong empty snapshot: %s (%v)", data, err)
	}
}

func TestNormalizeRejectsInvalidOrConflictingConfiguration(t *testing.T) {
	cases := []struct {
		name string
		edit func(*Configuration)
		want string
	}{
		{"external name", func(c *Configuration) { c.Interfaces[0].Name = "eth0" }, "prefixo lum-"},
		{"too long name", func(c *Configuration) { c.Interfaces[0].Name = "lum-123456789012" }, "15 caracteres"},
		{"invalid name", func(c *Configuration) { c.Interfaces[0].Name = "lum-eth;0" }, "prefixo lum-"},
		{"duplicate name", func(c *Configuration) { c.Interfaces[1].Name = c.Interfaces[0].Name }, "interface duplicada"},
		{"unsupported kind", func(c *Configuration) { c.Interfaces[0].Kind = "bridge" }, "não suportado"},
		{"dummy with parent", func(c *Configuration) { c.Interfaces[1].Parent = "enp2s0" }, "dummy"},
		{"vlan index reserved", func(c *Configuration) { c.Interfaces[0].VLANID = 4095 }, "entre 1 e 4094"},
		{"vlan invalid parent", func(c *Configuration) { c.Interfaces[0].Parent = "lo" }, "pai física"},
		{"vlan nested parent", func(c *Configuration) { c.Interfaces[0].Parent = c.Interfaces[1].Name }, "pai física"},
		{"duplicate tag on parent", func(c *Configuration) {
			c.Interfaces[1] = Interface{Name: "lum-test", Kind: KindVLAN, Parent: "enp1s0", VLANID: 20}
		}, "VLAN 20 duplicada"},
		{"bad IP", func(c *Configuration) { c.Interfaces[0].Addresses[0] = "192.0.2.2/33" }, "CIDR inválido"},
		{"unspecified IP", func(c *Configuration) { c.Interfaces[0].Addresses[0] = "0.0.0.0/32" }, "reservado"},
		{"CIDR default as address", func(c *Configuration) { c.Interfaces[0].Addresses[0] = "192.0.2.2/0" }, "CIDR inválido"},
		{"v4 directed broadcast", func(c *Configuration) { c.Interfaces[0].Addresses[0] = "192.0.2.255/24" }, "CIDR inválido"},
		{"network address", func(c *Configuration) { c.Interfaces[0].Addresses[0] = "192.0.2.0/24" }, "CIDR inválido"},
		{"IPv6 mapped", func(c *Configuration) { c.Interfaces[0].Addresses[0] = "::ffff:192.0.2.2/120" }, "CIDR inválido"},
		{"duplicate IP", func(c *Configuration) { c.Interfaces[1].Addresses[0] = "192.0.2.2/32" }, "duplicado"},
		{"overlapping L3 prefixes", func(c *Configuration) { c.Interfaces[1].Addresses[0] = "192.0.2.7/32" }, "sobrepostas"},
		{"unknown default egress", func(c *Configuration) { c.Routes[0].Interface = "eth0" }, "interface de saída"},
		{"loopback static egress", func(c *Configuration) { c.Routes[3].Interface = "lo" }, "interface de saída"},
		{"disabled route egress", func(c *Configuration) { c.Interfaces[0].Up = false }, "habilitada"},
		{"destination has host bits", func(c *Configuration) { c.Routes[0].Destination = "fd12::2/64" }, "destino CIDR"},
		{"route to multicast", func(c *Configuration) { c.Routes[0].Destination = "ff00::/8" }, "destino CIDR"},
		{"route to loopback", func(c *Configuration) { c.Routes[0].Destination = "::1/128" }, "destino CIDR"},
		{"default without gateway", func(c *Configuration) { c.Routes[0].Gateway = "" }, "exige um gateway"},
		{"gateway family", func(c *Configuration) { c.Routes[0].Gateway = "192.0.2.1" }, "gateway inválido"},
		{"unreachable gateway", func(c *Configuration) { c.Routes[0].Gateway = "fd55::1" }, "fora das redes"},
		{"link local gateway", func(c *Configuration) { c.Routes[0].Gateway = "fe80::1" }, "gateway inválido"},
		{"owned gateway", func(c *Configuration) { c.Routes[0].Gateway = "fd00:ac01::2" }, "configurado localmente"},
		{"zero metric", func(c *Configuration) { c.Routes[0].Metric = 0 }, "métrica"},
		{"duplicate kernel route key", func(c *Configuration) { c.Routes[1].Metric = c.Routes[2].Metric }, "duplicada"},
		{"too many routes", func(c *Configuration) { c.Routes = make([]Route, maxRoutes+1) }, "limite"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			input := example()
			tc.edit(&input)
			_, err := Normalize(input)
			if err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("expected error containing %q, got %v", tc.want, err)
			}
		})
	}
}

func TestNormalizeStaticRoutesOnExistingLinks(t *testing.T) {
	input := Configuration{Routes: []Route{
		{Destination: "10.90.0.0/24", Interface: "eth0", Gateway: "192.168.0.1", Metric: 200},
		{Destination: "fd00:DA00::/64", Interface: "lum-v010", Metric: 300},
	}}
	got, err := Normalize(input)
	if err != nil {
		t.Fatal(err)
	}
	if len(got.Interfaces) != 0 || got.Routes[0] != input.Routes[0] || got.Routes[1].Destination != "fd00:da00::/64" {
		t.Fatalf("rotas em interfaces existentes não normalizadas: %+v", got)
	}
}

func TestPointToPointIPv4Prefix(t *testing.T) {
	input := example()
	input.Interfaces[0].Addresses[1] = "192.0.2.0/31"
	input.Routes[2].Gateway = "192.0.2.1"
	if _, err := Normalize(input); err != nil {
		t.Fatal(err)
	}
}
