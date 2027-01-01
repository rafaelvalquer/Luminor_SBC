package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/netip"
	"os"
	"os/exec"
	"slices"
	"strconv"
	"strings"

	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
	"github.com/rafaelvalquer/Luminor_SBC/internal/networkconfig"
)

const basePolicyPath = "/etc/luminor/sbc/network-base-qualified.json"
const baseRouteProtocol = "241"

type basePolicy struct {
	Interfaces []string `json:"interfaces"`
}

func qualifiedBaseInterfaces(policy *basePolicy) []string {
	if policy == nil {
		return nil
	}
	return policy.Interfaces
}

func qualifiedBase() *basePolicy {
	file, err := os.Stat(basePolicyPath)
	if err != nil || !file.Mode().IsRegular() || file.Mode().Perm() != 0600 {
		return nil
	}
	raw, err := os.ReadFile(basePolicyPath)
	if err != nil || len(raw) > 4096 {
		return nil
	}
	var policy basePolicy
	if json.Unmarshal(raw, &policy) != nil || len(policy.Interfaces) == 0 {
		return nil
	}
	return &policy
}

func baseSettings(value *networkconfig.BaseConfiguration) networkconfig.BaseConfiguration {
	if value == nil {
		return networkconfig.BaseConfiguration{}
	}
	return *value
}

func baseAddress(route network.ObservedInterface, cidr string) bool {
	return slices.ContainsFunc(route.Addresses, func(live network.Address) bool {
		return fmt.Sprintf("%s/%d", live.Address, live.PrefixLength) == cidr
	})
}

func baseLink(inventory network.ObservedInventory, name string) network.ObservedInterface {
	for _, link := range inventory.Interfaces {
		if link.Name == name {
			return link
		}
	}
	return network.ObservedInterface{}
}

func sameBaseRoute(live network.ObservedRoute, desired networkconfig.Route, protocol string) bool {
	return !live.Multipath && !live.Advanced && (live.Table == "main" || live.Table == "254") && (live.Type == "" || live.Type == "unicast") &&
		live.Interface == desired.Interface && live.Destination == desired.Destination && live.Gateway == desired.Gateway &&
		live.Metric == desired.Metric && live.Protocol == protocol
}

func hasBaseRoute(inventory network.ObservedInventory, desired networkconfig.Route, protocol string) bool {
	return slices.ContainsFunc(inventory.Routes, func(route network.ObservedRoute) bool { return sameBaseRoute(route, desired, protocol) })
}

func editableBaseLink(policy *basePolicy, inventory network.ObservedInventory, name string) bool {
	link := baseLink(inventory, name)
	return policy != nil && slices.Contains(policy.Interfaces, name) && link.AdministrativeUp &&
		(link.Kind == "physical" || link.Kind == "veth")
}

func promotesSecondary(name string) bool {
	value, err := os.ReadFile("/proc/sys/net/ipv4/conf/" + name + "/promote_secondaries")
	return err == nil && strings.TrimSpace(string(value)) == "1"
}

type liveAddressMetadata struct {
	Local             string   `json:"local"`
	Bits              int      `json:"prefixlen"`
	Secondary         bool     `json:"secondary"`
	Flags             []string `json:"flags"`
	Label             string   `json:"label"`
	Broadcast         string   `json:"broadcast"`
	Scope             string   `json:"scope"`
	Dynamic           bool     `json:"dynamic"`
	Temporary         bool     `json:"temporary"`
	Tentative         bool     `json:"tentative"`
	Deprecated        bool     `json:"deprecated"`
	NoPrefixRoute     bool     `json:"noprefixroute"`
	DadFailed         bool     `json:"dadfailed"`
	ValidLifetime     uint32   `json:"valid_life_time"`
	PreferredLifetime uint32   `json:"preferred_life_time"`
}

