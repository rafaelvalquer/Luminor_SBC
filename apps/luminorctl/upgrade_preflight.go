package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"regexp"
	"runtime"
	"slices"
	"strings"
)

const (
	releaseManifestSize    = 16 << 10
	releaseArtifactSize    = 1 << 30
	legacyPackageCount     = 7
	diagnosticPackageCount = 2
	toolkitPackageCount    = 22
	packageManifest        = "packages/SHA256SUMS"
	toolkitManifest        = "installer/diagnostics-packages.txt"
	supportDirectory       = "installer/support-ssh/"
	supportManifest        = supportDirectory + "SHA256SUMS"
	supportInstaller       = supportDirectory + "install-host.sh"
)

var unifiedManifestEntries = []string{
	"alpha.tar.gz", packageManifest, "installer/install.sh",
	"installer/install-telemetry.sh", "installer/preflight.sh", "lab/install-alpha-console.sh",
}
var registrantManifestEntries = []string{
	"installer/registrant.py", "installer/registrant/standard-create.sql", "installer/registrant/registrant-create.sql",
}
var supportManifestEntries = []string{
	"luminor-support-ssh", "pam_luminor_support.so", "luminor-support-sshd", "sshd_config.example", "authority.pem",
}
var supportPackageSuffixes = map[string]string{
	"openssh-server": "_amd64.deb", "openssh-client": "_amd64.deb", "openssh-sftp-server": "_amd64.deb",
	"libedit2": "_amd64.deb", "libfido2-1": "_amd64.deb", "libcbor0.10": "_amd64.deb",
	"libwrap0": "_amd64.deb", "libwtmpdb0": "_amd64.deb", "lsb-base": "_all.deb",
	"runit-helper": "_all.deb", "libtext-charwidth-perl": "_amd64.deb", "libtext-wrapi18n-perl": "_all.deb",
	"sensible-utils": "_all.deb", "ucf": "_all.deb", "libpam0g": "_amd64.deb",
	"libpam-modules": "_amd64.deb", "libpam-modules-bin": "_amd64.deb", "libpam-runtime": "_all.deb",
}
var releasePackageName = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._+%:~-]*\.deb$`)
var releaseToolkitEntry = regexp.MustCompile(`^([a-z0-9][a-z0-9+.-]+) [a-zA-Z0-9][a-zA-Z0-9+._-]+$`)

type releaseEntry struct {
	name string
	sum  [sha256.Size]byte
}

type upgradeCheck struct {
	Schema   int    `json:"schema_version"`
	Status   string `json:"status"`
	Version  string `json:"cli_version"`
	Platform string `json:"observed_platform"`
	Scope    string `json:"scope"`
	Verified int    `json:"verified_files"`
	Executor string `json:"executor"`
}

func upgradeCommand(ctx, maintenanceContext context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	if len(args) == 0 {
		return dependencyCommand(ctx, "upgrade", "Informe --check ou --apply --alpha-only. Consulte --help.", args, out, errOut, asJSON)
	}
	const usage = "--check --release-dir DIRETÃ“RIO --manifest-sha256 SHA256\n" +
		"       luminorctl [--json] upgrade --apply --alpha-only --release-dir ABS --manifest-sha256 SHA256"
	return command(ctx, "upgrade", usage, args, out, errOut, asJSON, func(flags *flag.FlagSet) action {
		check := flags.Bool("check", false, "conferir o manifesto e os hashes da release local")
		apply := flags.Bool("apply", false, "executar a atualizaÃ§Ã£o do plano administrativo")
		alphaOnly := flags.Bool("alpha-only", false, "manter os pacotes de configuraÃ§Ã£o, sinalizaÃ§Ã£o e mÃ­dia")
		release := flags.String("release-dir", "", "diretÃ³rio do bundle unificado")
		sha := flags.String("manifest-sha256", "", "SHA-256 do manifesto obtido de fonte confiÃ¡vel")
		return func(ctx context.Context, w io.Writer, jsonOutput bool) error {
			digest, valid := releaseDigest(*sha)
			set := make(map[string]bool)
			flags.Visit(func(option *flag.Flag) { set[option.Name] = true })
			if *apply {
				if set["check"] || !*alphaOnly || !valid || !recoveryPath(*release) {
					return usageError("informe --apply --alpha-only, --release-dir absoluto e --manifest-sha256 com 64 dÃ­gitos hexadecimais")
				}
				return executeAlphaUpgrade(maintenanceContext, w, jsonOutput, *release, digest)
			}
			if set["apply"] || set["alpha-only"] {
				return usageError("use --apply e --alpha-only fora do modo --check")
			}
			if !*check || *release == "" || !valid {
				return usageError("informe --check, --release-dir e --manifest-sha256 com 64 dÃ­gitos hexadecimais")
			}
			report := upgradeCheck{
				Schema: schemaVersion, Status: "failed", Version: version,
				Platform: upgradeRuntimePlatform(), Scope: "manifest_integrity", Executor: "unavailable",
			}
			count, err := verifyUpgradeRelease(ctx, *release, digest)
			if err == nil {
				report.Status, report.Verified = "verified", count
			}
			if jsonOutput {
				if writeErr := emit(w, report); writeErr != nil {
					return writeErr
				}
			} else if _, writeErr := fmt.Fprintf(w,
				"Integridade da release: %s Â· arquivos verificados: %d\nCLI %s Â· plataforma observada: %s Â· executor: indisponÃ­vel\n",
				report.Status, report.Verified, report.Version, report.Platform); writeErr != nil {
				return writeErr
			}
			return err
		}
	})
}

func upgradeRuntimePlatform() string {
	if runtime.GOOS != "linux" || runtime.GOARCH != "amd64" {
		return "different_runtime"
	}
	data, err := readLocal("/etc/os-release", 8192)
	if err != nil {
		return "unknown"
	}
	values := make(map[string]string, 2)
	for line := range strings.SplitSeq(string(data), "\n") {
		name, value, ok := strings.Cut(line, "=")
		if ok && (name == "ID" || name == "VERSION_ID") {
			values[name] = strings.Trim(value, `"'`)
		}
	}
	if values["ID"] == "" || values["VERSION_ID"] == "" {
		return "unknown"
	}
	if values["ID"] == "debian" && values["VERSION_ID"] == "13" {
		return "debian_13_amd64_runtime"
	}
	return "different_runtime"
}

