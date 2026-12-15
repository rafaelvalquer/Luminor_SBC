package system

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

func TestRC2StatisticsAttribution(t *testing.T) {
	const namespace = "net:[1]"
	instance := rc2Instances[0]
	state := rc2Snapshot{
		load: "loaded", active: "active", sub: "running", mainPID: "42",
		invocation: "1234567890abcdef1234567890abcdef",
	}
	state.statusText = fmt.Sprintf(`{"instance":"reference","pid":42,"ng_port":22230,"path":"/opt/luminor/transcoding-engine/1.0.0-rc.2/reference/lib/libbcg729.so.0","sha256":"%s","version":"1.0.0-rc.2","invocation_id":"%s","network_namespace":"%s"}`,
		instance.digest, state.invocation, namespace)
	for _, tt := range []struct {
		name, ns, raw, result string
		restart, partial      bool
		wantQueries           int
		wantSample, wantStats bool
	}{
		{"ready", namespace, `{"transcoders":[]}`, "ready", false, false, 1, true, true},
		{"partial aggregate", namespace, `{"transcoders":[]}`, "ready", false, true, 1, true, false},
		{"old generation", namespace, `{"transcoders":[]}`, "state_changed", true, false, 1, false, false},
		{"wrong namespace", "net:[2]", `{"transcoders":[]}`, "network_namespace_mismatch", false, false, 0, false, false},
		{"unavailable", namespace, "", "ng_unavailable", false, true, 1, false, false},
		{"null", namespace, "null", "ng_unavailable", false, true, 1, false, false},
	} {
		t.Run(tt.name, func(t *testing.T) {
			reads, queries := 0, 0
			got := observeRC2Statistics(t.Context(), instance, tt.ns, func(_ context.Context, unit string) (rc2Snapshot, error) {
				if unit != instance.unit {
					t.Fatalf("wrong unit: %s", unit)
				}
				reads++
				if tt.restart && reads == 2 {
					restarted := state
					restarted.mainPID = "43"
					return restarted, nil
				}
				return state, nil
			}, func(_ context.Context, port uint16) (media.Statistics, json.RawMessage, error) {
				if port != instance.port {
					t.Fatalf("wrong endpoint port: %d", port)
				}
				queries++
				var err error
				if tt.partial {
					err = errors.New("incomplete statistics")
				}
				return media.Statistics{Sessions: 2}, json.RawMessage(tt.raw), err
			})
			if got.Instance.Status != tt.result || (got.Sample != nil) != tt.wantSample ||
				(got.Statistics != nil) != tt.wantStats || queries != tt.wantQueries {
				t.Fatalf("unexpected observation: %+v, queries=%d", got, queries)
			}
			if got.Statistics != nil && got.Statistics.Sessions != 2 {
				t.Fatalf("statistics were not preserved: %+v", got.Statistics)
			}
		})
	}
}
