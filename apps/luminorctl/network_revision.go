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

func compareNetworkRevision(ctx context.Context, report localNetwork, revision int64, tokenPath string) (*revisionNetwork, error) {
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
	return &revisionNetwork{revision, compareRevisionSockets(sockets, report.Interfaces, report.Listeners)}, nil
}

// The revision stores the compiler's canonical socket directives as part of its immutable artifact.
func revisionSockets(artifact string) ([]revisionSocket, error) {
	var sockets []revisionSocket
	for line := range strings.SplitSeq(artifact, "\n") {
		value, ok := strings.CutPrefix(strings.TrimSpace(line), "socket=")
		if !ok {
			continue
		}
		transport, endpoint, _ := strings.Cut(value, ":")
		address, err := netip.ParseAddrPort(endpoint)
		if err != nil || address.Addr().Zone() != "" || address.Addr().IsUnspecified() || len(sockets) >= 16 {
			return nil, errors.New("artefato sem sockets canônicos verificáveis")
		}
		port := address.Port()
		known := transport == "udp" && (port == 5060 || port == 15060) ||
			transport == "tcp" && port == 5060 ||
			transport == "tls" && port == 5061 ||
			transport == "hep_udp" && port == 9061
		if !known {
			return nil, errors.New("socket da revisão fora do inventário de portas conhecido")
		}
		sockets = append(sockets, revisionSocket{Transport: transport, Address: address.Addr().Unmap(), Port: address.Port()})
	}
	if len(sockets) == 0 {
		return nil, errors.New("artefato sem sockets canônicos verificáveis")
	}
	return sockets, nil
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