func releaseDigest(text string) (sum [sha256.Size]byte, valid bool) {
	if len(text) == sha256.Size*2 {
		n, err := hex.Decode(sum[:], []byte(text))
		valid = err == nil && n == sha256.Size
	}
	return
}

func releaseEntries(data []byte, count int, allowed func(string) bool) ([]releaseEntry, error) {
	lines := strings.Split(strings.TrimSuffix(string(data), "\n"), "\n")
	if len(lines) != count {
		return nil, errors.New("quantidade inesperada de entradas no manifesto")
	}
	entries := make([]releaseEntry, 0, count)
	seen := make(map[string]bool, count)
	for _, line := range lines {
		text, name, separated := strings.Cut(line, "  ")
		sum, valid := releaseDigest(text)
		if !separated || !valid || !allowed(name) || seen[name] {
			return nil, errors.New("entrada invÃ¡lida, inesperada ou duplicada no manifesto")
		}
		seen[name] = true
		entries = append(entries, releaseEntry{name, sum})
	}
	return entries, nil
}

func releasePackageEntries(data []byte, toolkit map[string]bool, registrant, support bool) ([]releaseEntry, error) {
	count := bytes.Count(bytes.TrimSuffix(data, []byte("\n")), []byte("\n")) + 1
	entries, err := releaseEntries(data, count, releasePackageName.MatchString)
	if err != nil {
		return nil, err
	}
	tls := map[string]bool{"opensips-tls-module": false, "opensips-tls-openssl-module": false, "opensips-tlsmgm-module": false}
	tlsCount := 0
	registrantPackages := map[string]string{
		"opensips-postgres-module": "_amd64.deb",
		"postgresql-client":        "_all.deb",
		"libnss-systemd":           "_amd64.deb",
	}
	registrantCount := 0
	supportPackages := make(map[string]bool, len(supportPackageSuffixes))
	for _, entry := range entries {
		name, fileVersion, _ := strings.Cut(entry.name, "_")
		if suffix, isRegistrant := registrantPackages[name]; isRegistrant {
			version, matches := strings.CutSuffix(fileVersion, suffix)
			if !registrant || suffix == "" || !matches || version == "" || strings.Contains(version, "_") {
				return nil, errors.New("pacote REGISTER invÃ¡lido ou duplicado no manifesto")
			}
			registrantPackages[name] = ""
			registrantCount++
		}
		if suffix, isSupport := supportPackageSuffixes[name]; isSupport {
			version, matches := strings.CutSuffix(fileVersion, suffix)
			if !support || supportPackages[name] || !matches || version == "" || strings.Contains(version, "_") {
				return nil, errors.New("pacote de suporte SSH inválido ou duplicado no manifesto")
			}
			supportPackages[name] = true
		}
		if seen, isTLS := tls[name]; isTLS {
			version, amd64 := strings.CutSuffix(fileVersion, "_amd64.deb")
			if seen || !amd64 || version == "" || strings.Contains(version, "_") {
				return nil, errors.New("mÃ³dulo TLS OpenSIPS invÃ¡lido ou duplicado no manifesto")
			}
			tls[name] = true
			tlsCount++
		}
	}
	if tlsCount != 0 && tlsCount != len(tls) {
		return nil, errors.New("o manifesto deve incluir o conjunto completo de mÃ³dulos TLS OpenSIPS")
	}
	if registrant && registrantCount != len(registrantPackages) {
		return nil, errors.New("o manifesto deve incluir o conjunto completo de pacotes REGISTER")
	}
	if support && len(supportPackages) != len(supportPackageSuffixes) {
		return nil, errors.New("o manifesto deve incluir o conjunto completo de pacotes de suporte SSH")
	}
	baseCount := count - tlsCount - registrantCount - len(supportPackages)
	if toolkit != nil {
		if baseCount != legacyPackageCount+len(toolkit) {
			return nil, errors.New("quantidade inesperada de entradas no manifesto de pacotes")
		}
		for _, entry := range entries {
			name, _, _ := strings.Cut(entry.name, "_")
			if seen, isTool := toolkit[name]; isTool {
				if seen || !(strings.HasSuffix(entry.name, "_amd64.deb") || strings.HasSuffix(entry.name, "_all.deb")) {
					return nil, errors.New("pacote de diagnÃ³stico invÃ¡lido ou duplicado no manifesto")
				}
				toolkit[name] = true
			}
		}
		for name, seen := range toolkit {
			if !seen {
				return nil, fmt.Errorf("o manifesto de pacotes deve incluir %s", name)
			}
		}
		return entries, nil
	}
	if baseCount != legacyPackageCount && baseCount != legacyPackageCount+diagnosticPackageCount {
		return nil, errors.New("quantidade inesperada de entradas no manifesto de pacotes")
	}
	if baseCount == legacyPackageCount+diagnosticPackageCount {
		tools := map[string]bool{"htop": false, "sngrep": false}
		for _, entry := range entries {
			name, _, _ := strings.Cut(entry.name, "_")
			if seen, isTool := tools[name]; isTool {
				if seen || !strings.HasSuffix(entry.name, "_amd64.deb") {
					return nil, errors.New("pacote de diagnÃ³stico invÃ¡lido ou duplicado no manifesto")
				}
				tools[name] = true
			}
		}
		if !tools["htop"] || !tools["sngrep"] {
			return nil, errors.New("o manifesto deve incluir htop e sngrep")
		}
	}
	return entries, nil
}

