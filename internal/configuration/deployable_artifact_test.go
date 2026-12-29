package configuration

import (
	"errors"
	"testing"
)

func TestCheckDeployableArtifact(t *testing.T) {
	tests := []struct {
		name string
		cfg  string
		want error
	}{
		{"ordinary revision", "socket=udp:127.0.0.1:15060\n", nil},
		{"RC.2 draft", "# luminor-requires: rc2-media-draft-v1\n", ErrRC2MediaDraft},
		{"RC.1 draft", "# luminor-requires: rc1-g729-lab-v1\n", ErrRC1MediaDraft},
		{"RC.1 draft with whitespace", " \t# luminor-requires: rc1-g729-lab-v1\r\n", ErrRC1MediaDraft},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			if err := CheckDeployableArtifact(tc.cfg); !errors.Is(err, tc.want) {
				t.Fatalf("CheckDeployableArtifact() = %v, want %v", err, tc.want)
			}
		})
	}
}
