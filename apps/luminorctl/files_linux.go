package main

import (
	"golang.org/x/sys/unix"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
)

func openProtected(path string) (*os.File, error) {
	return os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
}

func openReleaseDirectory(path string) (*os.File, error) {
	fd, err := unix.Open(filepath.Clean(path), unix.O_RDONLY|unix.O_DIRECTORY|unix.O_NOFOLLOW|unix.O_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	return os.NewFile(uintptr(fd), "release"), nil
}

func openReleaseEntry(root *os.File, name string) (*os.File, error) {
	fd := int(root.Fd())
	for {
		directory, filename, nested := strings.Cut(name, "/")
		if !nested {
			break
		}
		if directory == "" || directory == "." || directory == ".." {
			return nil, syscall.EINVAL
		}
		child, err := unix.Openat(fd, directory, unix.O_RDONLY|unix.O_DIRECTORY|unix.O_NOFOLLOW|unix.O_CLOEXEC, 0)
		if err != nil {
			return nil, err
		}
		defer unix.Close(child)
		fd = child
		name = filename
	}
	if name == "" || name == "." || name == ".." {
		return nil, syscall.EINVAL
	}
	entry, err := unix.Openat(fd, name, unix.O_PATH|unix.O_NOFOLLOW|unix.O_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	defer unix.Close(entry)
	var info unix.Stat_t
	if err := unix.Fstat(entry, &info); err != nil {
		return nil, err
	}
	if info.Mode&unix.S_IFMT != unix.S_IFREG {
		return nil, syscall.EINVAL
	}
	// Open the inspected inode through its live descriptor.
	file, err := unix.Open("/proc/self/fd/"+strconv.Itoa(entry), unix.O_RDONLY|unix.O_NONBLOCK|unix.O_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	return os.NewFile(uintptr(file), name), nil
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
