package configuration

import (
	"errors"
	"os"
)

const FixedOpusV3Marker = "# luminor-requires: fixed-transcode-opus-v3"

// FixedOpusV3Enabled selects the compiler capability only when the W2
// deferred profile is active. The launcher verifies the paired executables.
func FixedOpusV3Enabled() (bool, error) {
	if os.Getenv("LUMINOR_RTCP_W2_DEFERRED") != "1" {
		return false, nil
	}
	info, err := os.Lstat("/usr/lib/luminor/sbc/b2b-fixed-opus-v3.sha256")
	if os.IsNotExist(err) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	if !info.Mode().IsRegular() || info.Mode().Perm() != 0644 {
		return false, errors.New("invalid negotiated Opus package manifest")
	}
	return true, nil
}
