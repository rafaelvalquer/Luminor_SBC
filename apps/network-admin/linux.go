package main

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"log/slog"
	"net"
	"net/netip"
	"os"
	"os/exec"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
	"github.com/rafaelvalquer/Luminor_SBC/internal/networkconfig"
)

const ownerAlias = "luminor-sbc-network-v1"
const routeProtocol = "242"

var machineID, _ = os.ReadFile("/etc/machine-id")

func linkMAC(name string) string {
	hash := sha256.Sum256([]byte(ownerAlias + ":" + string(machineID) + ":" + name))
	return net.HardwareAddr{0x02, hash[0], hash[1], hash[2], hash[3], hash[4]}.String()
}

func owns(link network.ObservedInterface, names map[string]bool) bool {
	return names[link.Name] && (link.Kind == "dummy" || link.Kind == "vlan") &&
		(link.Alias == "" || link.Alias == ownerAlias) && link.HardwareAddress == linkMAC(link.Name)
}

var privateRanges = []netip.Prefix{
	netip.MustParsePrefix("10.0.0.0/8"), netip.MustParsePrefix("172.16.0.0/12"),
	netip.MustParsePrefix("192.168.0.0/16"), netip.MustParsePrefix("fc00::/7"),
}

func private(prefix netip.Prefix) bool {
	return slices.ContainsFunc(privateRanges, func(scope netip.Prefix) bool {
		return scope.Bits() <= prefix.Bits() && scope.Contains(prefix.Addr())
	})
}

func runIP(ctx context.Context, args ...string) error {
	bounded, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	cmd := exec.CommandContext(bounded, "/usr/sbin/ip", args...)
	if output, err := cmd.CombinedOutput(); err != nil {
		slog.Warn("iproute2 recusou operação de rede", "args", args, "error", err, "output", strings.TrimSpace(string(output)))
		return fmt.Errorf("operação %s recusada pelo Linux", strings.Join(args[:min(3, len(args))], " "))
	}
	return nil
}

func validateLive(config, prior networkconfig.Configuration, observed network.ObservedInventory) error {
	owned := make(map[string]bool)
	for _, link := range prior.Interfaces {
		owned[link.Name] = true
	}
	links := make(map[string]network.ObservedInterface)
	for _, link := range observed.Interfaces {
		links[link.Name] = link
	}
	for _, next := range config.Interfaces {
		if link, exists := links[next.Name]; exists && !owns(link, owned) {
			return fmt.Errorf("interface %s pertence a outra configuração", next.Name)
		}
		if next.Kind == networkconfig.KindVLAN {
			if !links[next.Parent].VLANParent {
				return fmt.Errorf("interface pai %s está ausente ou protegida", next.Parent)
			}
			for _, link := range links {
				if !owns(link, owned) && link.VLAN != nil && link.VLAN.Parent == next.Parent && int(link.VLAN.ID) == next.VLANID {
					return fmt.Errorf("VLAN %d já configurada em %s", next.VLANID, next.Parent)
				}
			}
		}
		for _, addr := range next.Addresses {
			prefix := netip.MustParsePrefix(addr)
			if !private(prefix) {
				return fmt.Errorf("somente endereços privados ou ULA podem ser gerenciados: %s", addr)
			}
			for _, link := range links {
				if owns(link, owned) {
					continue
				}
				for _, existing := range link.Addresses {
					external, err := netip.ParsePrefix(fmt.Sprintf("%s/%d", existing.Address, existing.PrefixLength))
					if err == nil && prefix.Overlaps(external) {
						return fmt.Errorf("endereço %s conflita com a interface protegida %s", addr, link.Name)
					}
				}
			}
			for _, route := range observed.Routes {
				if owns(links[route.Interface], owned) || hasManagedRoute(prior.Routes, route) {
					continue
				}
				external, err := netip.ParsePrefix(route.Destination)
				if err == nil && external.Bits() != 0 && prefix.Overlaps(external) {
					return fmt.Errorf("endereço %s conflita com a rota protegida %s", addr, route.Destination)
				}
			}
		}
	}
	configured := make(map[string]bool, len(config.Interfaces))
	for _, link := range config.Interfaces {
		configured[link.Name] = true
	}
	for _, route := range config.Routes {
		destination := netip.MustParsePrefix(route.Destination)
		if destination.Bits() != 0 && !private(destination) {
			return fmt.Errorf("rota estática remota restrita a redes privadas ou ULA: %s", route.Destination)
		}
		if !configured[route.Interface] {
			if err := validateExistingEgress(route, links); err != nil {
				return err
			}
		}
		if destination.Bits() != 0 {
			for _, link := range observed.Interfaces {
				if owns(link, owned) {
					continue
				}
				for _, address := range link.Addresses {
					prefix, err := netip.ParsePrefix(fmt.Sprintf("%s/%d", address.Address, address.PrefixLength))
					if err == nil && destination.Overlaps(prefix) {
						return fmt.Errorf("rota %s conflita com o endereço protegido %s em %s", destination, prefix, link.Name)
					}
				}
			}
		}
		for _, existing := range observed.Routes {
			if owns(links[existing.Interface], owned) || hasManagedRoute(prior.Routes, existing) {
				continue
			}
			external, err := netip.ParsePrefix(existing.Destination)
			if err != nil || external.Addr().BitLen() != destination.Addr().BitLen() {
				continue
			}
			switch {
			case destination.Bits() == 0 && external.Bits() == 0 && (existing.Table == "main" || existing.Table == "254") && route.Metric <= existing.Metric:
				return fmt.Errorf("métrica %d substituiria uma rota padrão externa de métrica %d", route.Metric, existing.Metric)
			case destination.Bits() != 0 && external.Bits() != 0 && destination.Overlaps(external):
				return fmt.Errorf("rota %s conflita com a rota protegida %s", route.Destination, existing.Destination)
			}
		}
	}
	return nil
}

