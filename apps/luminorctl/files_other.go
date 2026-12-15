//go:build !linux

package main

import (
	"errors"
	"os"
)

func openProtected(path string) (*os.File, error) {
	info, err := os.Lstat(path)
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() {
		return nil, errors.New("arquivo regular requerido")
	}
	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	actual, err := file.Stat()
	if err != nil || !os.SameFile(info, actual) {
		file.Close()
		return nil, errors.New("arquivo alterado durante a abertura")
	}
	return file, nil
}

func openReleaseDirectory(_ string) (*os.File, error) {
	return nil, errors.New("verificação de release disponível em Linux")
}

func openReleaseEntry(_ *os.File, _ string) (*os.File, error) {
	return nil, errors.New("verificação de release disponível em Linux")
}

func ownedBundleParent(info os.FileInfo) bool { return false }
func isTerminal(out *os.File) bool            { return false }

func monotonicMicros() int64 { return 0 }
