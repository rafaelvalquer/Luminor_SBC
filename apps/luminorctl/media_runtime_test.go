package main

import (
	"bytes"
	"encoding/json"
	"net/netip"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
)

func TestMediaRuntimeForwarding(t *testing.T) {
	for _, tt := range []struct {
		name, counters, mode string
		kernel               bool
		available            bool
	}{
		{"idle", `"media_userspace":0,"media_kernel":0,"media_mixed":0`, "idle", false, true},
		{"userspace", `"media_userspace":2,"media_kernel":0,"media_mixed":0`, "userspace", false, true},
		{"kernel", `"media_userspace":0,"media_kernel":1,"media_mixed":0`, "kernel", true, true},
		{"both", `"media_userspace":1,"media_kernel":1,"media_mixed":0`, "mixed", true, true},
		{"mixed", `"media_userspace":0,"media_kernel":0,"media_mixed":1`, "mixed", true, true},
		{"missing", `"media_userspace":0,"media_kernel":0`, "unknown", false, false},
		{"invalid", `"media_userspace":0,"media_kernel":-1,"media_mixed":0`, "unknown", false, false},
	} {
		t.Run(tt.name, func(t *testing.T) {
			data := json.RawMessage(`{"currentstatistics":{` + tt.counters + `},"interfaces":[]}`)
			got := decodeMediaRuntime(data)
			if got == nil || got.ProcessingMode != tt.mode || got.Interfaces == nil {
				t.Fatalf("unexpected snapshot: %+v", got)
			}
			kernel := got.KernelForwardingObserved
			if (kernel != nil) != tt.available || kernel != nil && *kernel != tt.kernel {
				t.Fatalf("unexpected kernel evidence: %v", kernel)
			}
		})
	}
}

func TestMediaRuntimeInterfaces(t *testing.T) {
	data := json.RawMessage(`{
		"currentstatistics":{},
		"interfaces":[
			{"name":"public","address":"192.0.2.10","ports":{"min":30000,"max":30019,"used":2,"free":18,"totals":20}},
			{"name":"private","address":"2001:db8::2","ports":{"min":30000,"max":30019,"used":21,"free":0,"totals":20}}
		]
	}`)
	view := decodeMediaRuntime(data)
	if view == nil || len(view.Interfaces) != 2 {
		t.Fatalf("unexpected interfaces: %+v", view)
	}
	pool := view.Interfaces[0].PortPool
	if pool == nil || *pool.Used != 2 || *pool.Free != 18 || *pool.Total != 20 || view.Interfaces[1].PortPool != nil {
		t.Fatalf("incorrect port pool: %+v", view.Interfaces)
	}
	invalid := json.RawMessage(`{"interfaces":[{"name":"x","address":"hostname"}]}`)
	if got := decodeMediaRuntime(invalid); got == nil || got.Interfaces != nil {
		t.Fatalf("invalid address accepted: %+v", got)
	}
}

func TestMediaBindingsInLocalInventory(t *testing.T) {
	interfaces := []mediaInterface{
		{Name: "public", Address: netip.MustParseAddr("::ffff:192.0.2.10")},
		{Name: "private", Address: netip.MustParseAddr("2001:db8::2")},
	}
	report := localNetwork{}
	report.fillMediaBindings(interfaces)
	if len(report.MediaBindings) != 2 || report.MediaBindings[0].InLocalInventory != nil {
		t.Fatalf("unavailable inventory should be unknown: %+v", report)
	}
	report.Interfaces = &network.Inventory{
		Interfaces: []network.Interface{{Name: "eth0", Addresses: []network.Address{{Address: "192.0.2.10"}}}},
	}
	report.fillMediaBindings(interfaces)
	if first, second := report.MediaBindings[0], report.MediaBindings[1]; first.InLocalInventory == nil ||
		!*first.InLocalInventory || second.InLocalInventory == nil || *second.InLocalInventory {
		t.Fatalf("unexpected binding comparison: %+v", report.MediaBindings)
	}
}

func TestMediaRuntimeTextQuotesAddressZone(t *testing.T) {
	ip := netip.MustParseAddr("fe80::1").WithZone("fixture\x1b")
	var out bytes.Buffer
	renderMediaRuntime(&out, &mediaRuntime{
		Interfaces:     []mediaInterface{{Name: "local", Address: ip}},
		ProcessingMode: "idle",
	})
	if bytes.ContainsRune(out.Bytes(), '\x1b') || !bytes.Contains(out.Bytes(), []byte(`fe80::1%fixture\x1b`)) {
		t.Fatalf("address zone was not quoted: %q", out.String())
	}
}

func TestAssessMediaRuntime(t *testing.T) {
	free := uint64(1)
	full := uint64(0)
	for _, tt := range []struct {
		name    string
		stats   *media.Statistics
		runtime *mediaRuntime
		want    string
	}{
		{name: "NG unavailable", want: "UNKNOWN"},
		{name: "aggregate only", stats: &media.Statistics{}, want: "UNKNOWN"},
		{
			name:    "valid idle sample",
			stats:   &media.Statistics{},
			runtime: &mediaRuntime{ProcessingMode: "idle", Interfaces: []mediaInterface{{PortPool: &mediaPortPool{Free: &free}}}},
			want:    "PASS",
		},
		{
			name:    "interfaces without pools",
			stats:   &media.Statistics{},
			runtime: &mediaRuntime{ProcessingMode: "userspace", Interfaces: []mediaInterface{{}}},
			want:    "UNKNOWN",
		},
		{
			name:    "missing forwarding counters",
			stats:   &media.Statistics{},
			runtime: &mediaRuntime{ProcessingMode: "unknown", Interfaces: []mediaInterface{{PortPool: &mediaPortPool{Free: &free}}}},
			want:    "UNKNOWN",
		},
		{
			name: "saturation confirmed despite partial sample",
			runtime: &mediaRuntime{ProcessingMode: "unknown", Interfaces: []mediaInterface{
				{Name: "incomplete"},
				{Name: "full", Address: netip.MustParseAddr("127.0.0.1"), PortPool: &mediaPortPool{Free: &full}},
			}},
			want: "WARN",
		},
	} {
		t.Run(tt.name, func(t *testing.T) {
			state, evidence, reason := assessMediaRuntime(tt.stats, tt.runtime)
			if state != tt.want || reason == "" || (evidence == nil) != (tt.stats == nil && tt.runtime == nil) {
				t.Fatalf("unexpected diagnosis: %s / %v / %q", state, evidence, reason)
			}
		})
	}
}
