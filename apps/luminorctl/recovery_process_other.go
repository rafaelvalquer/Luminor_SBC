//go:build !linux

package main

import (
	"context"
	"errors"
	"os/exec"
)

func runRecoveryProcess(context.Context, *exec.Cmd) error {
	return errors.New("execução de recuperação disponível em Linux")
}
