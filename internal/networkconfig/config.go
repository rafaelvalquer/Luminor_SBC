// Package networkconfig describes only network objects owned by Luminor.
package networkconfig

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/netip"
	"regexp"
	"slices"
	"strings"
	"time"
)

const (
	KindDummy = "dummy"
	KindVLAN  = "vlan"

	StatusApplying             = "applying"
	StatusAwaitingConfirmation = "awaiting_confirmation"
	StatusConfirmed            = "confirmed"
	StatusRollingBack          = "rolling_back"
	StatusRolledBack           = "rolled_back"
	StatusFailed               = "failed"
	StatusUnknown              = "unknown"

	maxInterfaces = 32
	maxAddresses  = 16 // Per interface.
	maxRoutes     = 128
)

type Configuration struct {
	Interfaces []Interface        `json:"interfaces"`
	Routes     []Route            `json:"routes"`
	Base       *BaseConfiguration `json:"base,omitempty"`
	DNS        *DNSConfiguration  `json:"dns,omitempty"`
}

type Interface struct {
	Name      string   `json:"name"`
	Kind      string   `json:"kind"`
	Parent    string   `json:"parent,omitempty"`
	VLANID    int      `json:"vlan_id,omitempty"`
	Up        bool     `json:"up"`
	Addresses []string `json:"addresses"`
}

type Route struct {
	Destination string `json:"destination"`
	Interface   string `json:"interface"`
	Gateway     string `json:"gateway,omitempty"`
	Metric      uint32 `json:"metric"`
}

type Request struct {
	Revision      string        `json:"revision"`
	Configuration Configuration `json:"configuration"`
}

type ConfirmRequest struct {
	ID string `json:"id"`
}

type Operation struct {
	ID              string     `json:"id"`
	Status          string     `json:"status"`
	Deadline        *time.Time `json:"deadline,omitempty"`
	Error           string     `json:"error,omitempty"`
	ConfirmationURL string     `json:"confirmation_url,omitempty"`
}

