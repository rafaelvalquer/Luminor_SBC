package main

import (
	"context"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

const overviewInterval = 15 * time.Second
const overviewWindow = time.Hour
const overviewCapacity = int(overviewWindow/overviewInterval) + 1

type overviewPoint struct {
	At            time.Time `json:"at"`
	ActiveCalls   *int      `json:"active_calls,omitempty"`
	CPUPercent    *float64  `json:"cpu_percent,omitempty"`
	MemoryPercent *float64  `json:"memory_percent,omitempty"`
	RxMbps        *float64  `json:"rx_mbps,omitempty"`
	TxMbps        *float64  `json:"tx_mbps,omitempty"`
}

type overviewDisk struct {
	Mount      string `json:"mount"`
	UsedBytes  uint64 `json:"used_bytes"`
	TotalBytes uint64 `json:"total_bytes"`
}

type overviewHealth struct {
	ID      string `json:"id"`
	Label   string `json:"label"`
	Process string `json:"process"`
	Probe   string `json:"probe"`
	Health  string `json:"health"`
}

type overviewSnapshot struct {
	SampledAt   time.Time        `json:"sampled_at,omitzero"`
	WindowStart time.Time        `json:"window_start"`
	Points      []overviewPoint  `json:"points"`
	Disk        *overviewDisk    `json:"disk,omitempty"`
	Interface   string           `json:"interface,omitempty"`
	Health      []overviewHealth `json:"health"`
	Trunks      []overviewTrunk  `json:"trunks"`
}

type overviewHistory struct {
	mu     sync.RWMutex
	latest overviewSnapshot
	points [overviewCapacity]overviewPoint
	next   int
	count  int
}

func (h *overviewHistory) record(point overviewPoint, latest overviewSnapshot) {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.count > 0 && !point.At.After(h.latest.SampledAt) {
		return
	}
	h.points[h.next] = point
	h.next = (h.next + 1) % len(h.points)
	if h.count < len(h.points) {
		h.count++
	}
	latest.SampledAt = point.At
	h.latest = latest
}

func (h *overviewHistory) snapshot(now time.Time, linux, calls, trunks bool) overviewSnapshot {
	h.mu.RLock()
	defer h.mu.RUnlock()
	out := h.latest
	out.WindowStart = now.Add(-overviewWindow)
	out.Points = make([]overviewPoint, 0, h.count)
	out.Health = slices.Clone(out.Health)
	out.Trunks = slices.Clone(out.Trunks)
	if out.Health == nil {
		out.Health = []overviewHealth{}
	}
	if out.Trunks == nil || !trunks {
		out.Trunks = []overviewTrunk{}
	}
	if !linux {
		out.Interface, out.Disk = "", nil
	}
	if !calls {
		for i := range out.Trunks {
			out.Trunks[i].Sessions, out.Trunks[i].ASR = nil, nil
		}
	}
	for i := range h.count {
		point := h.points[(h.next+len(h.points)-h.count+i)%len(h.points)]
		if point.At.Before(out.WindowStart) || point.At.After(now) {
			continue
		}
		if !linux {
			point.CPUPercent, point.MemoryPercent, point.RxMbps, point.TxMbps = nil, nil, nil, nil
		}
		if !calls {
			point.ActiveCalls = nil
		}
		out.Points = append(out.Points, point)
	}
	if now.Sub(out.SampledAt) > 2*overviewInterval {
		out.Disk, out.Interface, out.Trunks = nil, "", []overviewTrunk{}
		for i := range out.Health {
			out.Health[i].Process, out.Health[i].Probe, out.Health[i].Health = "unknown", "unknown", "unknown"
		}
	}
	return out
}

func (h *overviewHistory) handle(store auth.Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		principal := r.Context().Value(principalKey{}).(auth.Principal)
		ctx, cancel := context.WithTimeout(r.Context(), time.Second)
		defer cancel()
		var linux, calls, trunks bool
		err := store.Pool.QueryRow(ctx, `
			SELECT COALESCE(bool_or(permission='network:read'), false),
			       COALESCE(bool_or(permission='siptrace:read'), false),
			       COALESCE(bool_or(permission='config:read'), false)
			FROM luminor.role_permissions WHERE role_name=$1`, principal.Role).Scan(&linux, &calls, &trunks)
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "overview permissions unavailable"})
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		jsonResponse(w, http.StatusOK, h.snapshot(time.Now().UTC(), linux, calls, trunks))
	}
}

type overviewLinuxSample struct {
	at    time.Time
	stats *system.LinuxStatistics
	link  string
	index string
}

