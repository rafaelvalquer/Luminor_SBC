package configuration

import (
	"errors"
	"os"
	"regexp"
	"strings"
)

const ngIdentityManifest = "/usr/lib/luminor/sbc/b2b-ng-context-identity-v1.sha256"
const ngIdentityMarker = "# luminor-requires: b2b-ng-context-identity-v1"
const ngIdentityParameter = `modparam("rtp_relay", "b2b_ng_context_identity", 1)`

var ngIdentityPathDirective = regexp.MustCompile(`^[[:space:]]*(mpath|include_file|import_file)([^[:alnum:]_]|$)`)
var ngIdentityLoadDirective = regexp.MustCompile(`^[[:space:]]*loadmodule([^[:alnum:]_]|$)`)
var ngIdentityModparamDirective = regexp.MustCompile(`^[[:space:]]*modparam[[:space:]]*\([[:space:]]*"[^"]+"[[:space:]]*,[[:space:]]*"b2b_ng_context_identity"[[:space:]]*,`)
var ngIdentityModparamStart = regexp.MustCompile(`^[[:space:]]*modparam([^[:alnum:]_]|$)`)
var ngIdentityModparamEnd = regexp.MustCompile(`\)[[:space:]]*(#.*)?$`)
var ngIdentityCanonicalModule = regexp.MustCompile(`^[[:space:]]*loadmodule[[:space:]]+"[A-Za-z0-9_-]+\.so"[[:space:]]*(#.*)?$`)

// NGIdentityRequired enforces the installed local contract. A missing unit
// selection on an identity-capable config package is an error, not legacy mode.
func NGIdentityRequired() (bool, error) {
	info, err := os.Lstat(ngIdentityManifest)
	if err != nil && !os.IsNotExist(err) {
		return false, err
	}
	if err == nil && (!info.Mode().IsRegular() || info.Mode().Perm() != 0644) {
		return false, errors.New("invalid B2B NG identity package manifest")
	}
	return ngIdentityRequired(os.Getenv("LUMINOR_B2B_NG_CONTEXT_IDENTITY"), err == nil)
}

func ngIdentityRequired(mode string, manifest bool) (bool, error) {
	if mode == "1" && manifest {
		return true, nil
	}
	if (mode == "" || mode == "0") && !manifest {
		return false, nil
	}
	return false, errors.New("B2B NG identity selection differs from configuration package")
}

// CheckNGIdentityArtifact protects deployment and recovery before replacing the
// active file. The launcher separately verifies the exact runtime module hashes.
func CheckNGIdentityArtifact(artifact string, required bool) error {
	markers, parameters, canonical := 0, 0, 0
	for line := range strings.SplitSeq(artifact, "\n") {
		if line == ngIdentityMarker {
			markers++
		}
		if strings.HasPrefix(strings.TrimSpace(line), "#") {
			continue
		}
		if required && (ngIdentityPathDirective.MatchString(line) ||
			(ngIdentityLoadDirective.MatchString(line) && !ngIdentityCanonicalModule.MatchString(line))) {
			return errors.New("B2B NG identity requires canonical runtime module paths")
		}
		if required && ngIdentityModparamStart.MatchString(line) &&
			!ngIdentityModparamEnd.MatchString(line) {
			return errors.New("B2B NG identity requires single-line module parameters")
		}
		if ngIdentityModparamDirective.MatchString(line) {
			parameters++
			if line == ngIdentityParameter {
				canonical++
			}
		}
	}
	if (required && markers == 1 && parameters == 1 && canonical == 1) ||
		(!required && markers == 0 && parameters == 0) {
		return nil
	}
	return errors.New("artifact does not match the installed B2B NG identity capability")
}
