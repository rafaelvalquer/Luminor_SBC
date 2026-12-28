package network

import (
	"cmp"
	"fmt"
	"net"
	"net/netip"
	"slices"
	"strings"
)

type Address struct {
	Family       string `json:"family"`
	Address      string `json:"address"`
	PrefixLength int    `json:"prefix_length"`
}

type VLAN struct {
	ID     uint16 `json:"id"`
	Parent string `json:"parent,omitempty"`
}

type Interface struct {
	Index           int       `json:"index"`
	Name            string    `json:"name"`
	MTU             int       `json:"mtu"`
	HardwareAddress string    `json:"hardware_address"`
	Flags           []string  `json:"flags"`
	Addresses       []Address `json:"addresses"`
	VLAN            *VLAN     `json:"vlan,omitempty"`
}

type Inventory struct {
	Interfaces []Interface `json:"interfaces"`
}

func CollectInterfaces() (Inventory, error) {
	links, err := net.Interfaces()
	if err != nil {
		return Inventory{}, err
	}
	slices.SortFunc(links, func(a, b net.Interface) int { return cmp.Compare(a.Index, b.Index) })
	vlans := observeVLANs(links)
	inventory := Inventory{Interfaces: make([]Interface, 0, len(links))}
	for _, link := range links {
		rawAddresses, err := link.Addrs()
		if err != nil {
			return Inventory{}, fmt.Errorf("addresses for interface %d: %w", link.Index, err)
		}
		addresses := make([]Address, 0, len(rawAddresses))
		for _, rawAddress := range rawAddresses {
			address, err := parseInterfaceAddress(rawAddress)
			if err != nil {
				return Inventory{}, fmt.Errorf("address on interface %d: %w", link.Index, err)
			}
			addresses = append(addresses, address)
		}
		slices.SortFunc(addresses, func(a, b Address) int {
			if a.Family != b.Family {
				return cmp.Compare(a.Family, b.Family)
			}
			if a.Address != b.Address {
				return cmp.Compare(a.Address, b.Address)
			}
			return cmp.Compare(a.PrefixLength, b.PrefixLength)
		})
		flags := []string{}
		if link.Flags != 0 {
			flags = strings.Split(link.Flags.String(), "|")
		}
		inventory.Interfaces = append(inventory.Interfaces, Interface{
			Index: link.Index, Name: link.Name, MTU: link.MTU, HardwareAddress: link.HardwareAddr.String(),
			Flags: flags, Addresses: addresses, VLAN: vlans[link.Index],
		})
	}
	return inventory, nil
}

func parseInterfaceAddress(value net.Addr) (Address, error) {
	network, ok := value.(*net.IPNet)
	if !ok {
		return Address{}, fmt.Errorf("unexpected address type %T", value)
	}
	ip, ok := netip.AddrFromSlice(network.IP)
	if !ok {
		return Address{}, fmt.Errorf("invalid interface address")
	}
	prefixLength, bits := network.Mask.Size()
	family := "ipv6"
	if bits == 32 {
		ip = ip.Unmap()
		family = "ipv4"
	}
	if ip.BitLen() != bits {
		return Address{}, fmt.Errorf("invalid interface prefix")
	}
	return Address{Family: family, Address: ip.String(), PrefixLength: prefixLength}, nil
}
