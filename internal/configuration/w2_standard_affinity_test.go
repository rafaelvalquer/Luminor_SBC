package configuration

import (
	"os"
	"testing"
)

func TestW2StandardAffinityEnabled(t *testing.T) {
	const env = "LUMINOR_W2_STANDARD_AFFINITY"
	for _, tc := range []struct {
		name         string
		selection    string
		unset        bool
		deferred     string
		ngIdentity   bool
		negotiatedV5 bool
		want         bool
		rejected     bool
	}{
		{name: "unset with W2 available", unset: true, deferred: "1", ngIdentity: true, negotiatedV5: true},
		{name: "disabled", selection: "0"},
		{name: "enabled", selection: "1", deferred: "1", ngIdentity: true, negotiatedV5: true, want: true},
		{name: "empty selection", rejected: true},
		{name: "invalid selection", selection: "true", rejected: true},
		{name: "W2 deferred inactive", selection: "1", deferred: "0", ngIdentity: true, negotiatedV5: true, rejected: true},
		{name: "NG identity unavailable", selection: "1", deferred: "1", negotiatedV5: true, rejected: true},
		{name: "negotiated-v5 unavailable", selection: "1", deferred: "1", ngIdentity: true, rejected: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Setenv(env, tc.selection)
			if tc.unset {
				if err := os.Unsetenv(env); err != nil {
					t.Fatal(err)
				}
			}
			t.Setenv("LUMINOR_RTCP_W2_DEFERRED", tc.deferred)
			got, err := W2StandardAffinityEnabled(tc.ngIdentity, tc.negotiatedV5)
			if got != tc.want || (err != nil) != tc.rejected {
				t.Fatalf("W2StandardAffinityEnabled = %t, %v; want %t, rejected = %t", got, err, tc.want, tc.rejected)
			}
		})
	}
}
