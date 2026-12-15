package media

import (
	"cmp"
	"encoding/json"
	"slices"
	"strings"
)

type TranscodingChain struct {
	Source         string `json:"source"`
	Destination    string `json:"destination"`
	ActiveContexts uint64 `json:"active_contexts"`
	InputPackets   uint64 `json:"input_packets"`
	InputBytes     uint64 `json:"input_bytes"`
	PCMSamples     uint64 `json:"pcm_samples"`
}

// DecodeTranscodingChains projects the optional transcoders section of an NG statistics sample.
func DecodeTranscodingChains(data json.RawMessage) []TranscodingChain {
	var counters []struct {
		Chain   string  `json:"chain"`
		Active  *uint64 `json:"num"`
		Packets *uint64 `json:"packets"`
		Bytes   *uint64 `json:"bytes"`
		Samples *uint64 `json:"samples"`
	}
	if err := json.Unmarshal(data, &counters); err != nil || counters == nil || len(counters) > 64 {
		return nil
	}
	chains := make([]TranscodingChain, 0, len(counters))
	seen := make(map[string]bool, len(counters))
	for _, entry := range counters {
		from, to, ok := strings.Cut(entry.Chain, " -> ")
		if !ok || len(from) > 64 || len(to) > 64 || !formatName.MatchString(from) || !formatName.MatchString(to) ||
			seen[entry.Chain] || entry.Active == nil || entry.Packets == nil || entry.Bytes == nil || entry.Samples == nil {
			return nil
		}
		seen[entry.Chain] = true
		chains = append(chains, TranscodingChain{
			Source: from, Destination: to, ActiveContexts: *entry.Active,
			InputPackets: *entry.Packets, InputBytes: *entry.Bytes, PCMSamples: *entry.Samples,
		})
	}
	slices.SortFunc(chains, func(a, b TranscodingChain) int {
		if order := cmp.Compare(a.Source, b.Source); order != 0 {
			return order
		}
		return cmp.Compare(a.Destination, b.Destination)
	})
	return chains
}