func addressMetadata(ctx context.Context, name string, prefix netip.Prefix) (liveAddressMetadata, error) {
	raw, err := exec.CommandContext(ctx, "/usr/sbin/ip", "-j", "address", "show", "dev", name).Output()
	if err != nil {
		return liveAddressMetadata{}, err
	}
	var result []struct {
		Addresses []liveAddressMetadata `json:"addr_info"`
	}
	if err = json.Unmarshal(raw, &result); err != nil {
		return liveAddressMetadata{}, err
	}
	for _, link := range result {
		for _, entry := range link.Addresses {
			if entry.Local == prefix.Addr().String() && entry.Bits == prefix.Bits() {
				return entry, nil
			}
		}
	}
	return liveAddressMetadata{}, fmt.Errorf("IP %s não encontrado em %s", prefix, name)
}

// Capture the original broadcast from the kernel before changing a native IP.
// The draft may carry a copy from GET, but cannot supply rollback metadata.
func captureBaseOrigins(ctx context.Context, target, prior *networkconfig.BaseConfiguration) error {
	if target == nil {
		return nil
	}
	old := baseSettings(prior)
	for i, addr := range target.Addresses {
		target.Addresses[i].OriginalBroadcast = ""
		if addr.Replaces == "" {
			continue
		}
		previous := slices.IndexFunc(old.Addresses, func(entry networkconfig.BaseAddress) bool {
			return entry.Interface == addr.Interface && entry.Replaces == addr.Replaces
		})
		if previous >= 0 {
			target.Addresses[i].OriginalBroadcast = old.Addresses[previous].OriginalBroadcast
			continue
		}
		meta, err := addressMetadata(ctx, addr.Interface, netip.MustParsePrefix(addr.Replaces))
		if err != nil {
			return err
		}
		const permanent = ^uint32(0)
		if (meta.Label != "" && meta.Label != addr.Interface) || meta.Scope != "global" || meta.Dynamic || meta.Temporary ||
			meta.Tentative || meta.Deprecated || meta.NoPrefixRoute || meta.DadFailed ||
			meta.ValidLifetime != permanent || meta.PreferredLifetime != permanent ||
			slices.ContainsFunc(meta.Flags, func(flag string) bool { return flag != "permanent" && flag != "secondary" }) {
			return fmt.Errorf("IP original %s possui atributos nativos que não podem ser restaurados com segurança", addr.Replaces)
		}
		target.Addresses[i].OriginalBroadcast = meta.Broadcast
	}
	return nil
}

func validateDefaultContinuity(prior, target networkconfig.Configuration, inventory network.ObservedInventory) error {
	before, after := map[string]bool{}, map[string]bool{}
	old, proposal := baseSettings(prior.Base), baseSettings(target.Base)
	matches := func(live network.ObservedRoute, entries []networkconfig.Route, proto string) bool {
		return slices.ContainsFunc(entries, func(route networkconfig.Route) bool { return sameBaseRoute(live, route, proto) })
	}
	for _, route := range inventory.Routes {
		if !route.Default() || (route.Table != "main" && route.Table != "254") || (route.Type != "" && route.Type != "unicast") {
			continue
		}
		before[route.Destination] = true
		if !matches(route, prior.Routes, routeProtocol) && !matches(route, old.Defaults, baseRouteProtocol) && !matches(route, proposal.RemovedDefaults, "static") {
			after[route.Destination] = true
		}
	}
	for _, route := range old.RemovedDefaults {
		if !slices.Contains(proposal.RemovedDefaults, route) {
			after[route.Destination] = true
		}
	}
	for _, candidates := range [][]networkconfig.Route{target.Routes, proposal.Defaults} {
		for _, route := range candidates {
			after[route.Destination] = true
		}
	}
	for _, family := range []string{"0.0.0.0/0", "::/0"} {
		if before[family] && !after[family] {
			return fmt.Errorf("inclua uma rota padrão substituta para %s no mesmo rascunho", family)
		}
	}
	return nil
}