func eligibleExistingEgress(link network.ObservedInterface) bool {
	switch link.Kind {
	case "physical", "veth":
		return link.VLANParent && link.AdministrativeUp
	case "wireguard":
		return link.AdministrativeUp
	default:
		return false
	}
}

func validateExistingEgress(route networkconfig.Route, links map[string]network.ObservedInterface) error {
	link := links[route.Interface]
	if !eligibleExistingEgress(link) {
		return fmt.Errorf("rota %s: interface existente %s ausente, desabilitada ou incompatível", route.Destination, route.Interface)
	}
	if link.Kind == "wireguard" && route.Gateway != "" {
		return fmt.Errorf("rota %s: um enlace WireGuard exige uma rota direta sem gateway", route.Destination)
	}
	if route.Gateway == "" {
		return nil
	}
	gateway := netip.MustParseAddr(route.Gateway)
	for _, candidate := range links {
		for _, observed := range candidate.Addresses {
			address, err := netip.ParseAddr(observed.Address)
			if err == nil && address == gateway {
				return fmt.Errorf("rota %s: gateway %s é um endereço local", route.Destination, gateway)
			}
		}
	}
	if !slices.ContainsFunc(link.Addresses, func(observed network.Address) bool {
		address, err := netip.ParseAddr(observed.Address)
		return err == nil && networkconfig.GatewayInSubnet(netip.PrefixFrom(address, observed.PrefixLength), gateway)
	}) {
		return fmt.Errorf("rota %s: gateway %s fora das redes observadas em %s", route.Destination, gateway, link.Name)
	}
	return nil
}

func validateLiveContext(ctx context.Context, config, prior networkconfig.Configuration, observed network.ObservedInventory) error {
	if err := validateLive(config, prior, observed); err != nil {
		return err
	}
	allowedByLink := make(map[string][]netip.Prefix)
	for _, route := range config.Routes {
		if !slices.ContainsFunc(observed.Interfaces, func(link network.ObservedInterface) bool {
			return link.Name == route.Interface && link.Kind == "wireguard"
		}) {
			continue
		}
		prefixes, ok := allowedByLink[route.Interface]
		if !ok {
			var err error
			prefixes, err = readWireGuardAllowedIPs(ctx, route.Interface)
			if err != nil {
				return err
			}
			allowedByLink[route.Interface] = prefixes
		}
		if !coveredByPeer(netip.MustParsePrefix(route.Destination), prefixes) {
			return fmt.Errorf("rota %s não coberta pelos AllowedIPs de um par em %s", route.Destination, route.Interface)
		}
	}
	return nil
}

func readWireGuardAllowedIPs(ctx context.Context, name string) ([]netip.Prefix, error) {
	bounded, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	// Request only the public peer identifiers and AllowedIPs. The parser
	// ignores identifiers, and command output never enters logs or responses.
	raw, err := exec.CommandContext(bounded, "/usr/bin/wg", "show", name, "allowed-ips").Output()
	if err != nil {
		return nil, fmt.Errorf("AllowedIPs indisponíveis em %s", name)
	}
	return parseWireGuardAllowedIPs(string(raw)), nil
}

func parseWireGuardAllowedIPs(raw string) []netip.Prefix {
	var result []netip.Prefix
	for line := range strings.SplitSeq(raw, "\n") {
		fields := strings.Fields(strings.ReplaceAll(line, ",", " "))
		if len(fields) < 2 {
			continue
		}
		for _, field := range fields[1:] {
			prefix, err := netip.ParsePrefix(field)
			if err == nil && !prefix.Addr().Is4In6() {
				result = append(result, prefix.Masked())
			}
		}
	}
	return result
}

