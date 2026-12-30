package main

import (
	"bytes"
	"context"
	"encoding/json"
	"runtime"
	"strings"
	"testing"
)

func TestRecoveryCLIRejectsInvalidArguments(t *testing.T) {
	sha := strings.Repeat("f", 64)
	for _, test := range []struct {
		name string
		args []string
	}{
		{"backup requires output", []string{"backup", "--archive-root", "/mnt/arquivo"}},
		{"backup rejects relative output", []string{"backup", "--archive-root", "/mnt/arquivo", "--output", "snapshot"}},
		{"apply requires authenticated manifest", []string{"restore", "--apply", "--backup-dir", "/mnt/backup/snapshot", "--manifest-sha256", "xyz", "--archive-root", "/mnt/arquivo"}},
		{"apply rejects target revision", []string{"restore", "--apply", "--backup-dir", "/mnt/backup/snapshot", "--manifest-sha256", sha, "--archive-root", "/mnt/arquivo", "--target-revision", strings.Repeat("a", 40)}},
		{"check and apply cannot mix", []string{"restore", "--check", "--apply", "--backup-dir", "/mnt/backup/snapshot", "--manifest-sha256", sha, "--archive-root", "/mnt/arquivo"}},
		{"recover takes no backup arguments", []string{"restore", "--recover", "--backup-dir", "/mnt/backup/snapshot"}},
		{"recover takes no bare options", []string{"restore", "--recover", "--apply=false"}},
		{"helper path is not configurable", []string{"restore", "--recover", "--executor", "/tmp/helper"}},
		{"test cut is not exposed", []string{"restore", "--recover", "--pause-after", "commit"}},
	} {
		t.Run(test.name, func(t *testing.T) {
			var out, errOut bytes.Buffer
			if code := run(test.args, &out, &errOut); code != 2 || out.Len() != 0 || errOut.Len() == 0 {
				t.Fatalf("resultado inesperado: código=%d saída=%q erro=%q", code, out.String(), errOut.String())
			}
		})
	}
}

func TestRecoveryCLIWithCanceledCallerDoesNotStartExecutors(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("executor local Linux")
	}
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	sha := strings.Repeat("f", 64)
	for _, test := range []struct {
		operation string
		args      []string
	}{
		{"backup", []string{"--json", "backup", "--archive-root", "/mnt/arquivo", "--output", "/mnt/backup/snapshot", "--include-alpha"}},
		{"restore", []string{"--json", "restore", "--apply", "--backup-dir", "/mnt/backup/snapshot", "--manifest-sha256", sha, "--archive-root", "/mnt/arquivo"}},
		{"restore_recover", []string{"--json", "restore", "--recover"}},
	} {
		t.Run(test.operation, func(t *testing.T) {
			var out, errOut bytes.Buffer
			if code := runContext(ctx, test.args, &out, &errOut); code != 1 {
				t.Fatalf("código=%d saída=%q erro=%q", code, out.String(), errOut.String())
			}
			var report recoveryResult
			if err := json.Unmarshal(out.Bytes(), &report); err != nil {
				t.Fatal(err)
			}
			if report.Operation != test.operation || report.Scope != recoveryScope ||
				report.Status != "canceled" || report.ExitCode != nil {
				t.Fatalf("estado inesperado: %+v", report)
			}
		})
	}
}