func validateBase(policy *basePolicy, target, prior *networkconfig.BaseConfiguration, observed network.ObservedInventory) error {
	if target == nil && prior == nil {
		return nil
	}
	if policy == nil {
		return errors.New("Endereços e gateways principais protegidos. O acesso de gestão deste nó ainda não foi qualificado.")
	}
	want, old := baseSettings(target), baseSettings(prior)
	replacements := 0
	for _, addr := range want.Addresses {
		link := baseLink(observed, addr.Interface)
		if !editableBaseLink(policy, observed, addr.Interface) {
			return fmt.Errorf("interface de base protegida: %s", addr.Interface)
		}
		if addr.Replaces != "" {
			wasOwned := slices.ContainsFunc(old.Addresses, func(item networkconfig.BaseAddress) bool {
				return item.Interface == addr.Interface && item.Replaces == addr.Replaces
			})
			if !baseAddress(link, addr.Replaces) && !wasOwned {
				return fmt.Errorf("endereço original não identificado em %s", addr.Interface)
			}
			if !slices.Contains(old.Addresses, addr) && netip.MustParsePrefix(addr.Address).Addr() != netip.MustParsePrefix(addr.Replaces).Addr() {
				replacements++
			}
			next, previous := netip.MustParsePrefix(addr.Address), netip.MustParsePrefix(addr.Replaces)
			if next.Addr().Is4() && next.Addr() != previous.Addr() && next.Masked() == previous.Masked() && !promotesSecondary(addr.Interface) {
				return fmt.Errorf("o Linux em %s não preserva o IPv4 secundário ao trocar o principal no mesmo prefixo", addr.Interface)
			}
		}
		for _, live := range observed.Interfaces {
			for _, existing := range live.Addresses {
				if existing.Address != netip.MustParsePrefix(addr.Address).Addr().String() {
					continue
				}
				if live.Name == addr.Interface && (slices.Contains(old.Addresses, addr) || (addr.Replaces != "" && existing.Address == netip.MustParsePrefix(addr.Replaces).Addr().String())) {
					continue
				}
				if live.Name == addr.Interface && slices.ContainsFunc(old.Addresses, func(item networkconfig.BaseAddress) bool {
					return item.Interface == addr.Interface && netip.MustParsePrefix(item.Address).Addr().String() == existing.Address
				}) {
					continue
				}
				return fmt.Errorf("IP %s já atribuído à interface %s", existing.Address, live.Name)
			}
		}
	}
	if replacements > 1 {
		return errors.New("substitua apenas um endereço de gestão por operação")
	}
	for _, route := range want.Defaults {
		if !editableBaseLink(policy, observed, route.Interface) {
			return fmt.Errorf("interface de gateway protegida: %s", route.Interface)
		}
		ip := netip.MustParseAddr(route.Gateway)
		reachable := false
		for _, entry := range baseLink(observed, route.Interface).Addresses {
			prefix, err := netip.ParsePrefix(fmt.Sprintf("%s/%d", entry.Address, entry.PrefixLength))
			if err != nil {
				continue
			}
			retired := slices.ContainsFunc(want.Addresses, func(addr networkconfig.BaseAddress) bool {
				return addr.Interface == route.Interface && addr.Replaces == prefix.String()
			}) ||
				slices.ContainsFunc(old.Addresses, func(addr networkconfig.BaseAddress) bool {
					return addr.Interface == route.Interface && addr.Address == prefix.String() && !slices.Contains(want.Addresses, addr)
				})
			if !retired && prefix.Addr() != ip && prefix.Contains(ip) {
				reachable = true
			}
		}
		reachable = reachable || slices.ContainsFunc(want.Addresses, func(addr networkconfig.BaseAddress) bool {
			prefix := netip.MustParsePrefix(addr.Address)
			return addr.Interface == route.Interface && prefix.Addr() != ip && prefix.Contains(ip)
		})
		if !reachable {
			return fmt.Errorf("gateway %s não está em um prefixo válido da interface %s", route.Gateway, route.Interface)
		}
		for _, live := range observed.Routes {
			if live.Destination != route.Destination || live.Metric != route.Metric || (live.Table != "main" && live.Table != "254") {
				continue
			}
			managed := slices.ContainsFunc(old.Defaults, func(entry networkconfig.Route) bool { return sameBaseRoute(live, entry, baseRouteProtocol) })
			if !managed {
				return fmt.Errorf("a métrica %d colide com uma rota padrão em uso", route.Metric)
			}
		}
	}
	for _, route := range want.RemovedDefaults {
		if !editableBaseLink(policy, observed, route.Interface) ||
			(!slices.Contains(old.RemovedDefaults, route) && !hasBaseRoute(observed, route, "static")) {
			return fmt.Errorf("rota padrão externa não qualificada na interface %s", route.Interface)
		}
		if !slices.ContainsFunc(want.Defaults, func(replacement networkconfig.Route) bool { return replacement.Destination == route.Destination }) {
			return errors.New("inclua uma rota padrão substituta da mesma família no rascunho")
		}
	}
	for _, addr := range want.Addresses {
		if addr.Replaces == "" {
			continue
		}
		original := netip.MustParsePrefix(addr.Replaces)
		next := netip.MustParsePrefix(addr.Address)
		for _, route := range observed.Routes {
			if !route.Default() || route.Interface != addr.Interface || route.Gateway == "" {
				continue
			}
			hop, err := netip.ParseAddr(route.Gateway)
			if err != nil || !original.Contains(hop) || next.Contains(hop) {
				continue
			}
			if !slices.ContainsFunc(want.RemovedDefaults, func(entry networkconfig.Route) bool { return sameBaseRoute(route, entry, "static") }) &&
				!slices.ContainsFunc(old.Defaults, func(entry networkconfig.Route) bool {
					return sameBaseRoute(route, entry, baseRouteProtocol) && !slices.Contains(want.Defaults, entry)
				}) {
				return fmt.Errorf("o gateway %s fica fora do novo prefixo. Inclua a substituição no rascunho", route.Gateway)
			}
		}
	}
	return nil
}