func coveredByPeer(destination netip.Prefix, allowed []netip.Prefix) bool {
	return slices.ContainsFunc(allowed, func(prefix netip.Prefix) bool {
		return prefix.Bits() <= destination.Bits() && prefix.Contains(destination.Addr())
	})
}

func routeMatches(want networkconfig.Route, observed network.ObservedRoute) bool {
	return observed.Destination == want.Destination && observed.Gateway == want.Gateway &&
		observed.Interface == want.Interface && observed.Metric == want.Metric &&
		(observed.Table == "main" || observed.Table == "254") && observed.Protocol == routeProtocol &&
		(observed.Type == "" || observed.Type == "unicast") && !observed.Multipath
}

func hasManagedRoute(known []networkconfig.Route, observed network.ObservedRoute) bool {
	return slices.ContainsFunc(known, func(route networkconfig.Route) bool { return routeMatches(route, observed) })
}

func observedManagedRoute(observed []network.ObservedRoute, wanted networkconfig.Route) bool {
	return slices.ContainsFunc(observed, func(route network.ObservedRoute) bool { return routeMatches(wanted, route) })
}

func runRoute(ctx context.Context, action string, route networkconfig.Route) error {
	family := "-4"
	if netip.MustParsePrefix(route.Destination).Addr().Is6() {
		family = "-6"
	}
	args := []string{family, "route", action, route.Destination}
	if route.Gateway != "" {
		args = append(args, "via", route.Gateway)
	}
	args = append(args, "dev", route.Interface, "metric", strconv.FormatUint(uint64(route.Metric), 10), "table", "main", "proto", routeProtocol)
	return runIP(ctx, args...)
}

func reconcile(ctx context.Context, target, before, proposal networkconfig.Configuration, restoring bool) error {
	observed, err := network.Observe(ctx)
	if err != nil {
		return err
	}
	owned := map[string]bool{}
	for _, previous := range []networkconfig.Configuration{before, proposal} {
		for _, link := range previous.Interfaces {
			owned[link.Name] = true
		}
	}
	known := networkconfig.Configuration{
		Interfaces: append(slices.Clone(before.Interfaces), proposal.Interfaces...),
		Routes:     append(slices.Clone(before.Routes), proposal.Routes...),
	}
	wantedLinks := make(map[string]networkconfig.Interface, len(target.Interfaces))
	for _, link := range target.Interfaces {
		wantedLinks[link.Name] = link
	}
	if !restoring {
		if err := validateLiveContext(ctx, target, before, observed); err != nil {
			return err
		}
	}
	var pruneErr error
	for _, installed := range observed.Routes {
		if hasManagedRoute(known.Routes, installed) && !hasManagedRoute(target.Routes, installed) {
			stale := networkconfig.Route{
				Destination: installed.Destination, Gateway: installed.Gateway,
				Interface: installed.Interface, Metric: installed.Metric,
			}
			if err := runRoute(ctx, "delete", stale); err != nil {
				pruneErr = err
			}
		}
	}
	retained := make(map[string]bool)
	for _, link := range observed.Interfaces {
		if owns(link, owned) {
			if want, wanted := wantedLinks[link.Name]; wanted && matchesConfiguredLink(link, want) {
				retained[link.Name] = true
				continue
			}
			if err := runIP(ctx, "link", "delete", "dev", link.Name); err != nil {
				pruneErr = err
			}
		}
	}
	if pruneErr != nil {
		return pruneErr
	}
	if restoring {
		observed, err = network.Observe(ctx)
		if err != nil {
			return err
		}
		if err = validateLiveContext(ctx, target, known, observed); err != nil {
			return err
		}
	}
	for _, link := range target.Interfaces {
		if retained[link.Name] {
			continue
		}
		args := []string{"link", "add", "name", link.Name, "address", linkMAC(link.Name)}
		if link.Kind == networkconfig.KindVLAN {
			args = append(args, "link", link.Parent, "type", "vlan", "id", strconv.Itoa(link.VLANID))
		} else {
			args = append(args, "type", "dummy")
		}
		if err := runIP(ctx, args...); err != nil {
			return err
		}
		if err := runIP(ctx, "link", "set", "dev", link.Name, "alias", ownerAlias); err != nil {
			return err
		}
		for _, address := range link.Addresses {
			if err := runIP(ctx, "address", "add", address, "dev", link.Name); err != nil {
				return err
			}
		}
		if link.Up {
			if err := runIP(ctx, "link", "set", "dev", link.Name, "up"); err != nil {
				return err
			}
		}
	}
	if err := waitIPv6(ctx, target); err != nil {
		return err
	}
	observed, err = network.Observe(ctx)
	if err != nil {
		return err
	}
	for _, route := range target.Routes {
		if observedManagedRoute(observed.Routes, route) {
			continue
		}
		if err := runRoute(ctx, "add", route); err != nil {
			return err
		}
	}
	return verifyLiveWithRemoved(ctx, target, known.Routes)
}

