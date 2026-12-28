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
	for file, version := range map[string]string{"listener-context": "b1", "listener-context-v2": "b2"} {
		marker, err := os.ReadFile(filepath.Join(directory, file))
		if err != nil || string(marker) != fmt.Sprintf("%s %d\n", version, os.Getpid()) {
			t.Fatalf("%s marker = %q, error = %v", file, marker, err)
		}
	}
}