func overviewCPU(previous, current system.LinuxCPUStatistics) *float64 {
	a := [...]uint64{previous.User, previous.Nice, previous.System, previous.Idle, previous.IOWait, previous.IRQ, previous.SoftIRQ, previous.Steal}
	b := [...]uint64{current.User, current.Nice, current.System, current.Idle, current.IOWait, current.IRQ, current.SoftIRQ, current.Steal}
	var total, idle float64
	for i, value := range b {
		if value < a[i] {
			return nil
		}
		delta := float64(value - a[i])
		total += delta
		if i == 3 || i == 4 {
			idle += delta
		}
	}
	if total == 0 {
		return nil
	}
	usage := (total - idle) / total * 100
	return &usage
}

func overviewPhysicalLink(interfaces []system.LinuxInterfaceStatistics, configured string) (string, string) {
	var name, index string
	for _, link := range interfaces {
		if link.Name == "." || link.Name == ".." || filepath.Base(link.Name) != link.Name ||
			(configured != "" && configured != link.Name) {
			continue
		}
		path := filepath.Join("/sys/class/net", link.Name)
		if _, err := os.Stat(filepath.Join(path, "device")); err != nil {
			continue
		}
		carrier, err := os.ReadFile(filepath.Join(path, "carrier"))
		if err != nil || strings.TrimSpace(string(carrier)) != "1" {
			continue
		}
		ifIndex, err := os.ReadFile(filepath.Join(path, "ifindex"))
		if err != nil {
			continue
		}
		id := strings.TrimSpace(string(ifIndex))
		if _, err := strconv.ParseUint(id, 10, 32); err != nil || id == "0" {
			continue
		}
		if name != "" {
			return "", ""
		}
		name, index = link.Name, id
	}
	return name, index
}

func overviewLinuxPoint(point *overviewPoint, previous, current overviewLinuxSample) {
	if current.stats == nil {
		return
	}
	mem := current.stats.Memory
	if mem.TotalBytes > 0 && mem.AvailableBytes <= mem.TotalBytes {
		used := float64(mem.TotalBytes-mem.AvailableBytes) * 100 / float64(mem.TotalBytes)
		point.MemoryPercent = &used
	}
	elapsed := current.at.Sub(previous.at)
	if previous.stats == nil || elapsed <= 0 || elapsed > 2*overviewInterval {
		return
	}
	point.CPUPercent = overviewCPU(previous.stats.CPU, current.stats.CPU)
	if current.link == "" || current.link != previous.link || current.index != previous.index {
		return
	}
	find := func(interfaces []system.LinuxInterfaceStatistics) int {
		return slices.IndexFunc(interfaces, func(device system.LinuxInterfaceStatistics) bool { return device.Name == current.link })
	}
	first, last := find(previous.stats.Interfaces), find(current.stats.Interfaces)
	if first < 0 || last < 0 {
		return
	}
	a, b := previous.stats.Interfaces[first], current.stats.Interfaces[last]
	rate := func(before, after uint64) *float64 {
		if after < before {
			return nil
		}
		value := float64(after-before) * 8 / elapsed.Seconds() / 1e6
		return &value
	}
	point.RxMbps = rate(a.ReceiveBytes, b.ReceiveBytes)
	point.TxMbps = rate(a.TransmitBytes, b.TransmitBytes)
}

func collectOverviewLinux(ctx context.Context, client *http.Client, configured string) overviewLinuxSample {
	var stats system.LinuxStatistics
	if status, err := agentRequest(ctx, client, "/v1/system/statistics", &stats); err != nil ||
		status != http.StatusOK || len(stats.Interfaces) > system.MaxLinuxInterfaces {
		return overviewLinuxSample{}
	}
	link, index := overviewPhysicalLink(stats.Interfaces, configured)
	return overviewLinuxSample{at: time.Now(), stats: &stats, link: link, index: index}
}

const overviewAPIUnit = "luminor-sbc-api.service"
const overviewAgentUnit = "luminor-sbc-agent.service"
const overviewDBUnit = "postgresql@17-main.service"

