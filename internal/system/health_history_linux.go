package system

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync/atomic"
	"syscall"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

const (
	healthInterval              = 10 * time.Second
	healthMaxAge                = 3 * healthInterval
	healthHistoryLimit          = HealthHistoryLimit
	healthCheckpointName        = "health-checkpoint.json"
	healthStageName             = ".health-checkpoint.stage"
	rc2CheckpointName           = "health-rc2-checkpoint.json"
	rc2StageName                = ".health-rc2-checkpoint.stage"
	standardMediaCheckpointName = "health-standard-media-checkpoint.json"
	standardMediaStageName      = ".health-standard-media-checkpoint.stage"
	legacyOpsCheckpointName     = "health-operations.json"
	opsCheckpointName           = "health-operations-v2.json"
	opsStageName                = ".health-operations-v2.stage"
	healthCheckpointMax         = 128 << 10
)

type savedHealthComponent struct {
	HealthComponent
	LastInvocation   string    `json:"last_known_invocation,omitempty"`
	LastInvocationAt time.Time `json:"last_known_invocation_at,omitzero"`
	RecoveryPending  bool      `json:"recovery_pending,omitempty"`
	streak           healthStreak
}

type healthCheckpoint struct {
	Version          int                    `json:"version"`
	BootID           string                 `json:"boot_id,omitempty"`
	LastKnownBootID  string                 `json:"last_known_boot_id,omitempty"`
	LastKnownBootAt  time.Time              `json:"last_known_boot_at,omitzero"`
	ObservedAt       time.Time              `json:"observed_at,omitzero"`
	Components       []savedHealthComponent `json:"components"`
	History          []HealthEvent          `json:"history"`
	HistoryTruncated bool                   `json:"history_truncated"`
}

type healthView struct {
	checkpoint, rc2                  healthCheckpoint
	sampled, persisted, rc2Persisted bool
	standardMedia                    healthCheckpoint
	standardMediaPersisted           bool
	operations                       operationsCheckpoint
	opsPersisted                     bool
}

// HealthMonitor owns a single observation loop and its private persistent directory.
type HealthMonitor struct {
	root                       *os.Root
	dir                        *os.File
	view                       atomic.Pointer[healthView]
	rc2StoreWritable           bool
	opsStoreWritable           bool
	standardMediaEnabled       bool
	standardMediaStoreWritable bool
}

func OpenHealthMonitor(path string) (*HealthMonitor, error) {
	if !filepath.IsAbs(path) || filepath.Clean(path) != path {
		return nil, errors.New("health state directory must be absolute and canonical")
	}
	requested, err := os.Lstat(path)
	if err != nil || !requested.IsDir() {
		return nil, errors.New("health state directory is unavailable")
	}
	root, err := os.OpenRoot(path)
	if err != nil {
		return nil, err
	}
	dir, err := root.Open(".")
	if err != nil {
		root.Close()
		return nil, err
	}
	monitor := &HealthMonitor{root: root, dir: dir}
	info, err := dir.Stat()
	if err != nil || !os.SameFile(requested, info) || info.Mode() != os.ModeDir|0700 || info.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) {
		monitor.Close()
		return nil, errors.New("health state directory must be private and owned by the agent")
	}
	if err := syscall.Flock(int(dir.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		monitor.Close()
		return nil, err
	}
	snapshot, err := loadHealthCheckpoint(root)
	if err != nil {
		monitor.Close()
		return nil, err
	}
	if err := root.Remove(healthStageName); err != nil && !errors.Is(err, os.ErrNotExist) {
		monitor.Close()
		return nil, err
	}
	rc2, err := loadHealthSeries(root, rc2CheckpointName, RC2StandardUnit, RC2OptimizedUnit)
	if err == nil {
		err = root.Remove(rc2StageName)
		monitor.rc2StoreWritable = err == nil || errors.Is(err, os.ErrNotExist)
	}
	monitor.view.Store(&healthView{checkpoint: snapshot, rc2: rc2, persisted: true, rc2Persisted: monitor.rc2StoreWritable})
	return monitor, nil
}

func (monitor *HealthMonitor) Close() error {
	return errors.Join(monitor.root.Close(), monitor.dir.Close())
}

