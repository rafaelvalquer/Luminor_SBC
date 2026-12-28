package main

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"net/http"
	"net/netip"
	"strconv"
	"strings"

	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
)

type revisionSocket struct {
	Transport string     `json:"transport"`
	Address   netip.Addr `json:"address"`
	Port      uint16     `json:"port"`
	Local     *bool      `json:"in_local_inventory"`
	Binding   string     `json:"observed_socket"`
}

type revisionNetwork struct {
	Revision int64            `json:"revision_id"`
	Sockets  []revisionSocket `json:"sockets"`
}

func readNetworkRevision(ctx context.Context, revision int64, tokenPath string) (*revisionNetwork, error) {
	token, err := readAccessToken(tokenPath)
	if err != nil {
		return nil, err
	}
	var draft struct {
		ID       int64  `json:"id"`
		SHA256   string `json:"opensips_sha256"`
		OpenSIPS string `json:"opensips_config"`
	}
	target := managementAPI + "config/versions/" + strconv.FormatInt(revision, 10)
	if status, err := apiRequest(ctx, target, token, http.MethodGet, nil, &draft, 4<<20); err != nil || status != http.StatusOK {
		return nil, errors.New("revisão indisponível ou sessão sem permissão config:read")
	}
	if draft.ID != revision || fmt.Sprintf("%x", sha256.Sum256([]byte(draft.OpenSIPS))) != draft.SHA256 {
		return nil, errors.New("artefato administrativo da revisão inconsistente")
	}
	sockets, err := revisionSockets(draft.OpenSIPS)
	if err != nil {
		return nil, err
	}
	return &revisionNetwork{revision, sockets}, nil
}

// The revision stores the compiler's canonical socket directives as part of its immutable artifact.
func revisionSockets(artifact string) ([]revisionSocket, error) {
	const maxRevisionSockets = 34 // 32 named SIP listeners plus internal SIP and HEP.
	var sockets []revisionSocket
	for line := range strings.SplitSeq(artifact, "\n") {
		value, ok := strings.CutPrefix(strings.TrimSpace(line), "socket=")
		if !ok {
			continue
		}
		transport, endpoint, _ := strings.Cut(value, ":")
		endpoint, announced, alias := strings.Cut(endpoint, " as ")
		address, err := netip.ParseAddrPort(endpoint)
		if err != nil || !validRevisionSocketAddress(address) || len(sockets) >= maxRevisionSockets {
			return nil, errors.New("artefato sem sockets canônicos verificáveis")
		}
		switch transport {
		case "udp", "tcp", "tls":
			if alias {
				advertised, err := netip.ParseAddrPort(announced)
				if err != nil || !validRevisionSocketAddress(advertised) {
					return nil, errors.New("alias anunciado do socket inválido")
				}
			}
		case "hep_udp":
			if alias || address.Port() != 9061 {
				return nil, errors.New("socket HEP da revisão inválido")
			}
		default:
			return nil, errors.New("transporte do socket da revisão desconhecido")
		}
		sockets = append(sockets, revisionSocket{Transport: transport, Address: address.Addr().Unmap(), Port: address.Port()})
	}
	if len(sockets) == 0 {
		return nil, errors.New("artefato sem sockets canônicos verificáveis")
	}
	return sockets, nil
}

func validRevisionSocketAddress(endpoint netip.AddrPort) bool {
	ip := endpoint.Addr().Unmap()
	return endpoint.Port() >= 1024 && ip.Zone() == "" && ip.IsValid() && !ip.IsUnspecified() && !ip.IsMulticast()
}

func compareRevisionSockets(expected []revisionSocket, inventory *network.Inventory, listeners []listener) []revisionSocket {
	addresses := localInterfaceAddresses(inventory)
	for i := range expected {
		row := &expected[i]
		if addresses != nil {
			present := addresses[row.Address]
			row.Local = &present
		}
		row.Binding = "unknown"
		if listeners != nil {
			row.Binding = compareListener(*row, listeners)
		}
	}
	return expected
}

func compareListener(expected revisionSocket, listeners []listener) string {
	protocol := expected.Transport
	switch protocol {
	case "tls":
		protocol = "tcp"
	case "hep_udp":
		protocol = "udp"
	}
	result := "absent"
	for _, item := range listeners {
		if item.Port != expected.Port || item.Transport != protocol {
			continue
		}
		actual, err := netip.ParseAddr(item.Address)
		if err == nil && actual.Unmap().WithZone("") == expected.Address {
			return "exact"
		}
		if item.Address == "*" || err == nil && actual.IsUnspecified() && actual.BitLen() == expected.Address.BitLen() {
			result = "wildcard_observed"
		}
	}
	return result
}

func localInterfaceAddresses(inventory *network.Inventory) map[netip.Addr]bool {
	if inventory == nil {
		return nil
	}
	addresses := make(map[netip.Addr]bool)
	for _, link := range inventory.Interfaces {
		for _, item := range link.Addresses {
			if ip, err := netip.ParseAddr(item.Address); err == nil {
				addresses[ip.Unmap().WithZone("")] = true
			}
		}
	}
	return addresses
}
