package main

import (
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

var supportFixturePackages = []string{
	"openssh-server_1%3a10.0p1-7+deb13u4_amd64.deb", "openssh-client_1%3a10.0p1-7+deb13u4_amd64.deb",
	"openssh-sftp-server_1%3a10.0p1-7+deb13u4_amd64.deb", "libedit2_1_amd64.deb", "libfido2-1_1_amd64.deb",
	"libcbor0.10_1_amd64.deb", "libwrap0_1_amd64.deb", "libwtmpdb0_1_amd64.deb", "lsb-base_1_all.deb",
	"runit-helper_1_all.deb", "libtext-charwidth-perl_1_amd64.deb", "libtext-wrapi18n-perl_1_all.deb",
	"sensible-utils_1_all.deb", "ucf_1_all.deb", "libpam0g_1_amd64.deb", "libpam-modules_1_amd64.deb",
	"libpam-modules-bin_1_amd64.deb", "libpam-runtime_1_all.deb",
}

func sshSupportReleaseFixture(t *testing.T, packages, rootEntries, supportEntries []string) (string, [sha256.Size]byte) {
	t.Helper()
	dir, digest := releaseFixtureWithPackages(t, nil, append(slices.Clone(alphaFixturePackages), packages...), rootEntries)
	if !slices.Contains(rootEntries, supportManifest) {
		return dir, digest
	}
	var index strings.Builder
	for _, name := range supportEntries {
		payload := []byte("synthetic SSH support " + name)
		writeReleaseFixture(t, dir, supportDirectory+name, payload)
		fmt.Fprintf(&index, "%x  %s\n", sha256.Sum256(payload), name)
	}
	manifest, err := os.ReadFile(filepath.Join(dir, "SHA256SUMS"))
	if err != nil {
		t.Fatal(err)
	}
	old := fmt.Sprintf("%x  %s", sha256.Sum256([]byte("synthetic artifact "+supportManifest)), supportManifest)
	updated := fmt.Sprintf("%x  %s", sha256.Sum256([]byte(index.String())), supportManifest)
	manifest = []byte(strings.Replace(string(manifest), old, updated, 1))
	writeReleaseFixture(t, dir, supportManifest, []byte(index.String()))
	writeReleaseFixture(t, dir, "SHA256SUMS", manifest)
	return dir, sha256.Sum256(manifest)
}

func TestUpgradePreflightWithSSHSupport(t *testing.T) {
	rootEntries := []string{supportManifest, supportInstaller}
	dir, digest := sshSupportReleaseFixture(t, supportFixturePackages, rootEntries, supportManifestEntries)
	stage := t.TempDir()
	if count, err := verifyUpgradeReleaseTo(t.Context(), dir, digest, stage); err != nil || count != 39 {
		t.Fatalf("release com suporte SSH: %d arquivos, erro %v", count, err)
	}
	entries, err := os.ReadDir(stage)
	if err != nil {
		t.Fatal(err)
	}
	names := make([]string, 0, len(entries))
	for _, entry := range entries {
		names = append(names, entry.Name())
	}
	if want := append([]string{"alpha.tar.gz"}, alphaFixturePackages[:3]...); !slices.Equal(names, want) {
		t.Fatalf("estágio Alpha contém arquivos inesperados: %v", names)
	}
}

func TestUpgradePreflightRejectsInvalidSSHSupport(t *testing.T) {
	rootEntries := []string{supportManifest, supportInstaller}
	artifactEntries := supportManifestEntries
	withoutLastPackage := supportFixturePackages[:len(supportFixturePackages)-1]
	cases := []struct {
		name                      string
		packages, root, artifacts []string
	}{
		{"packages without support artifacts", supportFixturePackages, nil, nil},
		{"missing installer", supportFixturePackages, rootEntries[:1], artifactEntries},
		{"missing submanifest", supportFixturePackages, rootEntries[1:], nil},
		{"missing package", withoutLastPackage, rootEntries, artifactEntries},
		{"duplicate package name", append(slices.Clone(withoutLastPackage), "openssh-server_2_amd64.deb"), rootEntries, artifactEntries},
		{"wrong package architecture", append(slices.Clone(withoutLastPackage), "libpam-runtime_1_amd64.deb"), rootEntries, artifactEntries},
		{"missing artifact", supportFixturePackages, rootEntries, artifactEntries[:len(artifactEntries)-1]},
	}
	for _, test := range cases {
		t.Run(test.name, func(t *testing.T) {
			dir, digest := sshSupportReleaseFixture(t, test.packages, test.root, test.artifacts)
			if _, err := verifyUpgradeRelease(t.Context(), dir, digest); err == nil {
				t.Fatal("aceitou composição de suporte SSH inválida")
			}
		})
	}
	t.Run("tampered artifact", func(t *testing.T) {
		dir, digest := sshSupportReleaseFixture(t, supportFixturePackages, rootEntries, artifactEntries)
		writeReleaseFixture(t, dir, supportDirectory+"authority.pem", []byte("tampered"))
		if _, err := verifyUpgradeRelease(t.Context(), dir, digest); err == nil {
			t.Fatal("aceitou certificado com SHA-256 incorreto")
		}
	})
	t.Run("intermediate symlink", func(t *testing.T) {
		dir, digest := sshSupportReleaseFixture(t, supportFixturePackages, rootEntries, artifactEntries)
		original := filepath.Join(dir, supportDirectory)
		moved := filepath.Join(dir, "support-sibling")
		if err := os.Rename(original, moved); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(moved, original); err != nil {
			t.Fatal(err)
		}
		if _, err := verifyUpgradeRelease(t.Context(), dir, digest); err == nil {
			t.Fatal("aceitou link simbólico no diretório intermediário de suporte")
		}
	})
}
