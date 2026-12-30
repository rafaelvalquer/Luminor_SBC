package system

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"strconv"
	"strings"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

const rc2Version = "1.0.0-rc.2"

const (
	RC2StandardUnit  = "luminor-sbc-media-rc2@reference.service"
	RC2OptimizedUnit = "luminor-sbc-media-rc2@optimized.service"
)

var rc2Instances = [...]rc2Instance{
	{"standard", "reference", RC2StandardUnit, 22230, "d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d"},
	{"luminor_optimized", "optimized", RC2OptimizedUnit, 22231, "0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b"},
}

type rc2Instance struct {
	engine, variant, unit string
	port                  uint16
	digest                string
}

type TranscodingInstance struct {
	Engine          string `json:"engine"`
	Unit            string `json:"unit"`
	Load            string `json:"load_state,omitempty"`
	Active          string `json:"active_state,omitempty"`
	Status          string `json:"status"`
	StartupVerified bool   `json:"startup_verified"`
	Version         string `json:"version,omitempty"`
	LibraryPath     string `json:"library_path,omitempty"`
	LibrarySHA256   string `json:"library_sha256,omitempty"`
	running         bool
	invocation      string
	unitFileState   string
}

type TranscodingReport struct {
	Instances []TranscodingInstance `json:"instances"`
}

type rc2Snapshot struct {
	load, active, sub, mainPID, invocation, statusText, unitFileState string
}

func readRC2Unit(ctx context.Context, unit string) (rc2Snapshot, error) {
	output, err := exec.CommandContext(ctx, "/usr/bin/systemctl", "show", "--no-pager",
		"--property=LoadState,ActiveState,SubState,MainPID,InvocationID,StatusText,UnitFileState", "--", unit).Output()
	if err != nil {
		return rc2Snapshot{}, err
	}
	fields := make(map[string]string)
	for line := range strings.SplitSeq(string(output), "\n") {
		key, value, ok := strings.Cut(line, "=")
		if ok {
			fields[key] = value
		}
	}
	if fields["LoadState"] == "" || fields["ActiveState"] == "" {
		return rc2Snapshot{}, errors.New("incomplete systemd state")
	}
	return rc2Snapshot{
		load: fields["LoadState"], active: fields["ActiveState"], sub: fields["SubState"],
		mainPID: fields["MainPID"], invocation: fields["InvocationID"], statusText: fields["StatusText"], unitFileState: fields["UnitFileState"],
	}, nil
}

func (instance rc2Instance) verifiedStartup(snapshot rc2Snapshot) (string, string) {
	var startup struct {
		Variant          string `json:"instance"`
		PID              int    `json:"pid"`
		Port             uint16 `json:"ng_port"`
		Invocation       string `json:"invocation_id"`
		Path             string `json:"path"`
		SHA256           string `json:"sha256"`
		Version          string `json:"version"`
		NetworkNamespace string `json:"network_namespace"`
	}
	path := "/opt/luminor/transcoding-engine/" + rc2Version + "/" + instance.variant + "/lib/libbcg729.so.0"
	if len(snapshot.statusText) > 512 || json.Unmarshal([]byte(snapshot.statusText), &startup) != nil ||
		len(snapshot.invocation) != 32 || startup.Invocation != snapshot.invocation ||
		startup.PID < 2 || strconv.Itoa(startup.PID) != snapshot.mainPID ||
		startup.Variant != instance.variant || startup.Port != instance.port ||
		startup.Path != path || startup.SHA256 != instance.digest || startup.Version != rc2Version {
		return "", ""
	}
	return path, startup.NetworkNamespace
}

func inspectRC2(ctx context.Context, instance rc2Instance, namespace string,
	readUnit func(context.Context, string) (rc2Snapshot, error), ping func(context.Context, uint16) error,
) TranscodingInstance {
	report := TranscodingInstance{Engine: instance.engine, Unit: instance.unit}
	state, err := readUnit(ctx, report.Unit)
	if err != nil {
		report.Status = "status_unavailable"
		return report
	}
	report.Load, report.Active, report.unitFileState = state.load, state.active, state.unitFileState
	switch {
	case state.load == "not-found":
		report.Status = "not_installed"
	case state.load != "loaded" || state.active != "active" || state.sub != "running":
		report.Status = "not_running"
	default:
		report.running, report.invocation = true, state.invocation
		path, processNamespace := instance.verifiedStartup(state)
		if path == "" {
			report.Status = "startup_unverified"
			return report
		}
		if namespace == "" || processNamespace != namespace {
			report.Status = "network_namespace_mismatch"
			return report
		}
		pingErr := ping(ctx, instance.port)
		after, err := readUnit(ctx, report.Unit)
		if err != nil || after != state {
			report.Status = "state_changed"
			if err != nil {
				report.Status = "status_unavailable"
			}
			report.running, report.invocation = false, ""
			return report
		}
		report.StartupVerified = true
		report.Version, report.LibraryPath, report.LibrarySHA256 = rc2Version, path, instance.digest
		report.Status = "ready"
		if pingErr != nil {
			report.Status = "ng_unavailable"
		}
	}
	return report
}

func InspectTranscoding(ctx context.Context) TranscodingReport {
	namespace, _ := os.Readlink("/proc/self/ns/net")
	report := TranscodingReport{Instances: make([]TranscodingInstance, 0, len(rc2Instances))}
	for _, instance := range rc2Instances {
		report.Instances = append(report.Instances, inspectRC2(ctx, instance, namespace, readRC2Unit, media.PingLoopback))
	}
	return report
}
