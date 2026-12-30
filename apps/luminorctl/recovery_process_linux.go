package main

import (
	"context"
	"os/exec"
	"syscall"
)

func runRecoveryProcess(ctx context.Context, command *exec.Cmd) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	// Keep the transaction running after it starts, even if the caller cancels or
	// the terminal sends SIGINT. The helper must settle its durable state using
	// PostgreSQL's outcome before we report the result to the operator.
	command.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	return command.Run()
}
