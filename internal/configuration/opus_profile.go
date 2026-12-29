package configuration

import (
	"fmt"
	"os"
)

const FixedOpusV3Marker = "# luminor-requires: fixed-transcode-opus-v3"
const FixedG722V5Marker = "# luminor-requires: fixed-transcode-g722-v5"

// FixedOpusV3Enabled selects the compiler capability only when the W2
// deferred profile is active. The launcher verifies the paired executables.
func FixedOpusV3Enabled() (bool, error) {
	return fixedCodecEnabled("/usr/lib/luminor/sbc/b2b-fixed-opus-v3.sha256", "Opus")
}

// FixedG722V5Enabled recognizes an installed G.722 pair with W2 deferred active.
// The signaling launcher verifies the manifest and the paired executables.
func FixedG722V5Enabled() (bool, error) {
	return fixedCodecEnabled("/usr/lib/luminor/sbc/b2b-fixed-g722-v5.sha256", "G.722")
}

func fixedCodecEnabled(manifest, codec string) (bool, error) {
	if os.Getenv("LUMINOR_RTCP_W2_DEFERRED") != "1" {
		return false, nil
	}
	info, err := os.Lstat(manifest)
	if os.IsNotExist(err) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	if !info.Mode().IsRegular() || info.Mode().Perm() != 0644 {
		return false, fmt.Errorf("invalid negotiated %s package manifest", codec)
	}
	return true, nil
}
