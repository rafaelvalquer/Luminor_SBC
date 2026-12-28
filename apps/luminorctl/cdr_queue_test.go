package main

import (
	"strings"
	"testing"
)

func TestAssessCDRQueue(t *testing.T) {
	const sample = `# TYPE luminor_sbc_cdr_spool_pending_events gauge
luminor_sbc_cdr_spool_pending_events 1
luminor_sbc_cdr_spool_pending_bytes 32
luminor_sbc_cdr_spool_limit_events 4
luminor_sbc_cdr_spool_limit_bytes 64
`
	for _, tc := range []struct {
		name, from, to, suffix, want string
	}{
		{name: "below limits", want: "PASS"},
		{name: "event limit", from: "pending_events 1", to: "pending_events 4", want: "FAIL"},
		{name: "byte limit", from: "pending_bytes 32", to: "pending_bytes 64", want: "FAIL"},
		{name: "exceeds limit", from: "pending_bytes 32", to: "pending_bytes 65", want: "UNKNOWN"},
		{name: "missing metric", from: "luminor_sbc_cdr_spool_pending_bytes 32", want: "UNKNOWN"},
		{name: "duplicate", suffix: "luminor_sbc_cdr_spool_pending_bytes 32\n", want: "UNKNOWN"},
		{name: "journal replay down", suffix: "luminor_sbc_cdr_journal_replay_up 0\n", want: "WARN"},
		{name: "invalid replay state", suffix: "luminor_sbc_cdr_journal_replay_up 2\n", want: "UNKNOWN"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			data := sample
			if tc.from != "" {
				data = strings.Replace(data, tc.from, tc.to, 1)
			}
			status, evidence, _ := assessCDRQueue([]byte(data + tc.suffix))
			if status != tc.want || (status == "UNKNOWN") != (evidence == nil) {
				t.Fatalf("status=%s evidence=%+v", status, evidence)
			}
		})
	}
}