func verifyBase(ctx context.Context, target *networkconfig.BaseConfiguration) error {
	if target == nil {
		return nil
	}
	live, err := network.Observe(ctx)
	if err != nil {
		return err
	}
	for _, entry := range target.Addresses {
		link := baseLink(live, entry.Interface)
		if !baseAddress(link, entry.Address) || (entry.Replaces != "" && baseAddress(link, entry.Replaces)) {
			return fmt.Errorf("endereços de base divergentes em %s", entry.Interface)
		}
		if netip.MustParsePrefix(entry.Address).Addr().Is6() {
			if err := readyAddress(ctx, networkconfig.Interface{Name: entry.Interface, Addresses: []string{entry.Address}}); err != nil {
				return err
			}
		}
	}
	for _, entry := range target.Defaults {
		if !hasBaseRoute(live, entry, baseRouteProtocol) {
			return fmt.Errorf("rota padrão gerenciada ausente em %s", entry.Interface)
		}
	}
	for _, entry := range target.RemovedDefaults {
		if hasBaseRoute(live, entry, "static") {
			return fmt.Errorf("rota padrão externa continua ativa em %s", entry.Interface)
		}
	}
	return nil
}

func reconcileBase(ctx context.Context, target, prior *networkconfig.BaseConfiguration) error {
	if target == nil && prior == nil {
		return nil
	}
	want, old := baseSettings(target), baseSettings(prior)
	setAddress := func(action, name, cidr, broadcast string) error {
		current, observeErr := network.Observe(ctx)
		if observeErr != nil {
			return observeErr
		}
		link := baseLink(current, name)
		seen := baseAddress(link, cidr)
		if (action == "add" && seen) || (action == "del" && !seen) {
			return nil
		}
		if prefix := netip.MustParsePrefix(cidr); action == "del" && prefix.Addr().Is4() {
			other := slices.ContainsFunc(link.Addresses, func(address network.Address) bool {
				ip, parseErr := netip.ParseAddr(address.Address)
				return parseErr == nil && ip != prefix.Addr() && prefix.Contains(ip) && address.PrefixLength == prefix.Bits()
			})
			if other && !promotesSecondary(name) {
				meta, err := addressMetadata(ctx, name, prefix)
				if err != nil {
					return err
				}
				if !meta.Secondary && !slices.Contains(meta.Flags, "secondary") {
					return fmt.Errorf("a interface %s pode remover IPs secundários junto do principal", name)
				}
			}
		}
		args := []string{"address", action, cidr, "dev", name}
		if broadcast != "" && action == "add" {
			args = append(args, "broadcast", broadcast)
		}
		return runIP(ctx, args...)
	}
	for _, addr := range want.Addresses {
		if err := setAddress("add", addr.Interface, addr.Address, ""); err != nil {
			return err
		}
	}
	for _, addr := range old.Addresses {
		if addr.Replaces == "" || slices.ContainsFunc(want.Addresses, func(entry networkconfig.BaseAddress) bool {
			return entry.Interface == addr.Interface && entry.Replaces == addr.Replaces
		}) {
			continue
		}
		if err := setAddress("add", addr.Interface, addr.Replaces, addr.OriginalBroadcast); err != nil {
			return err
		}
	}
	for _, addr := range want.Addresses {
		if netip.MustParsePrefix(addr.Address).Addr().Is6() {
			if err := readyAddress(ctx, networkconfig.Interface{Name: addr.Interface, Addresses: []string{addr.Address}}); err != nil {
				return err
			}
		}
	}
	changeRoute := func(action string, route networkconfig.Route, protocol string) error {
		current, observeErr := network.Observe(ctx)
		if observeErr != nil {
			return observeErr
		}
		found := hasBaseRoute(current, route, protocol)
		if (action == "add" && found) || (action == "del" && !found) {
			return nil
		}
		if action == "add" && protocol == baseRouteProtocol && slices.ContainsFunc(old.Defaults, func(previous networkconfig.Route) bool {
			return previous.Destination == route.Destination && previous.Metric == route.Metric && hasBaseRoute(current, previous, protocol)
		}) {
			action = "replace"
		}
		family := "-4"
		if route.Destination == "::/0" {
			family = "-6"
		}
		return runIP(ctx, family, "route", action, route.Destination, "via", route.Gateway, "dev", route.Interface,
			"metric", strconv.FormatUint(uint64(route.Metric), 10), "table", "main", "proto", protocol)
	}
	for _, route := range old.RemovedDefaults {
		if !slices.Contains(want.RemovedDefaults, route) {
			if err := changeRoute("add", route, "static"); err != nil {
				return err
			}
		}
	}
	for _, route := range want.Defaults {
		// Same-priority changes require an unambiguous replacement. Keep the
		// prior route until after the replacement is known to exist.
		if err := changeRoute("add", route, baseRouteProtocol); err != nil {
			return err
		}
	}
	for _, route := range want.RemovedDefaults {
		if err := changeRoute("del", route, "static"); err != nil {
			return err
		}
	}
	for _, route := range old.Defaults {
		if !slices.Contains(want.Defaults, route) {
			if err := changeRoute("del", route, baseRouteProtocol); err != nil {
				return err
			}
		}
	}
	for _, addr := range want.Addresses {
		if addr.Replaces != "" {
			if err := setAddress("del", addr.Interface, addr.Replaces, ""); err != nil {
				return err
			}
		}
	}
	for _, addr := range old.Addresses {
		if !slices.ContainsFunc(want.Addresses, func(entry networkconfig.BaseAddress) bool {
			return entry.Interface == addr.Interface && entry.Address == addr.Address
		}) {
			if err := setAddress("del", addr.Interface, addr.Address, ""); err != nil {
				return err
			}
		}
	}
	if err := verifyBase(ctx, target); err != nil {
		return err
	}
	final, err := network.Observe(ctx)
	if err != nil {
		return err
	}
	for _, oldAddress := range old.Addresses {
		link := baseLink(final, oldAddress.Interface)
		if !slices.ContainsFunc(want.Addresses, func(entry networkconfig.BaseAddress) bool {
			return entry.Interface == oldAddress.Interface && entry.Address == oldAddress.Address
		}) && baseAddress(link, oldAddress.Address) {
			return fmt.Errorf("endereço anterior %s ainda está presente", oldAddress.Address)
		}
		if oldAddress.Replaces != "" && !slices.ContainsFunc(want.Addresses, func(entry networkconfig.BaseAddress) bool {
			return entry.Interface == oldAddress.Interface && entry.Replaces == oldAddress.Replaces
		}) {
			meta, err := addressMetadata(ctx, oldAddress.Interface, netip.MustParsePrefix(oldAddress.Replaces))
			if err != nil || meta.Broadcast != oldAddress.OriginalBroadcast {
				return fmt.Errorf("endereço de base %s não foi restaurado", oldAddress.Replaces)
			}
		}
	}
	for _, entry := range old.Defaults {
		if !slices.Contains(want.Defaults, entry) && hasBaseRoute(final, entry, baseRouteProtocol) {
			return fmt.Errorf("rota padrão gerenciada anterior ainda está presente")
		}
	}
	for _, entry := range old.RemovedDefaults {
		if !slices.Contains(want.RemovedDefaults, entry) && !hasBaseRoute(final, entry, "static") {
			return fmt.Errorf("rota padrão de base não foi restaurada")
		}
	}
	return nil
}

