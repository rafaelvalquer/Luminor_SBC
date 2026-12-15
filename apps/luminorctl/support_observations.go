package main

import (
	"context"
	"time"
)

type bundleRouteCount struct {
	Observed int `json:"routes_observed"`
	Default  int `json:"default_routes_observed"`
}

type bundleRouteCounts struct {
	IPv4 *bundleRouteCount `json:"ipv4,omitempty"`
	IPv6 *bundleRouteCount `json:"ipv6,omitempty"`
}

type bundleMediaCounters struct {
	Sessions        uint64 `json:"sessions"`
	TranscodedMedia uint64 `json:"transcoded_media"`
	RelayedPackets  uint64 `json:"relayed_packets"`
	RelayErrors     uint64 `json:"relay_errors"`
}

type bundleMediaObservation struct {
	Mode     string               `json:"processing_mode,omitempty"`
	Counters *bundleMediaCounters `json:"statistics,omitempty"`
}

type bundleRevision struct {
	RevisionID   int64 `json:"revision_id"`
	DeploymentID int64 `json:"deployment_id"`
}

func addBundleObservations(entries map[string]any, manifest *bundleManifest, checks []checkResult) {
	var routes bundleRouteCounts
	var media bundleMediaObservation
	for _, check := range checks {
		switch check.ID {
		case "routes-4":
			routes.IPv4 = bundleRouteProjection(check.Evidence)
		case "routes-6":
			routes.IPv6 = bundleRouteProjection(check.Evidence)
		case "rtpengine-media-runtime":
			media = bundleMediaProjection(check.Evidence)
		}
	}
	if routes.IPv4 != nil || routes.IPv6 != nil {
		entries["network/route-counts.json"] = routes
	} else {
		manifest.Unavailable = append(manifest.Unavailable, "network/route-counts.json")
	}
	if media.Mode != "" || media.Counters != nil {
		entries["media/aggregates.json"] = media
	} else {
		manifest.Unavailable = append(manifest.Unavailable, "media/aggregates.json")
	}
}

func bundleRouteProjection(evidence any) *bundleRouteCount {
	fields, ok := evidence.(map[string]int)
	if !ok {
		return nil
	}
	total, haveTotal := fields["routes_observed"]
	defaults, haveDefaults := fields["default_routes_observed"]
	if !haveTotal || !haveDefaults || defaults < 0 || total < defaults {
		return nil
	}
	return &bundleRouteCount{Observed: total, Default: defaults}
}

func bundleMediaProjection(evidence any) bundleMediaObservation {
	var projection bundleMediaObservation
	sample, ok := evidence.(mediaRuntimeEvidence)
	if !ok {
		return projection
	}
	if sample.Runtime != nil {
		switch sample.Runtime.ProcessingMode {
		case "idle", "userspace", "kernel", "mixed":
			projection.Mode = sample.Runtime.ProcessingMode
		}
	}
	if stats := sample.Statistics; stats != nil {
		projection.Counters = &bundleMediaCounters{
			Sessions: stats.Sessions, TranscodedMedia: stats.TranscodedMedia,
			RelayedPackets: stats.RelayedPackets, RelayErrors: stats.RelayErrors,
		}
	}
	return projection
}

func addBundleRevision(ctx context.Context, entries map[string]any, manifest *bundleManifest, tokenFile string) {
	const name = "configuration/applied-revision.json"
	if tokenFile == "" {
		manifest.Excluded = append(manifest.Excluded, "metadados administrativos sem opção --token-file")
		return
	}
	probe, stop := context.WithTimeout(ctx, 600*time.Millisecond)
	defer stop()
	result, evidence, _ := probeActiveConfig(probe, tokenFile, &configInspection{})
	generation, ok := evidence.(configGeneration)
	if result != "PASS" || !ok || generation.RevisionID <= 0 || generation.DeploymentID <= 0 {
		manifest.Unavailable = append(manifest.Unavailable, name)
		return
	}
	entries[name] = bundleRevision{RevisionID: generation.RevisionID, DeploymentID: generation.DeploymentID}
}
