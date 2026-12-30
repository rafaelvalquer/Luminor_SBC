package main

import (
	"context"
	"errors"
	"io"
	"os/exec"
	"testing"
	"time"
)

func TestRecoveryProcessRunsToCompletionAfterCallerCancels(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	command := exec.Command("/bin/sh", "-ec", `printf ready; read -r gate; test "$gate" = finish; exit 7`)
	stdout, writer := io.Pipe()
	defer stdout.Close()
	defer writer.Close()
	command.Stdout = writer
	stdin, err := command.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	defer stdin.Close()

	done := make(chan error, 1)
	go func() { done <- runRecoveryProcess(ctx, command) }()
	ready := make(chan string, 1)
	go func() {
		buffer := make([]byte, 5)
		n, _ := io.ReadFull(stdout, buffer)
		ready <- string(buffer[:n])
	}()
	select {
	case actual := <-ready:
		if actual != "ready" {
			t.Fatalf("executor iniciou com saída inesperada: %q", actual)
		}
	case err := <-done:
		t.Fatalf("executor terminou antes da sincronização: %v", err)
	case <-time.After(5 * time.Second):
		t.Fatal("executor não iniciou")
	}
	cancel()
	if _, err := io.WriteString(stdin, "finish\n"); err != nil {
		t.Fatal(err)
	}
	select {
	case err := <-done:
		var failure *exec.ExitError
		if !errors.As(err, &failure) || failure.ExitCode() != 7 {
			t.Fatalf("executor não preservou o resultado após cancelamento: %v", err)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("executor não concluiu")
	}
}