func readReleaseToolkit(data []byte) (map[string]bool, error) {
	tools := make(map[string]bool, toolkitPackageCount)
	for line := range strings.SplitSeq(strings.TrimSuffix(string(data), "\n"), "\n") {
		fields := releaseToolkitEntry.FindStringSubmatch(line)
		if fields == nil {
			return nil, errors.New("entrada invÃ¡lida no catÃ¡logo de diagnÃ³stico")
		}
		if _, exists := tools[fields[1]]; exists {
			return nil, errors.New("pacote duplicado no catÃ¡logo de diagnÃ³stico")
		}
		tools[fields[1]] = false
	}
	if len(tools) != toolkitPackageCount {
		return nil, errors.New("quantidade inesperada de ferramentas no catÃ¡logo")
	}
	for _, name := range []string{"htop", "sngrep", "tcpdump", "tshark", "mtr-tiny", "sysstat", "iproute2", "curl", "openssl"} {
		if _, found := tools[name]; !found {
			return nil, fmt.Errorf("o catÃ¡logo de diagnÃ³stico deve incluir %s", name)
		}
	}
	return tools, nil
}

func verifyUpgradeRelease(ctx context.Context, directory string, expected [sha256.Size]byte) (int, error) {
	return verifyUpgradeReleaseTo(ctx, directory, expected, "")
}