// EnableStandardMedia restores the optional Standard series before the monitor starts.
func (monitor *HealthMonitor) EnableStandardMedia() error {
	monitor.standardMediaEnabled = true
	snapshot, err := loadHealthSeries(monitor.root, standardMediaCheckpointName, StandardMediaUnit)
	if err == nil {
		if removeErr := monitor.root.Remove(standardMediaStageName); !errors.Is(removeErr, os.ErrNotExist) {
			err = removeErr
		}
	}
	monitor.standardMediaStoreWritable = err == nil
	view := *monitor.view.Load()
	view.standardMedia, view.standardMediaPersisted = snapshot, monitor.standardMediaStoreWritable
	monitor.view.Store(&view)
	return err
}

// EnableOperations binds the operational ledger before the monitor starts.
func (monitor *HealthMonitor) EnableOperations(node string) error {
	if !ValidHealthNode(node) {
		return errors.New("invalid operational health node")
	}
	ledger := operationsCheckpoint{Version: 2, Node: node}
	version := 2
	content, err := readHealthState(monitor.root, opsCheckpointName)
	if errors.Is(err, os.ErrNotExist) {
		version = 1
		content, err = readHealthState(monitor.root, legacyOpsCheckpointName)
	}
	switch {
	case err == nil:
		var saved operationsCheckpoint
		if json.Unmarshal(content, &saved) != nil || saved.Version != version || !validOperationsCheckpoint(saved, node) {
			err = errors.New("operational health checkpoint invalid or belongs to another node")
		} else {
			ledger = saved
			ledger.Version = 2
		}
	case errors.Is(err, os.ErrNotExist):
		err = nil
	}
	if err == nil {
		if removeErr := monitor.root.Remove(opsStageName); !errors.Is(removeErr, os.ErrNotExist) {
			err = removeErr
		}
	}
	monitor.opsStoreWritable = err == nil
	view := *monitor.view.Load()
	view.operations, view.opsPersisted = ledger, monitor.opsStoreWritable
	monitor.view.Store(&view)
	return err
}

func loadHealthCheckpoint(root *os.Root) (healthCheckpoint, error) {
	return loadHealthSeries(root, healthCheckpointName, SignalingUnit, MediaUnit)
}

func loadHealthSeries(root *os.Root, filename string, units ...string) (healthCheckpoint, error) {
	content, err := readHealthState(root, filename)
	if errors.Is(err, os.ErrNotExist) {
		return healthCheckpoint{Version: 1}, nil
	}
	if err != nil {
		return healthCheckpoint{}, err
	}
	var snapshot healthCheckpoint
	if json.Unmarshal(content, &snapshot) != nil ||
		snapshot.Version != 1 || len(snapshot.History) > healthHistoryLimit ||
		len(snapshot.Components) != len(units) || snapshot.ObservedAt.IsZero() {
		return healthCheckpoint{}, errors.New("invalid health checkpoint data")
	}
	for i, unit := range units {
		if snapshot.Components[i].Unit != unit {
			return healthCheckpoint{}, errors.New("invalid health checkpoint unit")
		}
	}
	for _, event := range snapshot.History {
		if event.Unit != "" && !slices.Contains(units, event.Unit) {
			return healthCheckpoint{}, errors.New("invalid health checkpoint event unit")
		}
	}
	return snapshot, nil
}

func readHealthState(root *os.Root, filename string) ([]byte, error) {
	info, err := root.Lstat(filename)
	if err != nil {
		return nil, err
	}
	stat := info.Sys().(*syscall.Stat_t)
	if info.Mode() != 0600 || info.Size() > healthCheckpointMax || stat.Uid != uint32(os.Geteuid()) || stat.Nlink != 1 {
		return nil, errors.New("invalid health checkpoint file")
	}
	file, err := root.Open(filename)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	content, err := io.ReadAll(io.LimitReader(file, healthCheckpointMax+1))
	if err != nil {
		return nil, err
	}
	if len(content) > healthCheckpointMax {
		return nil, errors.New("health checkpoint exceeds size limit")
	}
	return content, nil
}

func (monitor *HealthMonitor) save(snapshot healthCheckpoint) error {
	return monitor.saveSeries(snapshot, healthStageName, healthCheckpointName)
}

