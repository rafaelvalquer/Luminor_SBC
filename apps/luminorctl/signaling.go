package main

import (
	"context"
	"strconv"
	"strings"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

// signalingUptime returns the age of systemd's current main process, independent of host uptime.
func signalingUptime(ctx context.Context) *float64 {
	probe, stop := context.WithTimeout(ctx, 300*time.Millisecond)
	defer stop()
	data, err := localCommand(probe, 4096, "/usr/bin/systemctl", "show", "--no-pager",
		"--property=ActiveState,MainPID,ExecMainStartTimestampMonotonic", "--", system.SignalingUnit)
	if err != nil {
		return nil
	}
	return processUptime(string(data), monotonicMicros())
}

func processUptime(properties string, nowMicros int64) *float64 {
	var active string
	var pid, started uint64
	for line := range strings.SplitSeq(properties, "\n") {
		key, value, _ := strings.Cut(line, "=")
		switch key {
		case "ActiveState":
			active = value
		case "MainPID":
			pid, _ = strconv.ParseUint(value, 10, 64)
		case "ExecMainStartTimestampMonotonic":
			started, _ = strconv.ParseUint(value, 10, 64)
		}
	}
	if active != "active" || pid <= 1 || pid > 1<<31-1 || nowMicros <= 0 || started == 0 || started > uint64(nowMicros) {
		return nil
	}
	seconds := float64(uint64(nowMicros)-started) / 1_000_000
	return &seconds
}
