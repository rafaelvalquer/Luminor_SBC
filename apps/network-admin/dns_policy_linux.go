package main

import (
	"os"
	"syscall"

	"golang.org/x/sys/unix"
)

func resolverOwner(info os.FileInfo, owner uint32) bool {
	stat, ok := info.Sys().(*syscall.Stat_t)
	return ok && stat.Uid == owner
}

func resolverWritable(directory string) error {
	return unix.Access(directory, unix.W_OK)
}
