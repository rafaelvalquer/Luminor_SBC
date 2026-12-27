//go:build linux

package main

import (
	"fmt"
	"net"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestReadyNotificationIncludesCurrentListenerMarker(t *testing.T) {
	directory := t.TempDir()
	socket := filepath.Join(directory, "notify")
	listener, err := net.ListenUnixgram("unixgram", &net.UnixAddr{Name: socket, Net: "unixgram"})
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	if err := notifyReady(directory, socket); err != nil {
		t.Fatal(err)
	}
	if err := listener.SetReadDeadline(time.Now().Add(time.Second)); err != nil {
		t.Fatal(err)
	}
	payload := make([]byte, 32)
	n, err := listener.Read(payload)
	if err != nil || string(payload[:n]) != "READY=1" {
		t.Fatalf("readiness notification = %q, error = %v", payload[:n], err)
	}
	marker, err := os.ReadFile(filepath.Join(directory, "listener-context"))
	if err != nil || string(marker) != fmt.Sprintf("b1 %d\n", os.Getpid()) {
		t.Fatalf("readiness marker = %q, error = %v", marker, err)
	}
}
