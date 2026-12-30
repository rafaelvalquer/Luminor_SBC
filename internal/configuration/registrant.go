package configuration

import (
	"errors"
	"regexp"
	"strings"
)

const registrantArtifactMarker = "# luminor-requires: registrant-unix-v1"

var registrantMarkerPrefix = regexp.MustCompile(`^#[[:space:]]*luminor-requires:[[:space:]]*registrant`)
var registrantModule = regexp.MustCompile(`(^|[^[:alnum:]_])(db_postgres|uac_auth|uac_registrant)([^[:alnum:]_]|$)`)
var registrantParameter = regexp.MustCompile(`^modparam[[:space:]]*\([[:space:]]*"[A-Za-z0-9_-]+"[[:space:]]*,.*\)[[:space:]]*(#.*)?$`)

// CheckRegistrantArtifact checks the local selection before deploying a
// revision. The launcher repeats the contract check before running OpenSIPS.
func CheckRegistrantArtifact(artifact string, required bool) error {
	expectedCount := 0
	if required {
		expectedCount = 1
	}
	registrantLines := map[string]int{
		registrantArtifactMarker:         0,
		`loadmodule "db_postgres.so"`:    0,
		`loadmodule "uac_auth.so"`:       0,
		`loadmodule "uac_registrant.so"`: 0,
		`modparam("uac_registrant", "db_url", "postgres://luminor_registrant@%2Fvar%2Frun%2Fpostgresql/luminor_registrant")`: 0,
		`modparam("uac_registrant", "timer_interval", 10)`:                                                                   0,
	}
	for line := range strings.SplitSeq(artifact, "\n") {
		if _, ok := registrantLines[line]; ok {
			registrantLines[line]++
			continue
		}
		directive := strings.TrimSpace(line)
		if registrantMarkerPrefix.MatchString(directive) {
			return errors.New("invalid SIP registrant artifact requirement")
		}
		if strings.HasPrefix(directive, "#") {
			continue
		}
		load := ngIdentityLoadDirective.MatchString(directive)
		parameter := ngIdentityModparamStart.MatchString(directive)
		if (load || parameter) && registrantModule.MatchString(directive) {
			return errors.New("invalid SIP registrant artifact directive")
		}
		if required && (ngIdentityPathDirective.MatchString(directive) ||
			(load && !ngIdentityCanonicalModule.MatchString(directive)) ||
			(parameter && !registrantParameter.MatchString(directive))) {
			return errors.New("SIP registrant requires a self-contained artifact with canonical module directives")
		}
	}
	for _, count := range registrantLines {
		if count != expectedCount {
			return errors.New("artifact does not match the local SIP registrant selection")
		}
	}
	return nil
}