var (
	interfaceName    = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]{0,14}$`)
	reservedNetworks = []netip.Prefix{
		netip.MustParsePrefix("0.0.0.0/8"),
		netip.MustParsePrefix("127.0.0.0/8"),
		netip.MustParsePrefix("169.254.0.0/16"),
		netip.MustParsePrefix("224.0.0.0/4"),
		netip.MustParsePrefix("240.0.0.0/4"),
		netip.MustParsePrefix("::/128"),
		netip.MustParsePrefix("::1/128"),
		netip.MustParsePrefix("::ffff:0:0/96"),
		netip.MustParsePrefix("fe80::/10"),
		netip.MustParsePrefix("ff00::/8"),
	}
)

type ownedPrefix struct {
	prefix netip.Prefix
	owner  string
}

// Normalize validates input and creates a canonical, independent copy. The
// executor must still verify Linux link ownership, route conflicts and management
// connectivity against a fresh inventory before changing the system.
func Normalize(configuration Configuration) (Configuration, error) {
	if len(configuration.Interfaces) > maxInterfaces || len(configuration.Routes) > maxRoutes {
		return Configuration{}, fmt.Errorf("limite de %d interfaces e %d rotas por configuração", maxInterfaces, maxRoutes)
	}
	base, err := CanonicalBase(configuration.Base)
	if err != nil {
		return Configuration{}, err
	}
	dns, err := canonicalDNS(configuration.DNS)
	if err != nil {
		return Configuration{}, err
	}
	normalized := Configuration{
		Interfaces: make([]Interface, 0, len(configuration.Interfaces)),
		Routes:     make([]Route, 0, len(configuration.Routes)),
		Base:       base,
		DNS:        dns,
	}
	interfaces := make(map[string]Interface, len(configuration.Interfaces))
	vlans := make(map[struct {
		parent string
		id     int
	}]struct{})
	addresses := make(map[netip.Addr]string)
	var prefixes []ownedPrefix
	for _, link := range configuration.Interfaces {
		if !interfaceName.MatchString(link.Name) || !strings.HasPrefix(link.Name, "lum-") || len(link.Name) == len("lum-") {
			return Configuration{}, fmt.Errorf("interface %q: use o prefixo lum- e até 15 caracteres ASCII", link.Name)
		}
		if _, duplicate := interfaces[link.Name]; duplicate {
			return Configuration{}, fmt.Errorf("interface duplicada: %s", link.Name)
		}
		switch link.Kind {
		case KindDummy:
			if link.Parent != "" || link.VLANID != 0 {
				return Configuration{}, fmt.Errorf("interface %s: tipo dummy não possui pai ou identificador VLAN", link.Name)
			}
		case KindVLAN:
			if link.VLANID < 1 || link.VLANID > 4094 {
				return Configuration{}, fmt.Errorf("interface %s: o identificador VLAN deve estar entre 1 e 4094", link.Name)
			}
			if !interfaceName.MatchString(link.Parent) || link.Parent == "lo" || strings.HasPrefix(link.Parent, "lum-") {
				return Configuration{}, fmt.Errorf("interface %s: selecione uma interface pai física", link.Name)
			}
			key := struct {
				parent string
				id     int
			}{link.Parent, link.VLANID}
			if _, duplicate := vlans[key]; duplicate {
				return Configuration{}, fmt.Errorf("VLAN %d duplicada na interface %s", link.VLANID, link.Parent)
			}
			vlans[key] = struct{}{}
		default:
			return Configuration{}, fmt.Errorf("interface %s: tipo %q não suportado", link.Name, link.Kind)
		}
		if len(link.Addresses) > maxAddresses {
			return Configuration{}, fmt.Errorf("interface %s: máximo de %d endereços", link.Name, maxAddresses)
		}
		output := make([]string, 0, len(link.Addresses))
		for _, raw := range link.Addresses {
			prefix, err := interfacePrefix(raw)
			if err != nil {
				return Configuration{}, fmt.Errorf("interface %s: %w", link.Name, err)
			}
			if owner, duplicate := addresses[prefix.Addr()]; duplicate {
				return Configuration{}, fmt.Errorf("endereço %s duplicado nas interfaces %s e %s", prefix.Addr(), owner, link.Name)
			}
			for _, existing := range prefixes {
				if existing.owner != link.Name && existing.prefix.Overlaps(prefix) {
					return Configuration{}, fmt.Errorf("redes sobrepostas nas interfaces %s e %s", existing.owner, link.Name)
				}
			}
			addresses[prefix.Addr()] = link.Name
			prefixes = append(prefixes, ownedPrefix{prefix: prefix, owner: link.Name})
			output = append(output, prefix.String())
		}
		slices.Sort(output)
		link.Addresses = output
		interfaces[link.Name] = link
		normalized.Interfaces = append(normalized.Interfaces, link)
	}

	type routeKey struct {
		destination string
		metric      uint32
	}
	routes := make(map[routeKey]struct{}, len(configuration.Routes))
	for _, route := range configuration.Routes {
		canonical, err := normalizeRoute(route, interfaces, addresses)
		if err != nil {
			return Configuration{}, err
		}
		key := routeKey{canonical.Destination, canonical.Metric}
		if _, duplicate := routes[key]; duplicate {
			return Configuration{}, fmt.Errorf("rota %s com métrica %d duplicada", key.destination, key.metric)
		}
		routes[key] = struct{}{}
		normalized.Routes = append(normalized.Routes, canonical)
	}
	slices.SortFunc(normalized.Interfaces, func(a, b Interface) int {
		return strings.Compare(a.Name, b.Name)
	})
	slices.SortFunc(normalized.Routes, func(a, b Route) int {
		if a.Destination != b.Destination {
			return strings.Compare(a.Destination, b.Destination)
		}
		if a.Metric < b.Metric {
			return -1
		}
		if a.Metric > b.Metric {
			return 1
		}
		return 0
	})
	return normalized, nil
}

func interfacePrefix(raw string) (netip.Prefix, error) {
	prefix, err := netip.ParsePrefix(raw)
	if err != nil || prefix.Bits() == 0 || restricted(prefix) || !validHost(prefix, prefix.Addr()) {
		return netip.Prefix{}, fmt.Errorf("endereço CIDR inválido ou reservado: %q", raw)
	}
	return prefix, nil
}

func normalizeRoute(route Route, interfaces map[string]Interface, addresses map[netip.Addr]string) (Route, error) {
	destination, err := netip.ParsePrefix(route.Destination)
	if err != nil || destination != destination.Masked() || destination.Addr().Is4In6() ||
		(destination.Bits() != 0 && restricted(destination)) {
		return Route{}, fmt.Errorf("destino CIDR inválido ou reservado: %q", route.Destination)
	}
	link, found := interfaces[route.Interface]
	if !interfaceName.MatchString(route.Interface) || route.Interface == "lo" {
		return Route{}, fmt.Errorf("rota %s: interface de saída inválida", destination)
	}
	if found && !link.Up {
		return Route{}, fmt.Errorf("rota %s: interface de saída precisa estar habilitada", destination)
	}
	if !found && destination.Bits() == 0 {
		return Route{}, fmt.Errorf("rota padrão %s exige uma interface de saída gerenciada", destination)
	}
	if route.Metric == 0 {
		return Route{}, fmt.Errorf("rota %s: informe uma métrica maior que zero", destination)
	}
	if route.Gateway == "" {
		if destination.Bits() == 0 {
			return Route{}, fmt.Errorf("rota padrão %s exige um gateway", destination)
		}
	} else {
		gateway, err := netip.ParseAddr(route.Gateway)
		if err != nil || gateway.Zone() != "" || gateway.BitLen() != destination.Addr().BitLen() ||
			restricted(netip.PrefixFrom(gateway, gateway.BitLen())) || addresses[gateway] != "" {
			return Route{}, fmt.Errorf("rota %s: gateway inválido, reservado ou configurado localmente", destination)
		}
		if found && !slices.ContainsFunc(link.Addresses, func(cidr string) bool {
			prefix, _ := netip.ParsePrefix(cidr)
			return GatewayInSubnet(prefix, gateway)
		}) {
			return Route{}, fmt.Errorf("rota %s: gateway %s fora das redes da interface %s", destination, gateway, link.Name)
		}
		route.Gateway = gateway.String()
	}
	route.Destination = destination.String()
	return route, nil
}

func restricted(prefix netip.Prefix) bool {
	return slices.ContainsFunc(reservedNetworks, prefix.Overlaps)
}

// GatewayInSubnet checks whether a next hop is a host in an on-link prefix.
func GatewayInSubnet(prefix netip.Prefix, gateway netip.Addr) bool {
	return prefix.IsValid() && prefix.Bits() > 0 && prefix.Contains(gateway) && validHost(prefix, gateway)
}

func validHost(prefix netip.Prefix, address netip.Addr) bool {
	if !address.Is4() || prefix.Bits() >= 31 {
		return true
	}
	network := prefix.Masked().Addr().As4()
	host := address.As4()
	if network == host {
		return false
	}
	for bit := prefix.Bits(); bit < 32; bit++ {
		network[bit/8] |= 0x80 >> (bit % 8)
	}
	return network != host
}

// Revision hashes a normalized snapshot for optimistic concurrency. Normalize
// must run first, so list order and textual IPv6 notation cannot change a revision.
func Revision(configuration Configuration) string {
	data, _ := json.Marshal(configuration)
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}
