package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

var alphaFixturePackages = []string{
	"luminor-sbc-config_0.1.0_all.deb",
	"luminor-sbc-opensips-modules_0.1.0_amd64.deb",
	"luminor-sbc-rtpengine_0.1.0_amd64.deb",
	"luminor-sbc-cdr-spool_0.1.0_amd64.deb",
	"luminor-sbc-sip-trace_0.1.0_amd64.deb",
	"opensips_3.6.10-1_amd64.deb",
	"opensips-auth-modules_3.6.10-1_amd64.deb",
}

func TestAlphaUpgradeStagesOnlyAuthenticatedInputs(t *testing.T) {
	bundle, digest := releaseFixtureWithPackages(t, nil, alphaFixturePackages, nil)
	stage := t.TempDir()
	if count, err := verifyUpgradeReleaseTo(t.Context(), bundle, digest, stage); err != nil || count != 14 {
		t.Fatalf("stage: %d arquivos verificados, erro %v", count, err)
	}
	entries, err := os.ReadDir(stage)
	if err != nil {
		t.Fatal(err)
	}
	want := append([]string{"alpha.tar.gz"}, alphaFixturePackages[:3]...)
	var names []string
	for _, item := range entries {
		name := item.Name()
		names = append(names, name)
		info, err := item.Info()
		if err != nil || info.Mode() != 0600 {
			t.Fatalf("arquivo do estágio sem modo 0600: %s, %v", name, err)
		}
		input := filepath.Join(bundle, "packages", name)
		if name == "alpha.tar.gz" {
			input = filepath.Join(bundle, name)
		}
		original, err := os.ReadFile(input)
		if err != nil {
			t.Fatal(err)
		}
		staged, err := os.ReadFile(filepath.Join(stage, name))
		if err != nil || !bytes.Equal(original, staged) {
			t.Fatalf("cópia divergente: %s, %v", name, err)
		}
	}
	if !slices.Equal(names, want) {
		t.Fatalf("arquivos inesperados no estágio: %v", names)
	}
}

func TestAlphaUpgradeRequiresExactPackageSet(t *testing.T) {
	for _, replacement := range []string{"test-package_1.0_amd64.deb", "luminor-sbc-config_0.2.0_all.deb"} {
		t.Run(replacement, func(t *testing.T) {
			packages := slices.Clone(alphaFixturePackages)
			packages[1] = replacement
			bundle, digest := releaseFixtureWithPackages(t, nil, packages, nil)
			stage := t.TempDir()
			if _, err := verifyUpgradeReleaseTo(t.Context(), bundle, digest, stage); err == nil {
				t.Fatal("aceitou trio ausente ou ambíguo")
			}
			files, err := os.ReadDir(stage)
			if err != nil || len(files) != 0 {
				t.Fatalf("estágio inválido deixou arquivos: %v, %v", files, err)
			}
		})
	}
}

func TestAlphaUpgradeRejectsInputChangedAfterManifestVerification(t *testing.T) {
	bundle, _ := releaseFixtureWithPackages(t, nil, alphaFixturePackages, nil)
	root, err := openReleaseDirectory(bundle)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = root.Close() })
	name := "alpha.tar.gz"
	original, err := os.ReadFile(filepath.Join(bundle, name))
	if err != nil {
		t.Fatal(err)
	}
	entry := releaseEntry{name, sha256.Sum256(original)}
	original[0] ^= 1
	writeReleaseFixture(t, bundle, name, original)
	remaining := int64(releaseArtifactSize)
	if err := stageReleaseArtifact(t.Context(), root, entry, &remaining, t.TempDir()); err == nil ||
		!strings.Contains(err.Error(), "SHA-256 divergente") {
		t.Fatalf("cópia adulterada aceita: %v", err)
	}
}

func TestAlphaUpgradeArgumentsAndCanceledCaller(t *testing.T) {
	valid := []string{"upgrade", "--apply", "--alpha-only", "--release-dir", "/mnt/release", "--manifest-sha256", strings.Repeat("a", 64)}
	invalid := [][]string{
		append(slices.Clone(valid), "--check"),
		append(slices.Clone(valid), "--check=false"),
		append(slices.Clone(valid), "--executor", "/tmp/executor"),
		{"upgrade", "--apply", "--release-dir", "/mnt/release", "--manifest-sha256", strings.Repeat("a", 64)},
		{"upgrade", "--check", "--alpha-only=false", "--release-dir", "/mnt/release", "--manifest-sha256", strings.Repeat("a", 64)},
		{"upgrade", "--apply", "--alpha-only", "--release-dir", "relative", "--manifest-sha256", strings.Repeat("a", 64)},
	}
	for _, args := range invalid {
		var out, errOut bytes.Buffer
		if code := run(args, &out, &errOut); code != 2 || out.Len() != 0 {
			t.Fatalf("argumentos inválidos aceitos: %v, %d, %q", args, code, out.String())
		}
	}
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	var out, errOut bytes.Buffer
	if code := runContext(ctx, append([]string{"--json"}, valid...), &out, &errOut); code != 1 {
		t.Fatalf("cancelamento: %d, %q, %q", code, out.String(), errOut.String())
	}
	var report recoveryResult
	if err := json.Unmarshal(out.Bytes(), &report); err != nil || report.Status != "canceled" ||
		report.Operation != "upgrade_alpha" || report.ExitCode != nil {
		t.Fatalf("resultado do cancelamento inesperado: %+v, %v", report, err)
	}
}
