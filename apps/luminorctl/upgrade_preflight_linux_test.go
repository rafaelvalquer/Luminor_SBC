package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"golang.org/x/sys/unix"
)

func releaseFixture(t *testing.T, extraPackages ...string) (string, [sha256.Size]byte) {
	t.Helper()
	return catalogReleaseFixture(t, nil, extraPackages)
}

func catalogReleaseFixture(t *testing.T, catalog []byte, extraPackages []string) (string, [sha256.Size]byte) {
	return fullReleaseFixture(t, catalog, extraPackages, nil)
}

func fullReleaseFixture(t *testing.T, catalog []byte, extraPackages, extraFiles []string) (string, [sha256.Size]byte) {
	t.Helper()
	names := make([]string, 0, legacyPackageCount+len(extraPackages))
	for n := range legacyPackageCount {
		names = append(names, fmt.Sprintf("test-package-%d_0.1_amd64.deb", n))
	}
	return releaseFixtureWithPackages(t, catalog, append(names, extraPackages...), extraFiles)
}

func releaseFixtureWithPackages(t *testing.T, catalog []byte, names, extraFiles []string) (string, [sha256.Size]byte) {
	t.Helper()
	dir := t.TempDir()
	var packageIndex strings.Builder
	for _, name := range names {
		payload := []byte("synthetic package " + name)
		writeReleaseFixture(t, dir, "packages/"+name, payload)
		fmt.Fprintf(&packageIndex, "%x  %s\n", sha256.Sum256(payload), name)
	}
	var rootIndex strings.Builder
	rootFiles := append(slices.Clone(unifiedManifestEntries), extraFiles...)
	if catalog != nil {
		rootFiles = append(append([]string(nil), rootFiles...), toolkitManifest)
	}
	for _, name := range rootFiles {
		payload := []byte("synthetic artifact " + name)
		switch name {
		case packageManifest:
			payload = []byte(packageIndex.String())
		case toolkitManifest:
			payload = catalog
		}
		writeReleaseFixture(t, dir, name, payload)
		fmt.Fprintf(&rootIndex, "%x  %s\n", sha256.Sum256(payload), name)
	}
	payload := []byte(rootIndex.String())
	writeReleaseFixture(t, dir, "SHA256SUMS", payload)
	return dir, sha256.Sum256(payload)
}

func TestUpgradePreflightWithRegistrant(t *testing.T) {
	packages := []string{"opensips-postgres-module_3.6.10-1_amd64.deb",
		"postgresql-client_17+278+deb13u1_all.deb", "libnss-systemd_257.13-1~deb13u1_amd64.deb"}
	dir, digest := fullReleaseFixture(t, nil, packages, registrantManifestEntries)
	if count, err := verifyUpgradeRelease(t.Context(), dir, digest); err != nil || count != 20 {
		t.Fatalf("bundle com REGISTER: %d arquivos, erro %v", count, err)
	}
	invalid := []struct {
		packages []string
		files    []string
	}{
		{packages, nil},
		{packages, registrantManifestEntries[:2]},
		{packages[:2], registrantManifestEntries},
		{append(slices.Clone(packages[:2]), "libnss-systemd_257.13_arm64.deb"), registrantManifestEntries},
		{append(slices.Clone(packages[:2]), "postgresql-client_18_all.deb"), registrantManifestEntries},
	}
	for _, test := range invalid {
		dir, digest := fullReleaseFixture(t, nil, test.packages, test.files)
		if _, err := verifyUpgradeRelease(t.Context(), dir, digest); err == nil {
			t.Fatalf("aceitou inventário incompleto ou inválido: %v, %v", test.packages, test.files)
		}
	}
}

