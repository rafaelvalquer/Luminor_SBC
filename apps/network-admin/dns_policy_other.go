//go:build !linux

package main

import (
	"errors"
	"os"
)

func resolverOwner(os.FileInfo, uint32) bool {
	return false
}

func resolverWritable(string) error {
	return errors.ErrUnsupported
}
