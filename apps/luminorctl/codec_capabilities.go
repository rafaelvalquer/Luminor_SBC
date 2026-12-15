package main

import (
	"context"
	"regexp"
	"strings"
	"time"
)

const debianRTPengine = "/usr/bin/rtpengine"

type codecCapability struct {
	Codec   string `json:"codec"`
	Support string `json:"support"`
}

type codecBuild struct {
	Binary         string            `json:"binary"`
	PackageVersion string            `json:"package_version,omitempty"`
	Capabilities   []codecCapability `json:"capabilities"`
}

var codecName = regexp.MustCompile(`^[A-Za-z0-9_.+-]{1,40}$`)

func debianCodecBuild(ctx context.Context) (*codecBuild, []string) {
	probe, stop := context.WithTimeout(ctx, 600*time.Millisecond)
	out, err := localCommand(probe, 8<<10, debianRTPengine, "--config-file=none", "--codecs")
	stop()
	if err != nil {
		return nil, nil
	}
	capabilities, available := parseCodecCapabilities(string(out))
	if len(capabilities) == 0 {
		return nil, nil
	}
	build := &codecBuild{Binary: debianRTPengine, Capabilities: capabilities}
	versionProbe, stopVersion := context.WithTimeout(ctx, 350*time.Millisecond)
	defer stopVersion()
	out, err = localCommand(versionProbe, 128, "/usr/bin/dpkg-query", "-W", "-f=${Version}", "rtpengine-daemon")
	if err == nil {
		build.PackageVersion = strings.TrimSpace(string(out))
	}
	return build, available
}

func probeLocalCodecs(ctx context.Context) (string, any, string) {
	build, available := debianCodecBuild(ctx)
	if build == nil {
		return "UNKNOWN", nil, "Capacidades do binário local do RTPengine indisponíveis"
	}
	evidence := struct {
		Build     *codecBuild `json:"local_build"`
		Available []string    `json:"available"`
	}{build, available}
	if len(available) == 0 {
		return "WARN", evidence, "Inventário local sem codec com codificação e decodificação verificadas"
	}
	return "PASS", evidence, "Capacidades do binário local observadas"
}

func parseCodecCapabilities(text string) ([]codecCapability, []string) {
	var capabilities []codecCapability
	available := make([]string, 0)
	seen := make(map[string]bool)
	for line := range strings.SplitSeq(text, "\n") {
		name, raw, ok := strings.Cut(line, ":")
		name = strings.TrimSpace(name)
		if !ok || !codecName.MatchString(name) || seen[name] {
			continue
		}
		var support string
		switch strings.TrimSpace(raw) {
		case "fully supported":
			support = "encode_decode"
		case "supported for decoding only":
			support = "decode_only"
		case "supported for encoding only":
			support = "encode_only"
		case "codec supported but lacks RTP definition":
			support = "no_rtp_definition"
		case "not supported":
			support = "unsupported"
		default:
			continue
		}
		seen[name] = true
		capabilities = append(capabilities, codecCapability{Codec: name, Support: support})
		if support == "encode_decode" {
			available = append(available, name)
		}
	}
	return capabilities, available
}
