//go:build linux

package main

import (
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

func TestReplaceRestoredConfigChecksRetentionBeforeRename(t *testing.T) {
	const marker = "# luminor-requires: b2b-setup-retention-v1"
	const active = "active configuration\n"
	for _, test := range []struct {
		name           string
		previous       string
		launcherStatus string
		wantStatus     int
	}{
		{"legacy does not require the new mode", "legacy configuration\n", "2", 0},
		{"compatible launcher receives the staged revision", marker + "\n", "0", 0},
		{"launcher rejects the installed pair", marker + "\n", "69", 69},
		{"retention directive without marker still requires preflight", "modparam(\"b2b_logic\", \"setup_retention\", 1)\n", "69", 69},
		{"older launcher has no capability check", marker + "\n", "2", 2},
		{"compatible launcher approves Opus v3", configuration.FixedOpusV3Marker + "\n", "0", 0},
		{"older launcher refuses Opus v3 before rename", configuration.FixedOpusV3Marker + "\n", "2", 2},
	} {
		t.Run(test.name, func(t *testing.T) {
			folder := t.TempDir()
			staged := filepath.Join(folder, "staged.cfg")
			destination := filepath.Join(folder, "active.cfg")
			launcher := filepath.Join(folder, "opensips-runtime.sh")
			for path, text := range map[string]string{staged: test.previous, destination: active} {
				if err := os.WriteFile(path, []byte(text), 0600); err != nil {
					t.Fatal(err)
				}
			}
			check := "setup-retention"
			pattern := `^# luminor-requires: b2b-setup-retention-v1$|^modparam\(.*"setup_retention"`
			if strings.Contains(test.previous, configuration.FixedOpusV3Marker) {
				check, pattern = "opus-v3", "^"+configuration.FixedOpusV3Marker+"$"
			}
			script := `#!/bin/sh
set -eu
test "$1" = --check-` + check + `-artifact
test "$2" = "${0%/*}/staged.cfg"
grep -Eq '` + pattern + `' "$2"
grep -Fxq 'active configuration' "${0%/*}/active.cfg"
exit ` + test.launcherStatus + "\n"
			if err := os.WriteFile(launcher, []byte(script), 0700); err != nil {
				t.Fatal(err)
			}

			err := replaceRestoredConfig(staged, destination, []byte(test.previous), launcher)
			expected := test.previous
			if test.wantStatus != 0 {
				var exitErr *exec.ExitError
				if !errors.As(err, &exitErr) || exitErr.ExitCode() != test.wantStatus {
					t.Fatalf("expected launcher status %d, got %v", test.wantStatus, err)
				}
				if data, readErr := os.ReadFile(staged); readErr != nil || string(data) != test.previous {
					t.Fatalf("staged revision changed on refusal: %q, %v", data, readErr)
				}
				expected = active
			} else if err != nil {
				t.Fatal(err)
			}
			if data, readErr := os.ReadFile(destination); readErr != nil || string(data) != expected {
				t.Fatalf("active configuration = %q, %v, want %q", data, readErr, expected)
			}
		})
	}
}

func TestRestoreRequiresExplicitCapabilityBeforeRename(t *testing.T) {
	for _, test := range []struct {
		name, marker, check, result string
		ok                          bool
	}{
		{"ladder confirmed", ladderV2Requirement, "ladder-b2", `printf 'b2\n'`, true},
		{"ladder lacks confirmation", ladderV2Requirement, "ladder-b2", "exit 0", false},
		{"ladder incompatible", ladderV2Requirement, "ladder-b2", "exit 69", false},
		{"affinity confirmed", routingR4Requirement, "routing-r4", `printf 'r4\n'`, true},
		{"affinity lacks confirmation", routingR4Requirement, "routing-r4", "exit 0", false},
		{"affinity incompatible", routingR4Requirement, "routing-r4", `printf 'r3\n'`, false},
	} {
		t.Run(test.name, func(t *testing.T) {
			dir := t.TempDir()
			launcher := filepath.Join(dir, "launcher")
			staged := filepath.Join(dir, "staged")
			active := filepath.Join(dir, "active")
			previous := []byte(test.marker + "\n")
			script := "#!/bin/sh\nset -eu\ntest \"$1\" = --check-" + test.check + "-artifact\n" + test.result + "\n"
			for path, contents := range map[string][]byte{staged: previous, active: []byte("old"), launcher: []byte(script)} {
				if err := os.WriteFile(path, contents, 0700); err != nil {
					t.Fatal(err)
				}
			}
			if err := replaceRestoredConfig(staged, active, previous, launcher); (err == nil) != test.ok {
				t.Fatalf("unexpected replacement result: %v", err)
			}
			want := "old"
			if test.ok {
				want = string(previous)
			}
			if actual, err := os.ReadFile(active); err != nil || string(actual) != want {
				t.Fatalf("active config = %q, %v; want %q", actual, err, want)
			}
		})
	}
}

func TestRestoreFixedG722RequiresExplicitCapabilityBeforeRename(t *testing.T) {
	const old = "active configuration\n"
	for _, test := range []struct {
		name, previous, result string
		ok                     bool
	}{
		{"confirmed", configuration.FixedG722V5Marker, `printf 'g722-v5\n'`, true},
		{"Opus and G.722", configuration.FixedOpusV3Marker + "\n" + configuration.FixedG722V5Marker, `printf 'g722-v5\n'`, true},
		{"legacy wrapper succeeds silently", configuration.FixedG722V5Marker, "exit 0", false},
		{"v4 launcher refuses", configuration.FixedG722V5Marker, "exit 69", false},
	} {
		t.Run(test.name, func(t *testing.T) {
			dir := t.TempDir()
			launcher, staged, active := filepath.Join(dir, "launcher"), filepath.Join(dir, "staged"), filepath.Join(dir, "active")
			previous := test.previous + "\n"
			script := `#!/bin/sh
set -eu
test "$2" = "${0%/*}/staged"
grep -Fxq 'active configuration' "${0%/*}/active"
case "$1" in
    --check-opus-v3-artifact) grep -Fxq '` + configuration.FixedOpusV3Marker + `' "$2"; exit 0 ;;
    --check-g722-v5-artifact) grep -Fxq '` + configuration.FixedG722V5Marker + `' "$2"; ` + test.result + ` ;;
    *) exit 2 ;;
esac
`
			for path, contents := range map[string]string{staged: previous, active: old, launcher: script} {
				if err := os.WriteFile(path, []byte(contents), 0700); err != nil {
					t.Fatal(err)
				}
			}
			if err := replaceRestoredConfig(staged, active, []byte(previous), launcher); (err == nil) != test.ok {
				t.Fatalf("unexpected replacement result: %v", err)
			}
			want := old
			if test.ok {
				want = previous
			} else if data, err := os.ReadFile(staged); err != nil || string(data) != previous {
				t.Fatalf("staged revision changed on refusal: %q, %v", data, err)
			}
			if got, err := os.ReadFile(active); err != nil || string(got) != want {
				t.Fatalf("active config = %q, %v; want %q", got, err, want)
			}
		})
	}
}

func TestRestoreRoutingR3RequiresExplicitCapabilityBeforeRename(t *testing.T) {
	old := []byte(routingR2Requirement + "\n")
	for _, test := range []struct {
		name, artifact, result string
		ok                     bool
	}{
		{"launcher confirmed", routingR3Requirement, `printf 'r3\n'`, true},
		{"older launcher", routingR3Requirement, "exit 2", false},
		{"no explicit confirmation", routingR3Requirement, "exit 0", false},
		{"emitter without marker", routingR3Emitter + `fixture");`, "exit 69", false},
	} {
		t.Run(test.name, func(t *testing.T) {
			dir := t.TempDir()
			launcher, staged, active := filepath.Join(dir, "launcher"), filepath.Join(dir, "staged"), filepath.Join(dir, "active")
			previous := []byte(test.artifact + "\n")
			script := "#!/bin/sh\nset -eu\ntest \"$1\" = --check-routing-r3-artifact\n" +
				"test \"$2\" = \"${0%/*}/staged\"\n" + test.result + "\n"
			for path, contents := range map[string][]byte{staged: previous, active: old, launcher: []byte(script)} {
				if err := os.WriteFile(path, contents, 0700); err != nil {
					t.Fatal(err)
				}
			}
			if err := replaceRestoredConfig(staged, active, previous, launcher); (err == nil) != test.ok {
				t.Fatalf("unexpected replacement result: %v", err)
			}
			want := old
			if test.ok {
				want = previous
			}
			if got, err := os.ReadFile(active); err != nil || string(got) != string(want) {
				t.Fatalf("active config = %q, %v; want %q", got, err, want)
			}
		})
	}
}

func TestRestoreMediaM3RequiresExplicitCapabilityBeforeRename(t *testing.T) {
	full := mediaCodecRequirement + "\n" + mediaCodecParameter
	for _, test := range []struct {
		name, artifact, result string
		ok                     bool
	}{
		{"launcher confirms m3", full, `printf 'm3\n'`, true},
		{"older launcher", full, "exit 2", false},
		{"installed collector lacks m3", full, "exit 69", false},
		{"missing confirmation", full, "exit 0", false},
		{"wrong capability", full, `printf 'r3\n'`, false},
		{"marker alone", mediaCodecRequirement, `printf 'm3\n'`, false},
		{"parameter alone", mediaCodecParameter, `printf 'm3\n'`, false},
		{"legacy artifact", testRoutingSubscription, "exit 2", true},
	} {
		t.Run(test.name, func(t *testing.T) {
			dir := t.TempDir()
			launcher := filepath.Join(dir, "launcher")
			staged := filepath.Join(dir, "staged")
			active := filepath.Join(dir, "active")
			previous := []byte(test.artifact + "\n")
			old := []byte("old\n")
			script := "#!/bin/sh\nset -eu\ntest \"$1\" = --check-media-m3-offline-artifact\n" +
				"test \"$2\" = \"${0%/*}/staged\"\n" + test.result + "\n"
			for path, contents := range map[string][]byte{staged: previous, active: old, launcher: []byte(script)} {
				if err := os.WriteFile(path, contents, 0700); err != nil {
					t.Fatal(err)
				}
			}
			if err := replaceRestoredConfig(staged, active, previous, launcher); (err == nil) != test.ok {
				t.Fatalf("unexpected replacement result: %v", err)
			}
			want := old
			if test.ok {
				want = previous
			}
			if got, err := os.ReadFile(active); err != nil || string(got) != string(want) {
				t.Fatalf("active config = %q, %v; want %q", got, err, want)
			}
		})
	}
}

func TestRestoreMediaMF1RequiresExplicitOfflineCapabilityBeforeRename(t *testing.T) {
	full := mediaRefusalRequirement + "\n" + mediaRefusalParameter
	combined := full + "\n" + mediaCodecRequirement + "\n" + mediaCodecParameter
	const m3Probe = "--check-media-m3-offline-artifact\n"
	const mf1Probe = "--check-media-mf1-offline-artifact\n"
	for _, test := range []struct {
		name, artifact, result, wantProbes string
		ok                                 bool
	}{
		{"compatible launcher", full, `printf 'mf1\n'`, mf1Probe, true},
		{"older launcher", full, "exit 2", mf1Probe, false},
		{"no confirmation", full, "exit 0", mf1Probe, false},
		{"wrong capability", full, `printf 'm3\n'`, mf1Probe, false},
		{"marker alone", mediaRefusalRequirement, `printf 'mf1\n'`, "", false},
		{"parameter alone", mediaRefusalParameter, `printf 'mf1\n'`, "", false},
		{"both compatible", combined, `printf 'mf1\n'`, m3Probe + mf1Probe, true},
		{"m3 succeeds but mf1 fails", combined, "exit 69", m3Probe + mf1Probe, false},
		{"legacy artifact", testRoutingSubscription, "exit 2", "", true},
	} {
		t.Run(test.name, func(t *testing.T) {
			dir := t.TempDir()
			launcher := filepath.Join(dir, "launcher")
			staged := filepath.Join(dir, "staged")
			active := filepath.Join(dir, "active")
			probes := filepath.Join(dir, "probes")
			previous, old := []byte(test.artifact+"\n"), []byte("old\n")
			script := "#!/bin/sh\nset -eu\ntest \"$2\" = \"${0%/*}/staged\"\n" +
				"printf '%s\\n' \"$1\" >>\"${0%/*}/probes\"\n" +
				"case \"$1\" in\n" +
				"--check-media-m3-offline-artifact) printf 'm3\\n' ;;\n" +
				"--check-media-mf1-offline-artifact) " + test.result + " ;;\n" +
				"*) exit 2 ;;\nesac\n"
			for path, contents := range map[string][]byte{staged: previous, active: old, launcher: []byte(script), probes: nil} {
				if err := os.WriteFile(path, contents, 0700); err != nil {
					t.Fatal(err)
				}
			}
			if err := replaceRestoredConfig(staged, active, previous, launcher); (err == nil) != test.ok {
				t.Fatalf("unexpected replacement result: %v", err)
			}
			want := old
			if test.ok {
				want = previous
			}
			if got, err := os.ReadFile(active); err != nil || string(got) != string(want) {
				t.Fatalf("active config = %q, %v; want %q", got, err, want)
			}
			if got, err := os.ReadFile(probes); err != nil || string(got) != test.wantProbes {
				t.Fatalf("launcher probes = %q, %v; want %q", got, err, test.wantProbes)
			}
		})
	}
}