func matchesConfiguredLink(link network.ObservedInterface, want networkconfig.Interface) bool {
	if link.Alias != ownerAlias || link.HardwareAddress != linkMAC(want.Name) ||
		want.Up != link.AdministrativeUp || want.Kind != link.Kind ||
		(want.Kind == networkconfig.KindVLAN && (link.VLAN == nil || int(link.VLAN.ID) != want.VLANID || link.VLAN.Parent != want.Parent)) {
		return false
	}
	addresses := []string{}
	for _, addr := range link.Addresses {
		ip, err := netip.ParseAddr(addr.Address)
		if err == nil && !ip.IsLinkLocalUnicast() {
			addresses = append(addresses, fmt.Sprintf("%s/%d", addr.Address, addr.PrefixLength))
		}
	}
	slices.Sort(addresses)
	expected := slices.Clone(want.Addresses)
	slices.Sort(expected)
	return slices.Equal(addresses, expected)
}

func waitIPv6(ctx context.Context, desired networkconfig.Configuration) error {
	for _, link := range desired.Interfaces {
		if !link.Up || !slices.ContainsFunc(link.Addresses, func(addr string) bool { return netip.MustParsePrefix(addr).Addr().Is6() }) {
			continue
		}
		bound, cancel := context.WithTimeout(ctx, 3*time.Second)
		err := readyAddress(bound, link)
		cancel()
		if err != nil {
			return err
		}
	}
	return nil
}

func readyAddress(ctx context.Context, link networkconfig.Interface) error {
	poll := time.NewTicker(150 * time.Millisecond)
	defer poll.Stop()
	for {
		raw, err := exec.CommandContext(ctx, "/usr/sbin/ip", "-j", "-6", "address", "show", "dev", link.Name).Output()
		if err != nil {
			return fmt.Errorf("endereços IPv6 não observáveis em %s", link.Name)
		}
		var response []struct {
			Addresses []struct {
				Local     string   `json:"local"`
				Tentative bool     `json:"tentative"`
				DADFailed bool     `json:"dadfailed"`
				Flags     []string `json:"flags"`
			} `json:"addr_info"`
		}
		if err = json.Unmarshal(raw, &response); err != nil || len(response) != 1 {
			return fmt.Errorf("resultado de endereços IPv6 inválido em %s", link.Name)
		}
		tentative := false
		for _, entry := range response[0].Addresses {
			if !slices.ContainsFunc(link.Addresses, func(addr string) bool { return netip.MustParsePrefix(addr).Addr().String() == entry.Local }) {
				continue
			}
			if entry.DADFailed || slices.Contains(entry.Flags, "dadfailed") {
				return fmt.Errorf("endereço IPv6 duplicado em %s", link.Name)
			}
			tentative = tentative || entry.Tentative || slices.Contains(entry.Flags, "tentative")
		}
		if !tentative {
			return nil
		}
		select {
		case <-ctx.Done():
			return fmt.Errorf("endereço IPv6 ainda está em verificação em %s", link.Name)
		case <-poll.C:
		}
	}
}

func verifyLive(ctx context.Context, desired networkconfig.Configuration) error {
	return verifyLiveWithRemoved(ctx, desired, nil)
}

func verifyLiveWithRemoved(ctx context.Context, desired networkconfig.Configuration, known []networkconfig.Route) error {
	if err := waitIPv6(ctx, desired); err != nil {
		return err
	}
	observed, err := network.Observe(ctx)
	if err != nil {
		return err
	}
	count := 0
	for _, link := range observed.Interfaces {
		if link.Alias != ownerAlias {
			continue
		}
		count++
		idx := slices.IndexFunc(desired.Interfaces, func(want networkconfig.Interface) bool { return want.Name == link.Name })
		if idx < 0 {
			return fmt.Errorf("interface gerenciada inesperada: %s", link.Name)
		}
		if !matchesConfiguredLink(link, desired.Interfaces[idx]) {
			return fmt.Errorf("estado divergente na interface %s", link.Name)
		}
	}
	if count != len(desired.Interfaces) {
		return fmt.Errorf("o Linux não apresentou todas as interfaces esperadas")
	}
	for _, want := range desired.Routes {
		if !observedManagedRoute(observed.Routes, want) {
			return fmt.Errorf("rota %s em %s não observada", want.Destination, want.Interface)
		}
	}
	for _, route := range observed.Routes {
		if route.Protocol != routeProtocol ||
			(!hasManagedRoute(known, route) && !slices.ContainsFunc(desired.Interfaces, func(link networkconfig.Interface) bool { return link.Name == route.Interface })) {
			continue
		}
		if !hasManagedRoute(desired.Routes, route) {
			return fmt.Errorf("rota gerenciada inesperada em %s", route.Interface)
		}
	}
	return nil
}
