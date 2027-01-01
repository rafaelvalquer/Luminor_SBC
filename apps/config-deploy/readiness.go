//go:build linux

package main

import (
	"bytes"
	"context"
	"errors"
	"os/exec"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/sipoptions"
)

func signalingReady(ctx context.Context, config []byte) error {
	if err := exec.CommandContext(ctx, "/usr/bin/systemctl", "is-active", "--quiet", signalingUnit).Run(); err != nil {
		return err
	}
	// Retain the systemd check when restoring configurations predating the probe socket.
	if !bytes.Contains(config, []byte("\nsocket=udp:"+sipoptions.Address+"\n")) {
		return nil
	}
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	for ctx.Err() == nil {
		if sipoptions.Ready(ctx) == nil {
			return exec.CommandContext(ctx, "/usr/bin/systemctl", "is-active", "--quiet", signalingUnit).Run()
		}
		select {
		case <-ctx.Done():
		case <-time.After(250 * time.Millisecond):
		}
	}
	return errors.New("local OpenSIPS OPTIONS probe did not return 200")
}
