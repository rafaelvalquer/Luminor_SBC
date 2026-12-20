package routingtrace

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestAttemptConfigurationProvenance(t *testing.T) {
	historical := `{"attempt":1,"observed_us":1800000000000042,"ingress":"pbx","route":"legacy-1","strategy":"direct","next_hop_host":"192.0.2.25","next_hop_port":5061}`
	var old Attempt
	if err := json.Unmarshal([]byte(historical), &old); err != nil || !old.Valid() {
		t.Fatalf("historical attempt rejected (%v)", err)
	}
	if data, err := json.Marshal(old); err != nil || string(data) != historical {
		t.Fatalf("historical attempt changed: %s (%v)", data, err)
	}
	digest := strings.Repeat("ab", 32)
	for _, tt := range []struct {
		name, trunk, hash string
		valid             bool
	}{
		{"historical", "", "", true},
		{"selected trunk", "operator_1", digest, true},
		{"unknown trunk", "", digest, true},
		{"trunk without configuration", "operator_1", "", false},
		{"unexpected sentinel in JSON", "-", digest, false},
		{"invalid trunk", "with space", digest, false},
		{"oversized trunk", strings.Repeat("a", 65), digest, false},
		{"uppercase digest", "", strings.ToUpper(digest), false},
		{"short digest", "", digest[:63], false},
		{"nonhex digest", "", strings.Repeat("g", 64), false},
	} {
		t.Run(tt.name, func(t *testing.T) {
			attempt := old
			attempt.EgressTrunk, attempt.ProfileSHA256 = tt.trunk, tt.hash
			if attempt.Valid() != tt.valid {
				t.Fatalf("attempt validity mismatch, want %v", tt.valid)
			}
		})
	}
}
