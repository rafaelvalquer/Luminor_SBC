package media

import (
	"context"
	"errors"
	"math"
	"os"
)

type InstanceStatistics struct {
	SetID uint16 `json:"set_id"`
	Statistics
}

type StatisticsReport struct {
	Statistics
	Instances []InstanceStatistics `json:"instances,omitempty"`
}

type InstanceHealth struct {
	SetID     uint16 `json:"set_id"`
	Reachable bool   `json:"reachable"`
}

type HealthReport struct {
	Instances []InstanceHealth `json:"instances"`
}

// ConfiguredObservability binds the lab layout at startup. The default profile
// keeps its single NG statistics endpoint and has no per-set health report.
func ConfiguredObservability() (func(context.Context) (StatisticsReport, error), func(context.Context) (HealthReport, error)) {
	value, enabled := os.LookupEnv(labSetsEnv)
	if !enabled {
		return func(ctx context.Context) (StatisticsReport, error) {
			stats, err := ReadStatistics(ctx)
			return StatisticsReport{Statistics: stats}, err
		}, nil
	}

	sets, configErr := parseLabSets(value)
	read := func(ctx context.Context) (StatisticsReport, error) {
		if configErr != nil {
			return StatisticsReport{}, configErr
		}
		samples, err := queryLabSets(ctx, sets, statisticsAt)
		if err != nil {
			return StatisticsReport{}, err
		}
		return aggregateStatistics(sets, samples)
	}
	health := func(ctx context.Context) (HealthReport, error) {
		if configErr != nil {
			return HealthReport{}, configErr
		}
		samples, err := queryLabSets(ctx, sets, func(ctx context.Context, address string) (bool, error) {
			_, err := requestAt(ctx, address, "ping", "pong", 0)
			return err == nil, nil
		})
		if err != nil {
			return HealthReport{}, err
		}
		report := HealthReport{Instances: make([]InstanceHealth, len(sets))}
		for i, set := range sets {
			report.Instances[i] = InstanceHealth{SetID: set.id, Reachable: samples[i]}
		}
		return report, nil
	}
	return read, health
}

func aggregateStatistics(sets []labSet, samples []Statistics) (StatisticsReport, error) {
	report := StatisticsReport{Instances: make([]InstanceStatistics, len(sets))}
	for i, sample := range samples {
		for _, field := range []struct {
			total *uint64
			value uint64
		}{
			{&report.Sessions, sample.Sessions},
			{&report.TranscodedMedia, sample.TranscodedMedia},
			{&report.PacketsPerSecond, sample.PacketsPerSecond},
			{&report.BytesPerSecond, sample.BytesPerSecond},
			{&report.RelayedPackets, sample.RelayedPackets},
			{&report.RelayErrors, sample.RelayErrors},
			{&report.RejectedSessions, sample.RejectedSessions},
		} {
			if field.value > math.MaxUint64-*field.total {
				return StatisticsReport{}, errors.New("RTPengine aggregate statistics overflow")
			}
			*field.total += field.value
		}
		report.Instances[i] = InstanceStatistics{SetID: sets[i].id, Statistics: sample}
	}
	return report, nil
}
