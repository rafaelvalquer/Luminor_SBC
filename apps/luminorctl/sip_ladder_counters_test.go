package main

import (
	"encoding/json"
	"fmt"
	"strconv"
	"strings"
	"testing"
	"time"
)

func TestAssessSIPLadderCounters(t *testing.T) {
	now := time.Now().UTC().Truncate(time.Microsecond)
	entry := func(at time.Time, counters string) string {
		data, err := json.Marshal(map[string]string{
			"MESSAGE":              "2026/12/15 12:00:00 " + sipLadderCounterMessage + counters,
			"__REALTIME_TIMESTAMP": strconv.FormatInt(at.UnixMicro(), 10),
		})
		if err != nil {
			t.Fatal(err)
		}
		return string(data)
	}
	const counters = "stored=30 invalid=0 queue_full=%d trace_limit=0 identity_rejected=0 persist_errors=0 prune_errors=0 pruned=0"
	old := entry(now.Add(-61*time.Second), fmt.Sprintf(counters, 2))
	normal := entry(now.Add(-time.Second), fmt.Sprintf(counters, 2))
	pressure := entry(now.Add(-time.Second), fmt.Sprintf(counters, 3))
	currentCollector := entry(now.Add(-time.Second), fmt.Sprintf(counters, 2)+" profile_skipped=9")
	for _, tc := range []struct {
		name, data, status string
		delta              uint64
	}{
		{"first sample only", normal, "UNKNOWN", 0},
		{"historical pressure", normal + "\n" + old, "PASS", 0},
		{"current collector", currentCollector + "\n" + old, "PASS", 0},
		{"new pressure", pressure + "\n" + old, "WARN", 1},
		{"regression", normal + "\n" + pressure, "UNKNOWN", 0},
		{"counter reset", normal + "\n" + entry(now.Add(-61*time.Second), fmt.Sprintf(counters, 3)), "UNKNOWN", 0},
		{"stale", entry(now.Add(-91*time.Second), fmt.Sprintf(counters, 2)), "UNKNOWN", 0},
		{"malformed", strings.Replace(normal, "stored=30", "stored=invalid", 1), "UNKNOWN", 0},
		{"unrecognized trailing field", entry(now, fmt.Sprintf(counters, 2)+" marker=private"), "UNKNOWN", 0},
		{"malformed profile count", entry(now, fmt.Sprintf(counters, 2)+" profile_skipped=private"), "UNKNOWN", 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			status, observed, _ := assessSIPLadderCounters([]byte(tc.data), now)
			if status != tc.status {
				t.Fatalf("status=%s want=%s", status, tc.status)
			}
			if status == "PASS" || status == "WARN" {
				evidence := observed.(sipLadderEvidence)
				if evidence.Delta["queue_full"] != tc.delta || len(evidence.Totals) != len(sipLadderCounterNames) {
					t.Fatalf("unexpected delta: %+v", observed)
				}
			}
		})
	}
}