func verifyUpgradeReleaseTo(ctx context.Context, directory string, expected [sha256.Size]byte, stage string) (int, error) {
	if err := ctx.Err(); err != nil {
		return 0, err
	}
	root, err := openReleaseDirectory(directory)
	if err != nil {
		return 0, errors.New("diretÃ³rio da release inacessÃ­vel ou invÃ¡lido")
	}
	defer root.Close()
	manifest, err := readReleaseManifest(ctx, root, "SHA256SUMS", expected)
	if err != nil {
		return 0, err
	}
	count := bytes.Count(bytes.TrimSuffix(manifest, []byte("\n")), []byte("\n")) + 1
	entries, err := releaseEntries(manifest, count, func(name string) bool {
		return slices.Contains(unifiedManifestEntries, name) || slices.Contains(registrantManifestEntries, name) ||
			name == toolkitManifest || name == supportManifest || name == supportInstaller
	})
	if err != nil {
		return 0, err
	}
	byName := make(map[string]releaseEntry, len(entries))
	for _, entry := range entries {
		byName[entry.name] = entry
	}
	for _, name := range unifiedManifestEntries {
		if _, ok := byName[name]; !ok {
			return 0, fmt.Errorf("entrada obrigatória ausente no manifesto: %s", name)
		}
	}
	registrantCount := 0
	for _, name := range registrantManifestEntries {
		if _, ok := byName[name]; ok {
			registrantCount++
		}
	}
	registrant := registrantCount != 0
	if registrant && registrantCount != len(registrantManifestEntries) {
		return 0, errors.New("o manifesto deve incluir o conjunto completo de arquivos REGISTER")
	}
	supportIndex, support := byName[supportManifest]
	if _, hasInstaller := byName[supportInstaller]; support != hasInstaller {
		return 0, errors.New("o manifesto deve incluir o conjunto completo de arquivos de suporte SSH")
	}
	var remaining int64 = releaseArtifactSize
	var supportFiles []releaseEntry
	if support {
		data, err := readReleaseManifest(ctx, root, supportIndex.name, supportIndex.sum)
		if err != nil {
			return 0, err
		}
		supportFiles, err = releaseEntries(data, len(supportManifestEntries), func(name string) bool {
			return slices.Contains(supportManifestEntries, name)
		})
		if err != nil {
			return 0, err
		}
		for _, entry := range supportFiles {
			entry.name = supportDirectory + entry.name
			if err := verifyReleaseArtifact(ctx, root, entry, &remaining); err != nil {
				return 0, err
			}
		}
	}
	var toolkit map[string]bool
	if entry, ok := byName[toolkitManifest]; ok {
		data, err := readReleaseManifest(ctx, root, entry.name, entry.sum)
		if err != nil {
			return 0, err
		}
		toolkit, err = readReleaseToolkit(data)
		if err != nil {
			return 0, err
		}
	}
	packageIndex := byName[packageManifest]
	data, err := readReleaseManifest(ctx, root, packageIndex.name, packageIndex.sum)
	if err != nil {
		return 0, err
	}
	packages, err := releasePackageEntries(data, toolkit, registrant, support)
	if err != nil {
		return 0, err
	}
	var selected map[string]bool
	if stage != "" {
		selected, err = alphaStagePackageFiles(packages)
		if err != nil {
			return 0, err
		}
	}
	for _, entry := range entries {
		if entry.name == toolkitManifest || entry.name == packageManifest || entry.name == supportManifest {
			continue
		}
		if entry.name == "alpha.tar.gz" && stage != "" {
			err = stageReleaseArtifact(ctx, root, entry, &remaining, stage)
		} else {
			err = verifyReleaseArtifact(ctx, root, entry, &remaining)
		}
		if err != nil {
			return 0, err
		}
	}
	for _, entry := range packages {
		filename := entry.name
		entry.name = "packages/" + entry.name
		if selected[filename] {
			err = stageReleaseArtifact(ctx, root, entry, &remaining, stage)
		} else {
			err = verifyReleaseArtifact(ctx, root, entry, &remaining)
		}
		if err != nil {
			return 0, err
		}
	}
	return 1 + len(entries) + len(packages) + len(supportFiles), ctx.Err()
}

