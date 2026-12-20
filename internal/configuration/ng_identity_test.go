package configuration

import "testing"

func TestNGIdentitySelection(t *testing.T) {
	for _, tt := range []struct {
		mode                         string
		manifest, required, rejected bool
	}{
		{"", false, false, false}, {"0", false, false, false}, {"1", true, true, false},
		{"", true, false, true}, {"0", true, false, true}, {"1", false, false, true},
		{"v1", false, false, true}, {"v1", true, false, true},
	} {
		got, err := ngIdentityRequired(tt.mode, tt.manifest)
		if got != tt.required || (err != nil) != tt.rejected {
			t.Errorf("mode=%q manifest=%v: required=%v err=%v", tt.mode, tt.manifest, got, err)
		}
	}
}

func TestNGIdentityArtifact(t *testing.T) {
	legacy := "loadmodule \"rtp_relay.so\"\n"
	active := ngIdentityMarker + "\n" + legacy + ngIdentityParameter + "\n"
	for _, tt := range []struct {
		artifact           string
		required, rejected bool
	}{
		{legacy + "if ($var(trunk) == \"mpath\") {}\n$var(id) = \"b2b_ng_context_identity\";\n", false, false},
		{active + "if ($var(trunk) == \"loadmodule\") {}\n$var(id) = \"b2b_ng_context_identity\";\nmodparam(\"other\", \"value\", \"mpath\")\n", true, false},
		{active + "modparam(\n\"rtp_relay\", \"b2b_ng_context_identity\", 0)\n", true, true},
		{legacy, false, false}, {active, true, false}, {legacy, true, true}, {active, false, true},
		{ngIdentityMarker + "\n" + legacy, true, true}, {legacy + ngIdentityParameter, true, true},
		{active + ngIdentityParameter + "\n", true, true}, {ngIdentityMarker + "\n" + active, true, true},
		{active + "modparam(\"rtp_relay\", \"b2b_ng_context_identity\", 0)\n", true, true},
		{active + `mpath="/tmp/modules"`, true, true},
		{active + `loadmodule "/tmp/rtp_relay.so"`, true, true},
		{active + `include_file "/tmp/other.cfg"`, true, true},
	} {
		if err := CheckNGIdentityArtifact(tt.artifact, tt.required); (err != nil) != tt.rejected {
			t.Errorf("artifact=%q required=%v: err=%v", tt.artifact, tt.required, err)
		}
	}
}
