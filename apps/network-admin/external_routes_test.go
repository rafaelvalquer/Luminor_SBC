package main

import (
	"bytes"
	"encoding/base64"
	"net/netip"
	"os"
	"os/exec"
	"slices"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
	"github.com/rafaelvalquer/Luminor_SBC/internal/networkconfig"
)

func TestWireGuardRouteCoverage(t *testing.T) {
	allowed := parseWireGuardAllowedIPs("peerA\t10.120.0.0/16, fd20:120::/48\npeerB\t(none)\n")
	for _, cidr := range []string{"10.120.1.0/24", "10.120.0.0/16", "fd20:120:0:a::/64"} {
		if !coveredByPeer(netip.MustParsePrefix(cidr), allowed) {
			t.Fatalf("destino da extensão %s não reconhecido", cidr)
		}
	}
	for _, cidr := range []string{"10.0.0.0/8", "10.121.0.0/16", "fd30::/16", "0.0.0.0/0"} {
		if coveredByPeer(netip.MustParsePrefix(cidr), allowed) {
			t.Fatalf("a extensão não autoriza %s", cidr)
		}
	}
}

func TestRouteOwnershipRequiresSimpleExactKernelRoute(t *testing.T) {
	configuration := networkconfig.Route{Destination: "10.90.0.0/24", Gateway: "192.168.10.1", Interface: "eth0", Metric: 120}
	observed := network.ObservedRoute{
		Destination: configuration.Destination, Gateway: configuration.Gateway, Interface: configuration.Interface,
		Metric: configuration.Metric, Table: "main", Protocol: routeProtocol,
	}
	if !routeMatches(configuration, observed) {
		t.Fatal("a rota exata não foi reconhecida")
	}
	for _, mutate := range []func(*network.ObservedRoute){
		func(r *network.ObservedRoute) { r.Multipath = true },
		func(r *network.ObservedRoute) { r.Type = "blackhole" },
		func(r *network.ObservedRoute) { r.Table = "500" },
		func(r *network.ObservedRoute) { r.Protocol = "static" },
		func(r *network.ObservedRoute) { r.Gateway = "192.168.10.2" },
		func(r *network.ObservedRoute) { r.Interface = "eth1" },
		func(r *network.ObservedRoute) { r.Metric++ },
	} {
		candidate := observed
		mutate(&candidate)
		if routeMatches(configuration, candidate) {
			t.Errorf("a rota de terceiros parece gerenciada: %+v", candidate)
		}
	}
}

