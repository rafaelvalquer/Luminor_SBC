package configuration

import (
	"errors"
	"os"
)

// W2StandardAffinityEnabled reads the service's explicit opt-in and checks
// its compiler prerequisites. The launcher verifies the paired executables.
func W2StandardAffinityEnabled(ngIdentity, negotiatedV5 bool) (bool, error) {
	value, present := os.LookupEnv("LUMINOR_W2_STANDARD_AFFINITY")
	if !present || value == "0" {
		return false, nil
	}
	if value != "1" {
		return false, errors.New("LUMINOR_W2_STANDARD_AFFINITY must be 0 or 1")
	}
	if os.Getenv("LUMINOR_RTCP_W2_DEFERRED") != "1" || !ngIdentity || !negotiatedV5 {
		return false, errors.New("Standard/W2 affinity requires deferred W2, B2B NG identity and negotiated-v5")
	}
	return true, nil
}