func TestUpgradePreflightWithFullToolkit(t *testing.T) {
	data, err := os.ReadFile(filepath.Join("..", "..", "installer", "diagnostics-packages.txt"))
	if err != nil {
		t.Fatal(err)
	}
	catalog := []byte(strings.ReplaceAll(string(data), "\r\n", "\n"))
	var tools []string
	for line := range strings.SplitSeq(strings.TrimSpace(string(catalog)), "\n") {
		name, _, _ := strings.Cut(line, " ")
		tools = append(tools, name+"_1%3a1.0-1_amd64.deb")
	}
	dir, digest := catalogReleaseFixture(t, catalog, tools)
	if count, err := verifyUpgradeRelease(t.Context(), dir, digest); err != nil || count != 37 {
		t.Fatalf("bundle com toolkit: %d arquivos, erro %v", count, err)
	}
	tls := []string{"opensips-tls-module_3.6.10-1_amd64.deb", "opensips-tls-openssl-module_3.6.10-1_amd64.deb",
		"opensips-tlsmgm-module_3.6.10-1_amd64.deb"}
	tlsTools := append(slices.Clone(tools), tls...)
	tlsDir, tlsDigest := catalogReleaseFixture(t, catalog, tlsTools)
	if count, err := verifyUpgradeRelease(t.Context(), tlsDir, tlsDigest); err != nil || count != 40 {
		t.Fatalf("bundle com toolkit e TLS: %d arquivos, erro %v", count, err)
	}
	legacyDir, legacyDigest := releaseFixture(t, tls...)
	if count, err := verifyUpgradeRelease(t.Context(), legacyDir, legacyDigest); err != nil || count != 17 {
		t.Fatalf("bundle legado com TLS: %d arquivos, erro %v", count, err)
	}
	legacyTools := append(slices.Clone(tls), "htop_3.4.1-5_amd64.deb", "sngrep_1.8.2-1_amd64.deb")
	legacyDir, legacyDigest = releaseFixture(t, legacyTools...)
	if count, err := verifyUpgradeRelease(t.Context(), legacyDir, legacyDigest); err != nil || count != 19 {
		t.Fatalf("bundle legado com diagnóstico e TLS: %d arquivos, erro %v", count, err)
	}
	for _, test := range []struct {
		name string
		tls  []string
	}{
		{"trio incompleto", tls[:2]},
		{"pacote inesperado no lugar de um módulo", append(slices.Clone(tls[:2]), "extra_1.0_amd64.deb")},
		{"módulo duplicado com versão diferente", append(slices.Clone(tls), "opensips-tls-module_3.6.11-1_amd64.deb")},
		{"arquitetura incompatível", append(slices.Clone(tls[:2]), "opensips-tlsmgm-module_3.6.10-1_arm64.deb")},
		{"módulo independente de arquitetura", append(slices.Clone(tls[:2]), "opensips-tlsmgm-module_3.6.10-1_all.deb")},
	} {
		t.Run(test.name, func(t *testing.T) {
			dir, digest := catalogReleaseFixture(t, catalog, append(slices.Clone(tools), test.tls...))
			if _, err := verifyUpgradeRelease(t.Context(), dir, digest); err == nil {
				t.Fatal("aceitou inventário TLS inválido")
			}
		})
	}
	for _, malformed := range [][]string{tools[:len(tools)-1], append(append([]string(nil), tools[:len(tools)-1]...), "tshark_1_wrong.deb")} {
		dir, digest := catalogReleaseFixture(t, catalog, malformed)
		if _, err := verifyUpgradeRelease(t.Context(), dir, digest); err == nil {
			t.Fatal("aceitou inventário parcial ou com arquitetura inválida")
		}
	}
	writeReleaseFixture(t, dir, toolkitManifest, []byte("modified catalog"))
	if _, err := verifyUpgradeRelease(t.Context(), dir, digest); err == nil {
		t.Fatal("aceitou catálogo de diagnóstico adulterado")
	}
}

func TestUpgradePreflightWithDiagnostics(t *testing.T) {
	htop, sngrep := "htop_3.4.1-5_amd64.deb", "sngrep_1.8.2-1_amd64.deb"
	dir, digest := releaseFixture(t, htop, sngrep)
	if count, err := verifyUpgradeRelease(t.Context(), dir, digest); err != nil || count != 16 {
		t.Fatalf("bundle com diagnóstico: %d arquivos, erro %v", count, err)
	}
	for _, names := range [][]string{{htop}, {htop, "other_1_amd64.deb"}, {htop, "htop_2_amd64.deb"}, {htop, "sngrep_1_arm64.deb"}} {
		dir, digest := releaseFixture(t, names...)
		if _, err := verifyUpgradeRelease(t.Context(), dir, digest); err == nil {
			t.Fatalf("aceitou inventário de diagnóstico inválido: %v", names)
		}
	}
}

func writeReleaseFixture(t *testing.T, dir, name string, data []byte) {
	t.Helper()
	path := filepath.Join(dir, name)
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, data, 0600); err != nil {
		t.Fatal(err)
	}
}

