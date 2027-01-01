package networkconfig

import (
	"fmt"
	"net/netip"
	"slices"
)

// BaseConfiguration describes deltas on an explicitly qualified external link.
// Replaces and RemovedDefaults retain the original identities for recovery.
type BaseConfiguration struct {
	Addresses       []BaseAddress `json:"addresses"`
	Defaults        []Route       `json:"defaults"`
	RemovedDefaults []Route       `json:"removed_defaults"`
}

type BaseAddress struct {
	Interface         string `json:"interface"`
	Address           string `json:"address"`
	Replaces          string `json:"replaces,omitempty"`
	OriginalBroadcast string `json:"original_broadcast,omitempty"`
}

func CanonicalBase(input *BaseConfiguration) (*BaseConfiguration, error) {
	if input == nil || len(input.Addresses)+len(input.Defaults)+len(input.RemovedDefaults) == 0 {
		return nil, nil
	}
	if len(input.Addresses) > maxAddresses || len(input.Defaults) > 8 || len(input.RemovedDefaults) > 8 {
		return nil, fmt.Errorf("excesso de alterações na configuração de base")
	}
	out := &BaseConfiguration{Addresses: []BaseAddress{}, Defaults: []Route{}, RemovedDefaults: []Route{}}
	occupied := make(map[netip.Addr]bool)
	anchors := make(map[netip.Addr]bool)
	for _, entry := range input.Addresses {
		if !interfaceName.MatchString(entry.Interface) {
			return nil, fmt.Errorf("interface de base inválida")
		}
		target, err := interfacePrefix(entry.Address)
		if err != nil || occupied[target.Addr()] {
			return nil, fmt.Errorf("endereço de base inválido ou duplicado em %s", entry.Interface)
		}
		occupied[target.Addr()] = true
		entry.Address = target.String()
		if entry.Replaces != "" {
			original, err := interfacePrefix(entry.Replaces)
			if err != nil || original.Addr().BitLen() != target.Addr().BitLen() || anchors[original.Addr()] || original == target {
				return nil, fmt.Errorf("endereço original incompatível em %s", entry.Interface)
			}
			anchors[original.Addr()] = true
			entry.Replaces = original.String()
		}
		if entry.OriginalBroadcast != "" {
			broadcast, err := netip.ParseAddr(entry.OriginalBroadcast)
			if err != nil || !broadcast.Is4() || entry.Replaces == "" || !netip.MustParsePrefix(entry.Replaces).Addr().Is4() {
				return nil, fmt.Errorf("broadcast original inválido")
			}
			entry.OriginalBroadcast = broadcast.String()
		}
		out.Addresses = append(out.Addresses, entry)
	}
	for _, entry := range out.Addresses {
		if entry.Replaces == "" {
			continue
		}
		target := netip.MustParsePrefix(entry.Address)
		original := netip.MustParsePrefix(entry.Replaces)
		if anchors[target.Addr()] && target.Addr() != original.Addr() {
			return nil, fmt.Errorf("um endereço proposto substitui o endereço original de outra entrada")
		}
	}
	slices.SortFunc(out.Addresses, func(a, b BaseAddress) int { return compareText(a.Interface+" "+a.Address, b.Interface+" "+b.Address) })
	for _, group := range []struct {
		source   []Route
		dest     *[]Route
		removing bool
	}{
		{input.Defaults, &out.Defaults, false}, {input.RemovedDefaults, &out.RemovedDefaults, true},
	} {
		seen := make(map[Route]bool)
		metrics := make(map[string]bool)
		for _, entry := range group.source {
			prefix, err := netip.ParsePrefix(entry.Destination)
			hop, hopErr := netip.ParseAddr(entry.Gateway)
			if !interfaceName.MatchString(entry.Interface) || err != nil || prefix != prefix.Masked() || prefix.Bits() != 0 ||
				hopErr != nil || hop.Is4In6() || hop.IsUnspecified() || hop.IsLoopback() || hop.IsMulticast() || hop.Zone() != "" ||
				hop.BitLen() != prefix.Addr().BitLen() || (!group.removing && entry.Metric == 0) {
				return nil, fmt.Errorf("rota padrão de base inválida em %s", entry.Interface)
			}
			entry.Destination, entry.Gateway = prefix.String(), hop.String()
			if seen[entry] {
				return nil, fmt.Errorf("rota padrão de base duplicada")
			}
			key := fmt.Sprintf("%s %d", entry.Destination, entry.Metric)
			if !group.removing && metrics[key] {
				return nil, fmt.Errorf("duas rotas padrão gerenciadas usam a mesma métrica e família")
			}
			metrics[key] = true
			seen[entry] = true
			*group.dest = append(*group.dest, entry)
		}
		slices.SortFunc(*group.dest, func(a, b Route) int {
			return compareText(fmt.Sprintf("%s %s %s %010d", a.Destination, a.Interface, a.Gateway, a.Metric),
				fmt.Sprintf("%s %s %s %010d", b.Destination, b.Interface, b.Gateway, b.Metric))
		})
	}
	return out, nil
}

func compareText(a, b string) int {
	if a < b {
		return -1
	}
	if a > b {
		return 1
	}
	return 0
}
