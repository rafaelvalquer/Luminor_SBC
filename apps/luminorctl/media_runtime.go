package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/netip"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

type mediaStreams struct {
	Userspace *uint64 `json:"userspace"`
	Kernel    *uint64 `json:"kernel"`
	Mixed     *uint64 `json:"mixed"`
}

type mediaPortPool struct {
	Min   uint16  `json:"min"`
	Max   uint16  `json:"max"`
	Used  *uint64 `json:"used"`
	Free  *uint64 `json:"free"`
	Total *uint64 `json:"total"`
}

type mediaInterface struct {
	Name     string         `json:"name"`
	Address  netip.Addr     `json:"address"`
	PortPool *mediaPortPool `json:"port_pool"`
}

type mediaRuntime struct {
	Interfaces               []mediaInterface         `json:"interfaces"`
	TranscodingChains        []media.TranscodingChain `json:"transcoding_chains"`
	Streams                  mediaStreams             `json:"streams"`
	ProcessingMode           string                   `json:"processing_mode"`
	KernelForwardingObserved *bool                    `json:"kernel_forwarding_observed"`
}

func mediaStatus(ctx context.Context, instances []system.TranscodingInstance) *mediaStatusDetail {
	stats, runtime := sampleMedia(ctx)
	return &mediaStatusDetail{Instances: instances, Statistics: stats, Runtime: runtime}
}

func sampleMedia(ctx context.Context) (*media.Statistics, *mediaRuntime) {
	probe, stop := context.WithTimeout(ctx, 450*time.Millisecond)
	defer stop()
	stats, sample, err := media.ReadStatisticsSample(probe)
	var aggregate *media.Statistics
	if err == nil {
		aggregate = &stats
	}
	return aggregate, decodeMediaRuntime(sample)
}

func decodeMediaRuntime(data json.RawMessage) *mediaRuntime {
	var sample struct {
		Current     json.RawMessage `json:"currentstatistics"`
		Interfaces  json.RawMessage `json:"interfaces"`
		Transcoders json.RawMessage `json:"transcoders"`
	}
	if json.Unmarshal(data, &sample) != nil {
		return nil
	}
	out := &mediaRuntime{
		Interfaces:        decodeMediaInterfaces(sample.Interfaces),
		TranscodingChains: media.DecodeTranscodingChains(sample.Transcoders),
		ProcessingMode:    "unknown",
	}
	var counts struct {
		Userspace *uint64 `json:"media_userspace"`
		Kernel    *uint64 `json:"media_kernel"`
		Mixed     *uint64 `json:"media_mixed"`
	}
	if json.Unmarshal(sample.Current, &counts) != nil {
		return out
	}
	out.Streams = mediaStreams(counts)
	if counts.Userspace == nil || counts.Kernel == nil || counts.Mixed == nil {
		return out
	}
	userspace := *counts.Userspace > 0
	kernel := *counts.Kernel > 0 || *counts.Mixed > 0
	out.KernelForwardingObserved = &kernel
	switch {
	case *counts.Mixed > 0 || userspace && kernel:
		out.ProcessingMode = "mixed"
	case kernel:
		out.ProcessingMode = "kernel"
	case userspace:
		out.ProcessingMode = "userspace"
	default:
		out.ProcessingMode = "idle"
	}
	return out
}

func decodeMediaInterfaces(data json.RawMessage) []mediaInterface {
	var entries []struct {
		Name    string          `json:"name"`
		Address netip.Addr      `json:"address"`
		Ports   json.RawMessage `json:"ports"`
	}
	if json.Unmarshal(data, &entries) != nil || entries == nil || len(entries) > 128 {
		return nil
	}
	out := make([]mediaInterface, 0, len(entries))
	for _, entry := range entries {
		if entry.Name == "" || len(entry.Name) > 128 || !entry.Address.IsValid() || len(entry.Address.Zone()) > 64 {
			return nil
		}
		out = append(out, mediaInterface{entry.Name, entry.Address, decodeMediaPortPool(entry.Ports)})
	}
	return out
}

func decodeMediaPortPool(data json.RawMessage) *mediaPortPool {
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
	return &mediaPortPool{wire.Min, wire.Max, wire.Used, wire.Free, wire.Total}
}

func renderMediaRuntime(out io.Writer, runtime *mediaRuntime) {
	if runtime == nil {
		fmt.Fprintln(out, "Encaminhamento observado: unknown")
		fmt.Fprintln(out, "Interfaces de mídia: unknown")
		return
	}
	fmt.Fprintf(out, "Encaminhamento observado: %s\n", runtime.ProcessingMode)
	switch {
	case runtime.TranscodingChains == nil:
		fmt.Fprintln(out, "Cadeias de conversão observadas: unknown")
	case len(runtime.TranscodingChains) == 0:
		fmt.Fprintln(out, "Cadeias de conversão observadas: nenhuma")
	default:
		for _, chain := range runtime.TranscodingChains {
			fmt.Fprintf(out, "%s → %s · %d contextos ativos · %d pacotes de entrada acumulados\n",
				chain.Source, chain.Destination, chain.ActiveContexts, chain.InputPackets)
		}
	}
	if runtime.Interfaces == nil {
		fmt.Fprintln(out, "Interfaces de mídia: unknown")
		return
	}
	for _, entry := range runtime.Interfaces {
		fmt.Fprintf(out, "Interface de mídia %q · %q", entry.Name, entry.Address.String())
		if pool := entry.PortPool; pool != nil {
			fmt.Fprintf(out, " · portas %d–%d · %d/%d em uso", pool.Min, pool.Max, *pool.Used, *pool.Total)
		}
		fmt.Fprintln(out)
	}
}

type mediaRuntimeEvidence struct {
	Statistics *media.Statistics `json:"statistics"`
	Runtime    *mediaRuntime     `json:"runtime"`
}

func assessMediaRuntime(stats *media.Statistics, runtime *mediaRuntime) (string, any, string) {
	if stats == nil && runtime == nil {
		return "UNKNOWN", nil, "Estatísticas NG indisponíveis"
	}
	evidence := mediaRuntimeEvidence{stats, runtime}
	complete := stats != nil && runtime != nil && runtime.ProcessingMode != "unknown" && len(runtime.Interfaces) > 0
	if runtime != nil {
		for _, entry := range runtime.Interfaces {
			switch {
			case entry.PortPool == nil:
				complete = false
			case *entry.PortPool.Free == 0:
				return "WARN", evidence, fmt.Sprintf("Pool de portas esgotado na interface %q (%q)", entry.Name, entry.Address.String())
			}
		}
	}
	if !complete {
		return "UNKNOWN", evidence, "Amostra NG parcial de sessões, encaminhamento ou portas"
	}
	return "PASS", evidence, fmt.Sprintf("Modo %s, %d sessões; pools observados com portas livres", runtime.ProcessingMode, stats.Sessions)
}
