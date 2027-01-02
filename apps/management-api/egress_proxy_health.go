package main

import (
	"context"
	"encoding/json"
	"net/netip"
	"slices"
	"strings"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/sipoptions"
)

type proxyHealthEndpoint struct {
	Address string `json:"address"`
	Port    uint16 `json:"port"`
	State   string `json:"state"`
}

type proxyHealthPool struct {
	Trunk     string                `json:"trunk"`
	Endpoints []proxyHealthEndpoint `json:"endpoints"`
}

type egressProxyHealth struct {
	ObservedAt string            `json:"observed_at,omitempty"`
	RevisionID int64             `json:"revision_id"`
	Pools      []proxyHealthPool `json:"pools"`
}

func readEgressProxyHealth(ctx context.Context, store auth.Store) egressProxyHealth {
	result := egressProxyHealth{Pools: []proxyHealthPool{}}
	if store.Pool == nil {
		return result
	}

	ctx, cancel := context.WithTimeout(ctx, time.Second)
	defer cancel()
	sample, err := readDeployedProbeProfile(ctx, store)
	if err != nil {
		return result
	}
	var profile struct {
		Pools map[string]struct {
			Endpoints []proxyHealthEndpoint `json:"endpoints"`
		} `json:"egress_proxy_pools"`
	}
	if json.Unmarshal(sample.profile, &profile) != nil || len(profile.Pools) > 16 {
		return result
	}
	result.RevisionID = sample.revisionID
	if len(profile.Pools) == 0 {
		return result
	}

	states, err := sipoptions.ReadEgressProxyProbes(ctx)
	if err != nil || !probeDeploymentUnchanged(ctx, store, sample) {
		states = nil
	} else if len(states) != 0 {
		result.ObservedAt = time.Now().UTC().Format(time.RFC3339)
	}
	total := 0
	for trunk, pool := range profile.Pools {
		if len(pool.Endpoints) < 2 || len(pool.Endpoints) > 8 {
			continue
		}
		total += len(pool.Endpoints)
		if total > 32 {
			return egressProxyHealth{Pools: []proxyHealthPool{}}
		}
		row := proxyHealthPool{Trunk: trunk, Endpoints: pool.Endpoints}
		for index, endpoint := range row.Endpoints {
			state := "unknown"
			addr, err := netip.ParseAddr(endpoint.Address)
			if err == nil && addr.Is4() {
				if observed := states[sipoptions.ProxyProbeKey{
					Trunk: trunk, Endpoint: netip.AddrPortFrom(addr, endpoint.Port),
				}]; observed != "" {
					state = observed
				}
			}
			row.Endpoints[index].State = state
		}
		result.Pools = append(result.Pools, row)
	}
	slices.SortFunc(result.Pools, func(a, b proxyHealthPool) int {
		return strings.Compare(a.Trunk, b.Trunk)
	})
	return result
}
