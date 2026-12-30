//go:build !linux

package configuration

// RegistrantEnabled reports the Debian host capability.
func RegistrantEnabled() (bool, error) {
	return false, nil
}