func projectBaseInventory(inventory network.ObservedInventory, target, prior *networkconfig.BaseConfiguration) network.ObservedInventory {
	if target == nil && prior == nil {
		return inventory
	}
	dest := inventory
	dest.Interfaces = slices.Clone(inventory.Interfaces)
	want, old := baseSettings(target), baseSettings(prior)
	for i, link := range dest.Interfaces {
		addresses := make(map[string]network.Address, len(link.Addresses))
		for _, addr := range link.Addresses {
			addresses[fmt.Sprintf("%s/%d", addr.Address, addr.PrefixLength)] = addr
		}
		for _, entry := range old.Addresses {
			if entry.Interface != link.Name {
				continue
			}
			delete(addresses, entry.Address)
			if entry.Replaces != "" {
				addresses[entry.Replaces] = observedAddress(entry.Replaces)
			}
		}
		for _, entry := range want.Addresses {
			if entry.Interface != link.Name {
				continue
			}
			delete(addresses, entry.Replaces)
			addresses[entry.Address] = observedAddress(entry.Address)
		}
		dest.Interfaces[i].Addresses = make([]network.Address, 0, len(addresses))
		for _, addr := range addresses {
			dest.Interfaces[i].Addresses = append(dest.Interfaces[i].Addresses, addr)
		}
	}
	return dest
}

