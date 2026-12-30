package configuration

import (
	"strings"
	"testing"
)

func TestCheckRegistrantArtifact(t *testing.T) {
	const baseline = "loadmodule \"b2b_entities.so\"\n"
	const registrant = `# luminor-requires: registrant-unix-v1
loadmodule "db_postgres.so"
loadmodule "uac_auth.so"
loadmodule "uac_registrant.so"
modparam("uac_registrant", "db_url", "postgres://luminor_registrant@%2Fvar%2Frun%2Fpostgresql/luminor_registrant")
modparam("uac_registrant", "timer_interval", 10)
` + baseline
	for _, test := range []struct {
		name     string
		artifact string
		enabled  bool
		wantErr  bool
	}{
		{"baseline", baseline, false, false},
		{"canonical", registrant, true, false},
		{"old revision", baseline, true, true},
		{"unexpected selection", registrant, false, true},
		{"missing marker", strings.Replace(registrant, registrantArtifactMarker, "", 1), false, true},
		{"wrong marker", strings.Replace(registrant, "registrant-unix-v1\n", "registrant-unix-v2\n", 1), true, true},
		{"duplicate marker", registrant + registrantArtifactMarker + "\n", true, true},
		{"duplicate module", registrant + "loadmodule \"uac_registrant.so\"\n", true, true},
		{"alternative DSN", strings.Replace(registrant, "%2Fvar%2Frun%2Fpostgresql", "127.0.0.1", 1), true, true},
		{"alternate module path", strings.Replace(registrant, "\"uac_registrant.so\"", "\"/tmp/uac_registrant.so\"", 1), true, true},
		{"extra module parameter", registrant + "modparam(\"uac_registrant\", \"timer_interval\", 20)\n", true, true},
		{"runtime path", registrant + "mpath=\"/tmp\"\n", true, true},
	} {
		t.Run(test.name, func(t *testing.T) {
			if err := CheckRegistrantArtifact(test.artifact, test.enabled); (err != nil) != test.wantErr {
				t.Fatalf("CheckRegistrantArtifact returned %v, want error %t", err, test.wantErr)
			}
		})
	}
}