func (monitor *HealthMonitor) saveSeries(snapshot any, staging, filename string) error {
	file, err := monitor.root.OpenFile(staging, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return err
	}
	defer monitor.root.Remove(staging)
	err = json.NewEncoder(file).Encode(snapshot)
	if err == nil {
		err = file.Sync()
	}
	if err := errors.Join(err, file.Close()); err != nil {
		return err
	}
	if err := monitor.root.Rename(staging, filename); err != nil {
		return err
	}
	return monitor.dir.Sync()
}

// Run periodically observes the engines independently of HTTP scrapes.
func (monitor *HealthMonitor) Run(ctx context.Context, sipProbe func(context.Context) error, policy *HealthPolicy) {
	ticker := time.NewTicker(healthInterval)
	defer ticker.Stop()
	view := monitor.view.Load()
	snapshot, rc2 := view.checkpoint, view.rc2
	lastSaved, rc2LastSaved := snapshot.ObservedAt, rc2.ObservedAt
	persisted, rc2Persisted := view.persisted, view.rc2Persisted
	agentRestarted := !snapshot.ObservedAt.IsZero()
	rc2Resumed := !rc2.ObservedAt.IsZero()
	standardMedia, standardMediaPersisted := view.standardMedia, view.standardMediaPersisted
	standardMediaLastSaved := standardMedia.ObservedAt
	standardMediaResumed := !standardMedia.ObservedAt.IsZero()
	operations, opsPersisted := view.operations, view.opsPersisted
	opsLastSaved := operations.ObservedAt
	opsResumed := true

	for ctx.Err() == nil {
		boot := readHealthBootID()
		components := readEngineHealth(ctx, sipProbe)
		transcoding := readTranscodingHealth(ctx)
		var standard []HealthComponent
		if monitor.standardMediaEnabled {
			standard = []HealthComponent{readStandardMediaHealth(ctx, readRC2Unit, media.PingLoopback)}
		}
		if ctx.Err() != nil {
			return
		}
		now := time.Now().UTC()
		if opsResumed && operations.Node != "" {
			snapshot = resumeIncidentRecovery(snapshot, components, operations.Incidents)
			rc2 = resumeIncidentRecovery(rc2, transcoding, operations.Incidents)
		}
		next, changed := observeHealthWithPolicy(snapshot, now, boot, components, agentRestarted, policy)
		nextRC2, rc2Changed := observeHealthWithPolicy(rc2, now, boot, transcoding, rc2Resumed, policy)
		agentRestarted, rc2Resumed = false, false
		if changed || !persisted || next.ObservedAt.Sub(lastSaved) >= healthMaxAge {
			persisted = monitor.save(next) == nil
			if persisted {
				lastSaved = next.ObservedAt
			}
		}
		if monitor.rc2StoreWritable && (rc2Changed || !rc2Persisted || now.Sub(rc2LastSaved) >= healthMaxAge) {
			rc2Persisted = monitor.saveSeries(nextRC2, rc2StageName, rc2CheckpointName) == nil
			if rc2Persisted {
				rc2LastSaved = now
			}
		}
		if monitor.standardMediaEnabled {
			var changed bool
			standardMedia, changed = observeHealthWithPolicy(standardMedia, now, boot, standard, standardMediaResumed, policy)
			standardMediaResumed = false
			if monitor.standardMediaStoreWritable && (changed || !standardMediaPersisted || now.Sub(standardMediaLastSaved) >= healthMaxAge) {
				standardMediaPersisted = monitor.saveSeries(standardMedia, standardMediaStageName, standardMediaCheckpointName) == nil
				if standardMediaPersisted {
					standardMediaLastSaved = now
				}
			}
		}
		snapshot, rc2 = next, nextRC2
		if operations.Node != "" {
			var changed bool
			operations, changed = advanceOperations(operations, now, boot, next.Components, nextRC2.Components, opsResumed)
			opsResumed = false
			if monitor.opsStoreWritable && (changed || !opsPersisted || opsLastSaved.IsZero() || now.Sub(opsLastSaved) >= healthMaxAge) {
				opsPersisted = monitor.saveSeries(operations, opsStageName, opsCheckpointName) == nil
				if opsPersisted {
					opsLastSaved = now
				}
			}
		}
		monitor.view.Store(&healthView{checkpoint: snapshot, rc2: rc2, sampled: true, persisted: persisted, rc2Persisted: rc2Persisted,
			standardMedia: standardMedia, standardMediaPersisted: standardMediaPersisted,
			operations: operations, opsPersisted: opsPersisted})
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

func readHealthBootID() string {
	data, err := os.ReadFile("/proc/sys/kernel/random/boot_id")
	if err != nil {
		return ""
	}
	id := strings.TrimSpace(string(data))
	if len(id) != 36 || id[8] != '-' || id[13] != '-' || id[18] != '-' || id[23] != '-' ||
		!ValidHealthInvocation(strings.ReplaceAll(id, "-", "")) {
		return ""
	}
	return id
}

func observeHealth(previous healthCheckpoint, now time.Time, boot string, components []HealthComponent, agentRestarted bool) (healthCheckpoint, bool) {
	return observeHealthWithPolicy(previous, now, boot, components, agentRestarted, nil)
}

func observeHealthWithPolicy(previous healthCheckpoint, now time.Time, boot string, components []HealthComponent, agentRestarted bool, policy *HealthPolicy) (healthCheckpoint, bool) {
	knownBoot, knownBootAt := previous.LastKnownBootID, previous.LastKnownBootAt
	if knownBoot == "" && previous.BootID != "" {
		// Older checkpoints only kept the most recent boot observation.
		knownBoot, knownBootAt = previous.BootID, previous.ObservedAt
	}
	next := healthCheckpoint{Version: 1, BootID: boot, ObservedAt: now,
		LastKnownBootID: knownBoot, LastKnownBootAt: knownBootAt,
		Components: make([]savedHealthComponent, 0, len(components)),
		History:    append([]HealthEvent(nil), previous.History...), HistoryTruncated: previous.HistoryTruncated}
	if boot != "" {
		next.LastKnownBootID, next.LastKnownBootAt = boot, now
	}
	changed := false
	emit := func(event HealthEvent) {
		next.History = append(next.History, event)
		changed = true
	}
	gap := agentRestarted || (!previous.ObservedAt.IsZero() &&
		(now.Sub(previous.ObservedAt) > 2*healthInterval || now.Before(previous.ObservedAt)))
	if gap {
		reason := "sampling_gap"
		if agentRestarted {
			reason = "agent_resumed"
		}
		emit(HealthEvent{Kind: "observation_gap", ObservedAt: now, PreviousObservedAt: previous.ObservedAt, Reason: reason})
	}
	if knownBoot != "" && boot != "" && knownBoot != boot {
		gap = true
		emit(HealthEvent{Kind: "node_restarted", ObservedAt: now, PreviousObservedAt: knownBootAt, Reason: "linux_boot_id_changed"})
	}
	for _, current := range components {
		var old savedHealthComponent
		for _, candidate := range previous.Components {
			if candidate.Unit == current.Unit {
				old = candidate
				break
			}
		}
		nextComponent := savedHealthComponent{HealthComponent: current}
		nextComponent.ObservedSince = old.ObservedSince
		nextComponent.LastValidAt = old.LastValidAt
		if current.Functional != HealthUnknown {
			nextComponent.LastValidAt = current.ObservedAt
		}
		sameBoot := boot != "" && boot == knownBoot
		restarted := sameBoot && old.LastInvocation != "" && current.InvocationID != "" && old.LastInvocation != current.InvocationID
		if sameBoot || boot == "" {
			nextComponent.LastInvocation = old.LastInvocation
			nextComponent.LastInvocationAt = old.LastInvocationAt
		}
		if boot != "" && current.InvocationID != "" {
			if restarted {
				emit(HealthEvent{Kind: "unit_restarted", Unit: current.Unit, ObservedAt: current.ObservedAt,
					PreviousObservedAt: old.LastInvocationAt, Reason: "systemd_invocation_changed"})
				nextComponent.ObservedSince = current.ObservedAt
			}
			nextComponent.LastInvocation, nextComponent.LastInvocationAt = current.InvocationID, current.ObservedAt
		}
		assessmentChanged := false
		if policy != nil {
			assessment, streak := policy.assess(old, current, gap || restarted || !sameBoot ||
				(old.InvocationID != "" && old.InvocationID != current.InvocationID))
			nextComponent.Assessment, nextComponent.streak = assessment, streak
			switch assessment.Phase {
			case "unmeasured":
				nextComponent.RecoveryPending = old.RecoveryPending
			case "confirmed":
				nextComponent.RecoveryPending = false
			default:
				nextComponent.RecoveryPending = true
			}
			assessmentChanged = old.Assessment != assessment
		}
		rawChanged := old.Unit == "" || old.Process != current.Process || old.Functional != current.Functional || old.Reason != current.Reason
		if rawChanged || assessmentChanged {
			reason := current.Reason
			if !rawChanged {
				reason = "health_assessment_changed"
			}
			emit(HealthEvent{Kind: "state_observed", Unit: current.Unit, ObservedAt: current.ObservedAt,
				PreviousObservedAt: old.ObservedAt, Previous: old.Functional, Current: current.Functional,
				Reason: reason, Assessment: nextComponent.Assessment})
		}
		if rawChanged {
			nextComponent.ObservedSince = current.ObservedAt
		}
		if gap {
			nextComponent.ObservedSince = current.ObservedAt
		}
		next.Components = append(next.Components, nextComponent)
	}
	if excess := len(next.History) - healthHistoryLimit; excess > 0 {
		next.History = append([]HealthEvent(nil), next.History[excess:]...)
		next.HistoryTruncated = true
	}
	return next, changed
}

// Snapshot returns only observed evidence. A restarted collector has a gap until its first pass.
func (monitor *HealthMonitor) Snapshot(now time.Time) HealthSnapshot {
	view := monitor.view.Load()
	state := view.checkpoint
	age := now.Sub(state.ObservedAt)
	stale := !view.sampled || age > healthMaxAge || age < 0
	result := HealthSnapshot{BootID: state.BootID, ObservedAt: state.ObservedAt,
		History: append([]HealthEvent{}, state.History...), HistoryTruncated: state.HistoryTruncated,
		StorageAvailable: view.persisted, Stale: stale}
	if view.operations.Node != "" {
		result.Operations = view.operations.snapshot(view.opsPersisted)
	}
	if stale {
		result.BootID = ""
	}
	if rc2 := view.rc2; len(rc2.Components) != 0 {
		result.Transcoding = &HealthSeries{Components: visibleHealthComponents(rc2.Components, stale),
			History: append([]HealthEvent{}, rc2.History...), HistoryTruncated: rc2.HistoryTruncated,
			StorageAvailable: view.rc2Persisted}
	}
	if monitor.standardMediaEnabled {
		standard := view.standardMedia
		components := visibleHealthComponents(standard.Components, stale)
		if len(components) == 0 {
			components = append(components, HealthComponent{
				Unit: StandardMediaUnit, Process: "unknown", Functional: HealthUnknown, Reason: "awaiting_first_observation",
			})
		}
		result.StandardMedia = &HealthSeries{Components: components,
			History: append([]HealthEvent{}, standard.History...), HistoryTruncated: standard.HistoryTruncated,
			StorageAvailable: view.standardMediaPersisted}
	}
	result.Components = make([]HealthComponent, 0, 2)
	if len(state.Components) == 0 {
		for _, unit := range []string{SignalingUnit, MediaUnit} {
			result.Components = append(result.Components, HealthComponent{
				Unit: unit, Process: "unknown", Functional: HealthUnknown, Reason: "awaiting_first_observation",
			})
		}
		return result
	}
	result.Components = visibleHealthComponents(state.Components, stale)
	return result
}

func visibleHealthComponents(entries []savedHealthComponent, stale bool) []HealthComponent {
	components := make([]HealthComponent, 0, len(entries))
	for _, entry := range entries {
		component := entry.HealthComponent
		if stale {
			component.Process, component.Functional, component.Reason = "unknown", HealthUnknown, "observation_gap"
			component.ObservedSince = time.Time{}
			component.Assessment = HealthAssessment{}
		}
		components = append(components, component)
	}
	return components
}
