package main

import (
	"golang.org/x/sys/unix"
	"os"
	"syscall"
)

func openProtected(path string) (*os.File, error) {
	return os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
}

func ownedBundleParent(info os.FileInfo) bool {
	stat, ok := info.Sys().(*syscall.Stat_t)
	return ok && stat.Uid == uint32(os.Geteuid()) && info.Mode().Perm()&0022 == 0
}

func isTerminal(out *os.File) bool {
	var term unix.Termios
	_ = term
	_, err := unix.IoctlGetTermios(int(out.Fd()), unix.TCGETS)
	return err == nil
}

func monotonicMicros() int64 {
	var clock unix.Timespec
	if err := unix.ClockGettime(unix.CLOCK_MONOTONIC, &clock); err != nil {
		return 0
	}
	return int64(clock.Sec)*1_000_000 + int64(clock.Nsec)/1_000
}