func TestExistingStaticRoutesNamespace(t *testing.T) {
	if os.Getenv("LUMINOR_NETWORK_EXTERNAL_NS_TEST") != "1" {
		t.Skip("requires a disposable Linux network namespace")
	}
	ctx := t.Context()
	observe := func() network.ObservedInventory {
		t.Helper()
		inventory, err := network.Observe(ctx)
		if err != nil {
			t.Fatal(err)
		}
		return inventory
	}
	initial := observe()
	if len(initial.Interfaces) != 1 || initial.Interfaces[0].Name != "lo" || len(initial.Routes) != 0 {
		t.Fatal("requires an isolated namespace with only loopback and no routes")
	}
	ip := func(args ...string) {
		t.Helper()
		if err := runIP(ctx, args...); err != nil {
			t.Fatal(err)
		}
	}
	ip("link", "add", "eth0", "type", "veth", "peer", "name", "peer0")
	ip("link", "set", "dev", "eth0", "up")
	ip("link", "set", "dev", "peer0", "up")
	ip("address", "add", "192.168.186.2/24", "dev", "eth0")
	ip("address", "add", "172.26.145.2/32", "dev", "lo")
	ip("route", "add", "default", "via", "192.168.186.1", "dev", "eth0")
	ip("route", "add", "10.111.0.0/16", "via", "192.168.186.1", "dev", "eth0", "metric", "50", "proto", "static")
	ip("route", "add", "10.112.0.0/16", "via", "192.168.186.1", "dev", "eth0", "metric", "50", "proto", routeProtocol)

	t.Run("physical", func(t *testing.T) {
		baseline := observe()
		first := networkconfig.Route{
			Destination: "10.95.0.0/24", Interface: "eth0", Gateway: "192.168.186.1", Metric: 170,
		}
		target := networkconfig.Configuration{Routes: []networkconfig.Route{first}}
		empty := networkconfig.Configuration{}
		validate := func(plan networkconfig.Configuration) error {
			return validateLiveContext(ctx, plan, empty, observe())
		}
		for _, conflicting := range []networkconfig.Route{
			{Destination: "192.168.186.1/32", Interface: "eth0", Metric: 91},
			{Destination: "172.26.145.0/24", Interface: "eth0", Metric: 91},
			{Destination: "10.111.0.0/24", Interface: "eth0", Metric: 91},
			{Destination: "10.112.0.0/16", Interface: "eth0", Gateway: first.Gateway, Metric: 50},
			{Destination: first.Destination, Interface: "eth0", Gateway: "192.168.186.2", Metric: 91},
			{Destination: first.Destination, Interface: "eth0", Gateway: "192.168.100.1", Metric: 91},
			{Destination: first.Destination, Interface: "without-link", Metric: 91},
		} {
			if err := validate(networkconfig.Configuration{Routes: []networkconfig.Route{conflicting}}); err == nil {
				t.Fatalf("rota conflitante não recusada: %+v", conflicting)
			}
		}
		if err := validate(target); err != nil {
			t.Fatal(err)
		}
		if err := reconcile(ctx, target, empty, target, false); err != nil {
			t.Fatal(err)
		}
		second := first
		second.Gateway = "192.168.186.3"
		edited := networkconfig.Configuration{Routes: []networkconfig.Route{second}}
		if err := reconcile(ctx, edited, target, edited, false); err != nil {
			t.Fatal(err)
		}
		if observedManagedRoute(observe().Routes, first) {
			t.Fatal("rota substituída permaneceu no kernel")
		}
		if err := reconcile(ctx, target, target, edited, true); err != nil {
			t.Fatal(err)
		}
		if observedManagedRoute(observe().Routes, second) {
			t.Fatal("rota temporária permaneceu após o retorno")
		}
		if err := runRoute(ctx, "delete", first); err != nil {
			t.Fatal(err)
		}
		if err := restoreConfirmed(target); err != nil {
			t.Fatalf("o perfil confirmado não restaurou a rota: %v", err)
		}
		if err := reconcile(ctx, empty, target, empty, false); err != nil {
			t.Fatal(err)
		}
		after := observe()
		if !slices.Equal(after.Routes, baseline.Routes) || len(after.Interfaces) != len(baseline.Interfaces) {
			t.Fatalf("inventário externo divergiu após o retorno: %+v", after)
		}
		for _, before := range baseline.Interfaces {
			if !slices.ContainsFunc(after.Interfaces, func(link network.ObservedInterface) bool {
				return link.Name == before.Name && link.Index == before.Index && link.HardwareAddress == before.HardwareAddress
			}) {
				t.Fatalf("o link %s foi recriado", before.Name)
			}
		}
	})

	t.Run("wireguard", func(t *testing.T) {
		if _, err := os.Stat("/usr/bin/wg"); err != nil {
			t.Skip("WireGuard tools not installed in the disposable environment")
		}
		if err := runIP(ctx, "link", "add", "lum-wgtest", "type", "wireguard"); err != nil {
			t.Skipf("kernel WireGuard unavailable: %v", err)
		}
		ip("link", "set", "dev", "lum-wgtest", "up")
		identifiedPeer := base64.StdEncoding.EncodeToString(bytes.Repeat([]byte{0x42}, 32))
		if data, err := exec.CommandContext(ctx, "/usr/bin/wg", "set", "lum-wgtest", "peer", identifiedPeer, "allowed-ips", "10.120.0.0/16").CombinedOutput(); err != nil {
			t.Fatalf("laboratory peer setup failed: %v %s", err, data)
		}
		index := slices.IndexFunc(observe().Interfaces, func(link network.ObservedInterface) bool { return link.Name == "lum-wgtest" })
		before := observe().Interfaces[index]
		first := networkconfig.Route{Destination: "10.120.1.0/24", Interface: before.Name, Metric: 180}
		empty := networkconfig.Configuration{}
		blocked := first
		blocked.Destination = "10.121.0.0/16"
		if err := validateLiveContext(ctx, networkconfig.Configuration{Routes: []networkconfig.Route{blocked}}, empty, observe()); err == nil {
			t.Fatal("destino fora dos AllowedIPs foi aceito")
		}
		target := networkconfig.Configuration{Routes: []networkconfig.Route{first}}
		if err := reconcile(ctx, target, empty, target, false); err != nil {
			t.Fatal(err)
		}
		changed := first
		changed.Metric++
		edited := networkconfig.Configuration{Routes: []networkconfig.Route{changed}}
		if err := reconcile(ctx, edited, target, edited, false); err != nil {
			t.Fatal(err)
		}
		if err := reconcile(ctx, target, target, edited, true); err != nil {
			t.Fatal(err)
		}
		if err := reconcile(ctx, empty, target, empty, false); err != nil {
			t.Fatal(err)
		}
		after := observe()
		if observedManagedRoute(after.Routes, first) ||
			!slices.ContainsFunc(after.Interfaces, func(link network.ObservedInterface) bool {
				return link.Name == before.Name && link.Index == before.Index
			}) {
			t.Fatal("o retorno falhou ou alterou a instância do túnel")
		}
	})
}
