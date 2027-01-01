package networkconfig

import (
	"fmt"
	"net/netip"
	"strings"
)

const (
	DNSAutomatic = "automatic"
	DNSManual    = "manual"

	// The libc resolver reads at most three nameserver entries.
	maxDNSServers = 3
)

type DNSConfiguration struct {
	Mode    string   `json:"mode"`
	Servers []string `json:"servers"`
}

type DNSStatus struct {
	Writable bool     `json:"writable"`
	Reason   string   `json:"reason,omitempty"`
	Servers  []string `json:"servers"`
}

func canonicalDNS(input *DNSConfiguration) (*DNSConfiguration, error) {
	if input == nil {
		return nil, nil
	}
	if input.Mode == DNSAutomatic && len(input.Servers) == 0 {
		return &DNSConfiguration{Mode: DNSAutomatic, Servers: []string{}}, nil
	}
	if input.Mode != DNSManual || len(input.Servers) < 1 || len(input.Servers) > maxDNSServers {
		return nil, fmt.Errorf("DNS: use o modo automático sem servidores ou informe de 1 a %d servidores no modo manual", maxDNSServers)
	}

	servers := make([]string, 0, len(input.Servers))
	seen := make(map[netip.Addr]struct{}, len(input.Servers))
	for _, value := range input.Servers {
		ip, err := netip.ParseAddr(strings.TrimSpace(value))
		if err != nil || ip.Is4In6() || ip.Zone() != "" || !ip.IsGlobalUnicast() || ip == netip.MustParseAddr("255.255.255.255") {
			return nil, fmt.Errorf("DNS: servidor inválido: %q", value)
		}
		if _, duplicate := seen[ip]; duplicate {
			return nil, fmt.Errorf("DNS: servidor duplicado: %s", ip)
		}
		seen[ip] = struct{}{}
		servers = append(servers, ip.String())
	}
	return &DNSConfiguration{Mode: DNSManual, Servers: servers}, nil
}