func overviewUnits(ctx context.Context) map[string]system.UnitStatus {
	cmd := exec.CommandContext(ctx, "/usr/bin/systemctl", "show", "--no-pager", "--property=Id,LoadState,ActiveState,SubState",
		"--", system.SignalingUnit, system.MediaUnit, system.StandardMediaUnit, overviewAPIUnit, overviewAgentUnit, overviewDBUnit)
	output, _ := cmd.Output()
	units := make(map[string]system.UnitStatus)
	for block := range strings.SplitSeq(strings.TrimSpace(string(output)), "\n\n") {
		var unit system.UnitStatus
		for line := range strings.SplitSeq(block, "\n") {
			key, value, _ := strings.Cut(line, "=")
			switch key {
			case "Id":
				unit.Unit = value
			case "LoadState":
				unit.Load = value
			case "ActiveState":
				unit.Active = value
			case "SubState":
				unit.Sub = value
			}
		}
		if unit.Unit != "" {
			units[unit.Unit] = unit
		}
	}
	return units
}

func overviewHealthRow(unit system.UnitStatus, id, label, probe string) overviewHealth {
	row := overviewHealth{ID: id, Label: label, Process: "unknown", Probe: probe, Health: "unknown"}
	switch unit.Active {
	case "active":
		row.Process = "running"
	case "inactive", "failed":
		row.Process, row.Health = "stopped", "unavailable"
	}
	if unit.Load == "masked" {
		row.Process, row.Probe, row.Health = "stopped", "disabled", "disabled"
	} else if row.Health == "unknown" {
		switch probe {
		case "responding":
			if row.Process == "running" {
				row.Health = "healthy"
			}
		case "failed":
			row.Health = "degraded"
		}
	}
	return row
}

func buildOverviewHealth(units map[string]system.UnitStatus, report system.Report, agentOK, dbOK, miOK bool) []overviewHealth {
	status := func(ok bool) string {
		if ok {
			return "responding"
		}
		return "unknown"
	}
	ng := func(value string) string {
		if value == "pong" {
			return "responding"
		}
		if value != "" {
			return "failed"
		}
		return "unknown"
	}
	out := make([]overviewHealth, 0, 6)
	add := func(unit, id, label, probe string) {
		if units[unit].Load != "not-found" {
			out = append(out, overviewHealthRow(units[unit], id, label, probe))
		}
	}
	add(system.SignalingUnit, "opensips", "OpenSIPS", status(miOK))
	standard := units[system.StandardMediaUnit]
	if report.StandardNG != "" || standard.Active == "active" || standard.Active == "failed" {
		add(system.StandardMediaUnit, "standard", "RTPengine Standard", ng(report.StandardNG))
		add(system.MediaUnit, "w2", "RTPengine W2", ng(report.NG))
	} else {
		add(system.MediaUnit, "media", "RTPengine", ng(report.NG))
	}
	// This API serves the authenticated sample. A PostgreSQL health result
	// cannot be substituted for the independent Agent socket response.
	add(overviewAPIUnit, "api", "Management API", "responding")
	add(overviewAgentUnit, "agent", "Node Agent", status(agentOK))
	dbProbe := "failed"
	if dbOK {
		dbProbe = "responding"
	}
	add(overviewDBUnit, "postgresql", "PostgreSQL", dbProbe)
	return out
}

func (h *overviewHistory) collect(ctx context.Context, client *http.Client, store auth.Store, configured string) {
	ticker := time.NewTicker(overviewInterval)
	defer ticker.Stop()
	var previous overviewLinuxSample
	for {
		sampleCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
		start := time.Now().UTC()
		var linux overviewLinuxSample
		var report system.Report
		var units map[string]system.UnitStatus
		var calls *int
		var trunks []overviewTrunk
		var agentOK, dbOK, miOK bool
		var jobs sync.WaitGroup
		jobs.Go(func() { linux = collectOverviewLinux(sampleCtx, client, configured) })
		jobs.Go(func() {
			_, err := agentRequestWithLimit(sampleCtx, client, "/v1/health", &report, maxAgentResponse, http.StatusServiceUnavailable)
			agentOK = err == nil && report.Healthy != nil && len(report.Units) == 2
		})
		jobs.Go(func() { units = overviewUnits(sampleCtx) })
		jobs.Go(func() { calls, trunks, miOK = collectOverviewCalls(sampleCtx, client, store, start) })
		jobs.Go(func() {
			var one int
			dbOK = store.Pool.QueryRow(sampleCtx, "SELECT 1").Scan(&one) == nil && one == 1
		})
		jobs.Wait()
		cancel()
		if ctx.Err() != nil {
			return
		}
		point := overviewPoint{At: start, ActiveCalls: calls}
		overviewLinuxPoint(&point, previous, linux)
		previous = linux
		h.record(point, overviewSnapshot{
			Disk: readOverviewDisk(), Interface: linux.link, Trunks: trunks,
			Health: buildOverviewHealth(units, report, agentOK, dbOK, miOK),
		})
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}
