package media

import (
	"context"
	"encoding/json"
	"net/netip"
)

type PortPool struct {
	Min   uint16  `json:"min"`
	Max   uint16  `json:"max"`
	Used  *uint64 `json:"used"`
	Free  *uint64 `json:"free"`
	Total *uint64 `json:"total"`
}

type RelayInterface struct {
	Name     string     `json:"name"`
	Address  netip.Addr `json:"address"`
	PortPool *PortPool  `json:"port_pool"`
}

type RelayInventory struct {
	Role       string           `json:"role"`
	Observed   bool             `json:"observed"`
	Interfaces []RelayInterface `json:"interfaces"`
}

// ReadRelayInventory samples each configured relay independently. One missing
// or malformed response does not hide the other relay's observed pools.
func (r Reader) ReadRelayInventory(ctx context.Context) []RelayInventory {
	if r.standard == "" {
		primary := relayInterfacesAt(ctx, controlAddress)
		return []RelayInventory{{Role: "primary", Observed: primary != nil, Interfaces: primary}}
	}
	pools, _ := readBoth(ctx, r, func(ctx context.Context, address string) ([]RelayInterface, error) {
		return relayInterfacesAt(ctx, address), nil
	})
	return []RelayInventory{
		{Role: "primary", Observed: pools[0] != nil, Interfaces: pools[0]},
		{Role: "standard", Observed: pools[1] != nil, Interfaces: pools[1]},
	}
}

func relayInterfacesAt(ctx context.Context, address string) []RelayInterface {
	_, data, _ := readStatisticsAt(ctx, address)
	var sample struct {
		Interfaces json.RawMessage `json:"interfaces"`
	}
	if json.Unmarshal(data, &sample) != nil {
		return nil
	}
	return DecodeRelayInterfaces(sample.Interfaces)
}

// DecodeRelayInterfaces reads only bounded, validated interface and pool metadata from NG.
func DecodeRelayInterfaces(data json.RawMessage) []RelayInterface {
	var entries []struct {
		Name    string          `json:"name"`
		Address netip.Addr      `json:"address"`
		Ports   json.RawMessage `json:"ports"`
	}
	if json.Unmarshal(data, &entries) != nil || entries == nil || len(entries) > 128 {
		return nil
	}
	out := make([]RelayInterface, 0, len(entries))
	for _, entry := range entries {
		if entry.Name == "" || len(entry.Name) > 128 || !entry.Address.IsValid() || len(entry.Address.Zone()) > 64 {
			return nil
		}
		out = append(out, RelayInterface{entry.Name, entry.Address, decodePortPool(entry.Ports)})
	}
	return out
}

func decodePortPool(data json.RawMessage) *PortPool {
	var wire struct {
		Min   uint16  `json:"min"`
		Max   uint16  `json:"max"`
		Used  *uint64 `json:"used"`
		Free  *uint64 `json:"free"`
		Total *uint64 `json:"totals"`
	}
	if json.Unmarshal(data, &wire) != nil || wire.Min == 0 || wire.Max < wire.Min ||
		wire.Used == nil || wire.Free == nil || wire.Total == nil ||
		*wire.Total != uint64(wire.Max)-uint64(wire.Min)+1 || *wire.Used > *wire.Total ||
		*wire.Free != *wire.Total-*wire.Used {
		return nil
	}
	return &PortPool{wire.Min, wire.Max, wire.Used, wire.Free, wire.Total}
}
