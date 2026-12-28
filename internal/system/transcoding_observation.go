package system

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"os"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

type TranscodingNGObservation struct {
	Instance   TranscodingInstance
	Statistics *media.Statistics
	Sample     json.RawMessage
}

// ObserveTranscodingNG attributes bounded NG samples to existing, verified RC.2 units.
func ObserveTranscodingNG(ctx context.Context) []TranscodingNGObservation {
	namespace, _ := os.Readlink("/proc/self/ns/net")
	out := make([]TranscodingNGObservation, 0, len(rc2Instances))
	for _, instance := range rc2Instances {
		probe, cancel := context.WithTimeout(ctx, 900*time.Millisecond)
		out = append(out, observeRC2Statistics(probe, instance, namespace, readRC2Unit, media.ReadStatisticsLoopback))
		cancel()
	}
	return out
}

func observeRC2Statistics(ctx context.Context, instance rc2Instance, namespace string,
	readUnit func(context.Context, string) (rc2Snapshot, error),
	readStatistics func(context.Context, uint16) (media.Statistics, json.RawMessage, error),
) TranscodingNGObservation {
	var report TranscodingNGObservation
	report.Instance = inspectRC2(ctx, instance, namespace, readUnit, func(ctx context.Context, port uint16) error {
		probe, cancel := context.WithTimeout(ctx, 450*time.Millisecond)
		defer cancel()
		stats, sample, err := readStatistics(probe, port)
		if body := bytes.TrimSpace(sample); len(body) == 0 || body[0] != '{' {
			return errors.New("RC.2 NG statistics unavailable")
		}
		if err == nil {
			report.Statistics = &stats
		}
		report.Sample = sample
		return nil
	})
	if report.Instance.Status != "ready" {
		report.Statistics, report.Sample = nil, nil
	}
	return report
}