func observedAddress(cidr string) network.Address {
	prefix := netip.MustParsePrefix(cidr)
	family := "ipv4"
	if prefix.Addr().Is6() {
		family = "ipv6"
	}
	return network.Address{Family: family, Address: prefix.Addr().String(), PrefixLength: prefix.Bits()}
}

func confirmationAddress(target, prior *networkconfig.BaseConfiguration) string {
	want, old := baseSettings(target), baseSettings(prior)
	for _, addr := range want.Addresses {
		if addr.Replaces != "" && !slices.Contains(old.Addresses, addr) && netip.MustParsePrefix(addr.Replaces).Addr() != netip.MustParsePrefix(addr.Address).Addr() {
			return netip.MustParsePrefix(addr.Address).Addr().String()
		}
	}
	// Removing a previously confirmed replacement restores its original IP.
	for _, addr := range old.Addresses {
		if addr.Replaces != "" && !slices.ContainsFunc(want.Addresses, func(entry networkconfig.BaseAddress) bool {
			return entry.Interface == addr.Interface && entry.Replaces == addr.Replaces
		}) && netip.MustParsePrefix(addr.Replaces).Addr() != netip.MustParsePrefix(addr.Address).Addr() {
			return netip.MustParsePrefix(addr.Replaces).Addr().String()
		}
	}
	return ""
}

func confirmationURL(address string) string {
	if address == "" {
		return ""
	}
	return "https://" + net.JoinHostPort(address, "8080") + "/#/network"
}
