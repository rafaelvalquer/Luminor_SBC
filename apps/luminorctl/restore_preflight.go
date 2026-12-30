package main

import (
	"context"
	"crypto/sha256"
	"errors"
	"flag"
	"fmt"
	"io"
	"regexp"
	"slices"
	"strings"
)

const backupRevisionFile = "revision.txt"

var backupRevision = regexp.MustCompile(`^[0-9a-f]{40}$`)

var recoveryManifestEntries = []string{
	"backup.dump", "opensips.cfg", "rtpengine.conf", "profile.json",
	backupRevisionFile, "counts.txt", "totp-key", "initial-admin-password",
}

type restoreCheck struct {
	Schema         int      `json:"schema_version"`
	Status         string   `json:"status"`
	Scope          string   `json:"scope"`
	SourceFormat   string   `json:"source_format"`
	BackupRevision string   `json:"backup_revision,omitempty"`
	TargetRevision string   `json:"target_revision"`
	Verified       int      `json:"verified_files"`
	Executor       string   `json:"executor"`
	Impact         []string `json:"potential_impact"`
}

func restoreCommand(ctx, recoveryContext context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	if len(args) == 0 {
		return dependencyCommand(ctx, "restore", "Informe --check, --apply ou --recover. Consulte --help.", args, out, errOut, asJSON)
	}
	const usage = "--check --backup-dir DIRETÓRIO --manifest-sha256 SHA256 --target-revision REVISÃO\n" +
		"       luminorctl [--json] restore --apply --backup-dir ABS --manifest-sha256 SHA256 --archive-root ABS\n" +
		"       luminorctl [--json] restore --recover"
	return command(ctx, "restore", usage, args, out, errOut, asJSON, func(flags *flag.FlagSet) action {
		check := flags.Bool("check", false, "conferir o manifesto de recuperação e a revisão de destino informada")
		apply := flags.Bool("apply", false, "restaurar snapshot coordenado em Debian 13 QEMU isolado")
		recover := flags.Bool("recover", false, "retomar restauração coordenada interrompida")
		directory := flags.String("backup-dir", "", "diretório privado do conjunto de recuperação")
		sha := flags.String("manifest-sha256", "", "SHA-256 do manifesto obtido de fonte confiável")
		target := flags.String("target-revision", "", "revisão Alpha de destino, com 40 dígitos hexadecimais minúsculos")
		archive := flags.String("archive-root", "", "caminho absoluto do volume de arquivos frios")
		return func(ctx context.Context, w io.Writer, jsonOutput bool) error {
			set := make(map[string]bool)
			flags.Visit(func(option *flag.Flag) { set[option.Name] = true })
			if *recover {
				if len(set) != 1 {
					return usageError("--recover é uma operação independente")
				}
				return executeRecovery(recoveryContext, w, jsonOutput, "restore_recover", restoreHelper, "--recover")
			}
			digest, valid := releaseDigest(*sha)
			if *apply {
				if set["check"] || set["recover"] || set["target-revision"] {
					return usageError("--apply só aceita --backup-dir, --manifest-sha256 e --archive-root")
				}
				if !valid || !recoveryPath(*directory) || !recoveryPath(*archive) {
					return usageError("--apply exige --backup-dir e --archive-root absolutos e --manifest-sha256 com 64 dígitos hexadecimais")
				}
				return executeRecovery(recoveryContext, w, jsonOutput, "restore", restoreHelper,
					*directory, strings.ToLower(*sha), *archive)
			}
			if set["apply"] || set["recover"] || set["archive-root"] {
				return usageError("--check só aceita --backup-dir, --manifest-sha256 e --target-revision")
			}
			if !*check || *directory == "" || !valid || !backupRevision.MatchString(*target) {
				return usageError("informe --check, --backup-dir, --manifest-sha256 (64 hex) e --target-revision (40 hex minúsculos)")
			}
			report := restoreCheck{
				Schema: schemaVersion, Status: "failed", Scope: "manifest_integrity_and_revision_match",
				SourceFormat: "integrated_debian13_lab", TargetRevision: *target, Executor: "unavailable",
				Impact: []string{"service_interruption", "database_replacement", "credential_and_configuration_replacement"},
			}
			var err error
			report.BackupRevision, report.Verified, err = verifyRecoveryBackup(ctx, *directory, digest)
			if err == nil {
				if report.BackupRevision == report.TargetRevision {
					report.Status = "verified"
				} else {
					report.Status = "revision_mismatch"
					err = errors.New("a revisão do backup difere da revisão de destino informada")
				}
			}
			if jsonOutput {
				if writeErr := emit(w, report); writeErr != nil {
					return writeErr
				}
			} else {
				if _, writeErr := fmt.Fprintf(w,
					"Manifesto e revisão de recuperação: %s · arquivos verificados: %d\nRevisão do backup: %s · destino informado: %s\nExecutor indisponível. Impacto potencial: interrupção de serviços e substituição do banco, das credenciais e da configuração.\n",
					report.Status, report.Verified, report.BackupRevision, report.TargetRevision); writeErr != nil {
					return writeErr
				}
			}
			return err
		}
	})
}

func verifyRecoveryBackup(ctx context.Context, directory string, expected [sha256.Size]byte) (string, int, error) {
	if err := ctx.Err(); err != nil {
		return "", 0, err
	}
	root, err := openReleaseDirectory(directory)
	if err != nil {
		return "", 0, errors.New("diretório de recuperação inacessível ou inválido")
	}
	defer root.Close()
	info, err := root.Stat()
	if err != nil || info.Mode().Perm()&0077 != 0 {
		return "", 0, errors.New("o diretório de recuperação deve ser privado, sem permissões de grupo ou outros")
	}
	manifest, err := readReleaseManifest(ctx, root, "SHA256SUMS", expected)
	if err != nil {
		return "", 0, err
	}
	entries, err := releaseEntries(manifest, len(recoveryManifestEntries), func(name string) bool {
		return slices.Contains(recoveryManifestEntries, name)
	})
	if err != nil {
		return "", 0, err
	}
	var revision string
	var remaining int64 = releaseArtifactSize
	for _, entry := range entries {
		if entry.name == backupRevisionFile {
			data, err := readReleaseManifest(ctx, root, entry.name, entry.sum)
			if err != nil {
				return "", 0, err
			}
			revision = strings.TrimSuffix(string(data), "\n")
			if !backupRevision.MatchString(revision) {
				return "", 0, errors.New("revisão do backup inválida")
			}
			continue
		}
		if err := verifyReleaseArtifact(ctx, root, entry, &remaining); err != nil {
			return "", 0, err
		}
	}
	return revision, 1 + len(entries), ctx.Err()
}
