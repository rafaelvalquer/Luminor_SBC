package configuration

import (
	"errors"
	"io"
	"os"
	"syscall"
)

const registrantSelectionPath = "/etc/luminor/sbc/registrant.enabled"
const registrantSelectionContent = "registrant-unix-v1\n"

// RegistrantEnabled reads the administrator's local SIP REGISTER selection.
func RegistrantEnabled() (bool, error) {
	return registrantEnabled(registrantSelectionPath)
}

func registrantEnabled(path string) (bool, error) {
	// Nonblocking open lets us reject a FIFO by its mode without waiting for
	// a writer. O_NOFOLLOW rejects dangling and readable symlinks alike.
	file, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if os.IsNotExist(err) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return false, err
	}
	stat := info.Sys().(*syscall.Stat_t)
	if info.Mode() != 0644 || stat.Uid != 0 || stat.Gid != 0 || stat.Nlink != 1 {
		return false, errors.New("invalid SIP registrant selection file")
	}
	content, err := io.ReadAll(io.LimitReader(file, int64(len(registrantSelectionContent)+1)))
	if err != nil {
		return false, err
	}
	if string(content) != registrantSelectionContent {
		return false, errors.New("invalid SIP registrant selection content")
	}
	return true, nil
}
