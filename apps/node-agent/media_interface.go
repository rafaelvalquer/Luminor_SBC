package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"os/exec"
	"regexp"
	"strings"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

const rtpInterfaceArtifactMarker = "# luminor-requires: nap-rtp-interface-v1"

var rtpInterfaceName = regexp.MustCompile("^[a-z][a-z0-9_-]{0,31}$")

func usesRTPInterface(profile []byte) bool {
	var input struct {
		Trunks []struct {
			MediaInterface json.RawMessage `json:"media_interface"`
		} `json:"trunks"`
	}
	if json.Unmarshal(profile, &input) != nil {
		// Leave malformed or legacy profiles to the compiler's existing checks.
		return false
	}
	for _, trunk := range input.Trunks {
		if len(trunk.MediaInterface) != 0 {
			return true
		}
	}
	return false
}

func readProvisionedRTPInterfaces(ctx context.Context) ([]string, error) {
	const runtime = "/usr/lib/luminor/sbc/rtpengine-runtime.py"
	const standard = "/etc/luminor/sbc/rtpengine-standard.conf"
	const primary = "/etc/luminor/sbc/rtpengine.conf"
	cmd := exec.CommandContext(ctx, "/usr/bin/python3", "-IB", runtime, "--check-standard-pair", standard, primary)
	var output compilerDiagnosticsBuffer
	cmd.Stdout = &output
	if err := cmd.Run(); err != nil {
		return nil, err
	}
	return parseProvisionedRTPInterfaces(output.buffer.Bytes())
}

func parseProvisionedRTPInterfaces(contents []byte) ([]string, error) {
	var inventory struct {
		MediaInterfaces []struct {
			Name string `json:"name"`
		} `json:"media_interfaces"`
	}
	if len(contents) > configuration.MaxCompilerDiagnosticsBytes ||
		json.Unmarshal(contents, &inventory) != nil || len(inventory.MediaInterfaces) > 16 {
		return nil, errors.New("invalid installed Standard/W2 RTP interface inventory")
	}
	seen := make(map[string]bool, len(inventory.MediaInterfaces))
	names := make([]string, 0, len(inventory.MediaInterfaces))
	for _, item := range inventory.MediaInterfaces {
		if !rtpInterfaceName.MatchString(item.Name) || seen[item.Name] {
			return nil, errors.New("invalid installed Standard/W2 RTP interface name")
		}
		seen[item.Name] = true
		names = append(names, item.Name)
	}
	return names, nil
}

func checkRTPInterfacesArtifact(artifact []byte, installed []string) bool {
	want := rtpInterfaceArtifactMarker + " " + strings.Join(installed, ",")
	found := false
	for line := range bytes.SplitSeq(artifact, []byte{'\n'}) {
		line = bytes.TrimSpace(line)
		if !bytes.HasPrefix(line, []byte(rtpInterfaceArtifactMarker)) {
			continue
		}
		if len(installed) == 0 || found || string(line) != want {
			return false
		}
		found = true
	}
	return found == (len(installed) != 0)
}
