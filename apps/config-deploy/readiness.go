//go:build linux

package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"errors"
	"fmt"
	"net"
	"os/exec"
	"strings"
	"time"
)

const localSIP = "127.0.0.1:15060"

func signalingReady(ctx context.Context, config []byte) error {
	if err := exec.CommandContext(ctx, "/usr/bin/systemctl", "is-active", "--quiet", signalingUnit).Run(); err != nil {
		return err
	}
	// Retain the systemd check when restoring configurations predating the probe socket.
	if !bytes.Contains(config, []byte("\nsocket=udp:"+localSIP+"\n")) {
		return nil
	}
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	for ctx.Err() == nil {
		if sipOptions(ctx) == nil {
			return exec.CommandContext(ctx, "/usr/bin/systemctl", "is-active", "--quiet", signalingUnit).Run()
		}
		select {
		case <-ctx.Done():
		case <-time.After(250 * time.Millisecond):
		}
	}
	return errors.New("local OpenSIPS OPTIONS probe did not return 200")
}

func sipOptions(ctx context.Context) error {
	ctx, cancel := context.WithTimeout(ctx, 500*time.Millisecond)
	defer cancel()
	conn, err := (&net.Dialer{}).DialContext(ctx, "udp4", localSIP)
	if err != nil {
		return err
	}
	defer conn.Close()
	deadline, _ := ctx.Deadline()
	if err := conn.SetDeadline(deadline); err != nil {
		return err
	}
	token := rand.Text()
	callID := token + "@127.0.0.1"
	request := fmt.Sprintf("OPTIONS sip:%s SIP/2.0\r\nVia: SIP/2.0/UDP %s;branch=z9hG4bK%s;rport\r\n"+
		"Max-Forwards: 1\r\nFrom: <sip:probe@127.0.0.1>;tag=%s\r\nTo: <sip:%s>\r\n"+
		"Call-ID: %s\r\nCSeq: 1 OPTIONS\r\nContent-Length: 0\r\n\r\n",
		localSIP, conn.LocalAddr(), token, token, localSIP, callID)
	if _, err := conn.Write([]byte(request)); err != nil {
		return err
	}
	var buf [4096]byte
	n, err := conn.Read(buf[:])
	if err != nil {
		return err
	}
	lines := strings.Split(string(buf[:n]), "\r\n")
	if strings.HasPrefix(lines[0], "SIP/2.0 200 ") {
		for _, line := range lines[1:] {
			if line == "" {
				break
			}
			name, value, ok := strings.Cut(line, ":")
			if ok && (strings.EqualFold(name, "Call-ID") || strings.EqualFold(name, "i")) && strings.TrimSpace(value) == callID {
				return nil
			}
		}
	}
	return errors.New("unexpected SIP response")
}