func readReleaseManifest(ctx context.Context, root *os.File, name string, expected [sha256.Size]byte) ([]byte, error) {
	var data bytes.Buffer
	if _, err := copyReleaseFile(ctx, root, name, &data, releaseManifestSize); err != nil {
		return nil, err
	}
	if sha256.Sum256(data.Bytes()) != expected {
		return nil, fmt.Errorf("SHA-256 divergente em %s", name)
	}
	return data.Bytes(), nil
}

func verifyReleaseArtifact(ctx context.Context, root *os.File, entry releaseEntry, remaining *int64) error {
	return copyVerifiedReleaseArtifact(ctx, root, entry, remaining, io.Discard)
}

func copyVerifiedReleaseArtifact(ctx context.Context, root *os.File, entry releaseEntry, remaining *int64, destination io.Writer) error {
	hash := sha256.New()
	count, err := copyReleaseFile(ctx, root, entry.name, io.MultiWriter(destination, hash), *remaining)
	if err != nil {
		return err
	}
	if !bytes.Equal(hash.Sum(nil), entry.sum[:]) {
		return fmt.Errorf("SHA-256 divergente em %s", entry.name)
	}
	*remaining -= count
	return nil
}

type releaseReader struct {
	ctx context.Context
	io.Reader
}

func (reader releaseReader) Read(buffer []byte) (int, error) {
	if err := reader.ctx.Err(); err != nil {
		return 0, err
	}
	return reader.Reader.Read(buffer)
}

func copyReleaseFile(ctx context.Context, root *os.File, name string, destination io.Writer, limit int64) (int64, error) {
	if err := ctx.Err(); err != nil {
		return 0, err
	}
	file, err := openReleaseEntry(root, name)
	if err != nil {
		return 0, fmt.Errorf("arquivo regular inacessÃ­vel na release: %s", name)
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() {
		return 0, fmt.Errorf("entrada nÃ£o regular na release: %s", name)
	}
	if info.Size() > limit {
		return 0, fmt.Errorf("limite de leitura da release excedido em %s", name)
	}
	count, err := io.Copy(destination, io.LimitReader(releaseReader{ctx, file}, limit+1))
	if err != nil {
		return 0, fmt.Errorf("leitura interrompida em %s: %w", name, err)
	}
	if count > limit {
		return 0, fmt.Errorf("limite de leitura da release excedido em %s", name)
	}
	return count, ctx.Err()
}
