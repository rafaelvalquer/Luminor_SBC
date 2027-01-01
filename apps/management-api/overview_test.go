package main

import (
	"testing"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

func TestOverviewWindowAndPermissions(t *testing.T) {
	history := &overviewHistory{}
	end := time.Date(2027, 1, 1, 14, 0, 0, 0, time.UTC)
	count := 12
	usage := 25.0
	for i := 300; i >= 0; i-- {
		at := end.Add(-time.Duration(i) * overviewInterval)
		history.record(overviewPoint{At: at, ActiveCalls: &count, CPUPercent: &usage}, overviewSnapshot{
			Disk:      &overviewDisk{Mount: "/", UsedBytes: 5, TotalBytes: 10},
			Interface: "eth0",
			Health:    []overviewHealth{{ID: "api", Process: "running", Probe: "responding", Health: "healthy"}},
			Trunks:    []overviewTrunk{{Name: "carrier", Sessions: &count, ASR: &usage}},
		})
	}
	history.record(overviewPoint{At: end.Add(-time.Second)}, overviewSnapshot{})
	full := history.snapshot(end, true, true, true)
	if len(full.Points) != overviewCapacity || !full.Points[0].At.Equal(end.Add(-time.Hour)) ||
		!full.Points[len(full.Points)-1].At.Equal(end) || full.Interface != "eth0" {
		t.Fatalf("unexpected history boundary: %d, %s", len(full.Points), full.SampledAt)
	}
	viewer := history.snapshot(end, false, false, true)
	last := viewer.Points[len(viewer.Points)-1]
	if viewer.Disk != nil || viewer.Interface != "" || last.CPUPercent != nil || last.ActiveCalls != nil ||
		viewer.Trunks[0].Sessions != nil || viewer.Trunks[0].ASR != nil {
		t.Fatal("restricted values leaked")
	}
	if noConfig := history.snapshot(end, false, false, false); len(noConfig.Trunks) != 0 {
		t.Fatal("trunk identity leaked")
	}
	stale := history.snapshot(end.Add(3*overviewInterval), true, true, true)
	if stale.Disk != nil || stale.Interface != "" || len(stale.Trunks) != 0 || stale.Health[0].Health != "unknown" {
		t.Fatal("expired observations advertised as current")
	}
	if history.snapshot(end, true, true, true).Health[0].Health != "healthy" || history.snapshot(end, true, true, true).Trunks[0].Sessions == nil {
		t.Fatal("filtered views mutated the stored snapshot")
	}
}

func TestOverviewLinuxDeltaDoesNotBridgeGapsOrReset(t *testing.T) {
	at := time.Now()
	first := overviewLinuxSample{at: at, link: "eth0", index: "2", stats: &system.LinuxStatistics{
		CPU:        system.LinuxCPUStatistics{User: 20, Idle: 80},
		Interfaces: []system.LinuxInterfaceStatistics{{Name: "eth0", ReceiveBytes: 100, TransmitBytes: 100}},
	}}
	next := overviewLinuxSample{at: at.Add(time.Second), link: "eth0", index: "2", stats: &system.LinuxStatistics{
		CPU:        system.LinuxCPUStatistics{User: 55, Idle: 130, IOWait: 15},
		Memory:     system.LinuxMemoryStatistics{TotalBytes: 100, AvailableBytes: 76},
		Interfaces: []system.LinuxInterfaceStatistics{{Name: "eth0", ReceiveBytes: 100, TransmitBytes: 125100}},
	}}
	var point overviewPoint
	overviewLinuxPoint(&point, first, next)
	if point.CPUPercent == nil || *point.CPUPercent < 34.9 || *point.CPUPercent > 35.1 ||
		point.MemoryPercent == nil || *point.MemoryPercent != 24 ||
		point.RxMbps == nil || *point.RxMbps != 0 || point.TxMbps == nil || *point.TxMbps != 1 {
		t.Fatalf("incorrect observations: %#v", point)
	}
	next.index = "3"
	point = overviewPoint{}
	overviewLinuxPoint(&point, first, next)
	if point.RxMbps != nil || point.TxMbps != nil {
		t.Fatal("a replaced interface was combined with the previous counters")
	}

	next.index = "2"
	next.stats.Interfaces[0].TransmitBytes = 1
	point = overviewPoint{}
	overviewLinuxPoint(&point, first, next)
	if point.TxMbps != nil || point.RxMbps == nil {
		t.Fatal("counter reset was presented as a rate")
	}

	next.at = at.Add(time.Minute)
	point = overviewPoint{}
	overviewLinuxPoint(&point, first, next)
	if point.CPUPercent != nil || point.TxMbps != nil || point.RxMbps != nil || point.MemoryPercent == nil {
		t.Fatal("counter-based observations bridged a gap")
	}
}

func TestOverviewHealthRequiresIndependentProbe(t *testing.T) {
	units := map[string]system.UnitStatus{
		system.SignalingUnit:     {Active: "active"},
		system.MediaUnit:         {Active: "active"},
		system.StandardMediaUnit: {Active: "active"},
		overviewAPIUnit:          {Active: "active"},
		overviewAgentUnit:        {Active: "active"},
		overviewDBUnit:           {Active: "failed"},
	}
	rows := buildOverviewHealth(units, system.Report{NG: "pong", StandardNG: "unavailable"}, true, false, false)
	got := make(map[string]overviewHealth)
	for _, row := range rows {
		got[row.ID] = row
	}
	if len(rows) != 6 || got["opensips"].Health != "unknown" || got["standard"].Health != "degraded" ||
		got["w2"].Health != "healthy" || got["postgresql"].Health != "unavailable" {
		t.Fatalf("incorrect process and probe classification: %#v", rows)
	}
}