func TestUpgradePreflight(t *testing.T) {
	dir, digest := releaseFixture(t)
	var out, errOut bytes.Buffer
	args := []string{"--json", "upgrade", "--check", "--release-dir", dir, "--manifest-sha256", fmt.Sprintf("%x", digest)}
	if code := run(args, &out, &errOut); code != 0 {
		t.Fatalf("exit %d: %s", code, errOut.String())
	}
	var report upgradeCheck
	if err := json.Unmarshal(out.Bytes(), &report); err != nil || report.Status != "verified" ||
		report.Verified != 14 || report.Scope != "manifest_integrity" || report.Executor != "unavailable" {
		t.Fatalf("resposta inesperada: %s (%v)", out.String(), err)
	}
	ctx, stop := context.WithCancel(t.Context())
	stop()
	if _, err := verifyUpgradeRelease(ctx, dir, digest); err == nil {
		t.Fatal("a verificação ignorou o cancelamento")
	}
	for _, check := range []struct {
		name, file string
	}{
		{"manifesto raiz adulterado", "SHA256SUMS"},
		{"manifesto de pacotes adulterado", packageManifest},
		{"artefato raiz adulterado", "alpha.tar.gz"},
		{"pacote adulterado", "packages/test-package-0_0.1_amd64.deb"},
	} {
		t.Run(check.name, func(t *testing.T) {
			dir, digest := releaseFixture(t)
			writeReleaseFixture(t, dir, check.file, []byte("changed"))
			if _, err := verifyUpgradeRelease(t.Context(), dir, digest); err == nil {
				t.Fatal("aceitou um arquivo adulterado")
			}
		})
	}
}

func TestUpgradePreflightRejectsUnsafeFiles(t *testing.T) {
	for _, name := range []string{"root-link/", "root-fifo", "packages/folder-link", "alpha.tar.gz", "packages/test-package-0_0.1_amd64.deb"} {
		t.Run(name, func(t *testing.T) {
			dir, digest := releaseFixture(t)
			target := filepath.Join(dir, name)
			var err error
			switch name {
			case "root-link/":
				err = os.Symlink(dir, target)
				dir = target + "/"
			case "root-fifo":
				err = unix.Mkfifo(target, 0600)
				dir = target
			case "packages/folder-link":
				pkgs := filepath.Join(dir, "packages")
				saved := filepath.Join(dir, "saved-packages")
				if err := os.Rename(pkgs, saved); err != nil {
					t.Fatal(err)
				}
				err = os.Symlink(saved, pkgs)
			default:
				if err := os.Remove(target); err != nil {
					t.Fatal(err)
				}
				if name == "alpha.tar.gz" {
					err = unix.Mkfifo(target, 0600)
				} else {
					err = os.Symlink(filepath.Join(dir, "alpha.tar.gz"), target)
				}
			}
			if err != nil {
				t.Fatal(err)
			}
			if _, err := verifyUpgradeRelease(t.Context(), dir, digest); err == nil {
				t.Fatal("aceitou um link simbólico ou FIFO")
			}
		})
	}
}

func TestReleaseManifestRejectsUnexpectedEntries(t *testing.T) {
	allowed := releasePackageName.MatchString
	valid := fmt.Sprintf("%064x  %s\n", 1, "test_0.1_amd64.deb")
	for _, manifest := range []string{
		valid + valid,
		valid + fmt.Sprintf("%064x  %s\n", 1, "../outside.deb"),
		valid + fmt.Sprintf("%064x  %s\n", 1, "/tmp/outside.deb"),
		valid + fmt.Sprintf("%064x *%s\n", 1, "unexpected.deb"),
	} {
		if _, err := releaseEntries([]byte(manifest), 2, allowed); err == nil {
			t.Fatal("aceitou uma lista de pacotes inválida")
		}
	}
}

func TestUpgradePreflightReadLimits(t *testing.T) {
	dir, digest := releaseFixture(t)
	if err := os.Truncate(filepath.Join(dir, "alpha.tar.gz"), releaseArtifactSize+1); err != nil {
		t.Fatal(err)
	}
	if _, err := verifyUpgradeRelease(t.Context(), dir, digest); err == nil || !strings.Contains(err.Error(), "limite de leitura") {
		t.Fatalf("limite de artefatos ignorado: %v", err)
	}
	ctx, stop := context.WithCancel(t.Context())
	defer stop()
	reader := releaseReader{ctx, strings.NewReader("ab")}
	buffer := make([]byte, 1)
	if n, err := reader.Read(buffer); err != nil || n != 1 {
		t.Fatalf("primeira leitura: %d %v", n, err)
	}
	stop()
	if n, err := reader.Read(buffer); err != context.Canceled || n != 0 {
		t.Fatalf("leitura após cancelamento: %d %v", n, err)
	}
}
