package main

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

const (
	alphaUpgradeScope = "debian13_alpha_only"
)

var errAlphaUpgradeUnavailable = errors.New("O executor empacotado de atualização Alpha não pôde ser iniciado.")

func alphaStagePackageFiles(entries []releaseEntry) (map[string]bool, error) {
	required := map[string]string{
		"luminor-sbc-config":           "",
		"luminor-sbc-opensips-modules": "",
		"luminor-sbc-rtpengine":        "",
	}
	for _, entry := range entries {
		name, _, ok := strings.Cut(entry.name, "_")
		if previous, selected := required[name]; ok && selected {
			if previous != "" {
				return nil, fmt.Errorf("pacote Alpha ambíguo no manifesto: %s", name)
			}
			required[name] = entry.name
		}
	}
	selected := make(map[string]bool, len(required))
	for name, filename := range required {
		if filename == "" {
			return nil, fmt.Errorf("pacote necessário para a atualização Alpha ausente: %s", name)
		}
		selected[filename] = true
	}
	return selected, nil
}

func stageReleaseArtifact(ctx context.Context, root *os.File, entry releaseEntry, remaining *int64, stage string) error {
	target := filepath.Join(stage, filepath.Base(entry.name))
	file, err := os.OpenFile(target, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return errors.New("não foi possível preparar um arquivo da atualização Alpha")
	}
	if err := copyVerifiedReleaseArtifact(ctx, root, entry, remaining, file); err != nil {
		_ = file.Close()
		return err
	}
	permissionErr := file.Chmod(0600)
	closeErr := file.Close()
	if permissionErr != nil || closeErr != nil {
		return errors.New("não foi possível concluir a cópia protegida da atualização Alpha")
	}
	return nil
}

func executeAlphaUpgrade(ctx context.Context, out io.Writer, asJSON bool, directory string, digest [sha256.Size]byte) error {
	report := recoveryResult{
		Schema: schemaVersion, Operation: "upgrade_alpha", Scope: alphaUpgradeScope, Status: "unavailable",
	}
	switch {
	case ctx.Err() != nil:
		report.Status, report.Reason = "canceled", "Atualização cancelada antes de iniciar."
	case upgradeRuntimePlatform() != "debian_13_amd64_runtime" || os.Geteuid() != 0 || os.Getegid() != 0:
		report.Reason = "A atualização Alpha exige root em Debian 13 amd64."
	default:
		err := runAlphaUpgrade(ctx, directory, digest)
		var failure *exec.ExitError
		switch {
		case err == nil:
			code := 0
			report.Status, report.ExitCode = "completed", &code
		case errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded):
			report.Status, report.Reason = "canceled", "Atualização cancelada antes de iniciar."
		case errors.As(err, &failure):
			code := failure.ExitCode()
			report.Status, report.ExitCode = "failed", &code
			report.Reason = "O executor de atualização Alpha encerrou com falha. Confira o estado instalado antes de repetir."
		case errors.Is(err, errAlphaUpgradeUnavailable):
			report.Reason = err.Error()
		default:
			report.Status, report.Reason = "failed", err.Error()
		}
	}
	if asJSON {
		if err := emit(out, report); err != nil {
			return err
		}
	}
	if report.Reason != "" {
		return errors.New(report.Reason)
	}
	if !asJSON {
		_, err := fmt.Fprintln(out, "Atualização Alpha concluída.")
		return err
	}
	return nil
}

func alphaUpgradeExecutor() (string, string, error) {
	const root = "/opt/luminor/sbc/alpha"
	link, err := os.Readlink(filepath.Join(root, "current"))
	if err != nil {
		return "", "", errAlphaUpgradeUnavailable
	}
	revision, ok := strings.CutPrefix(link, "releases/")
	if !ok || !backupRevision.MatchString(revision) {
		return "", "", errAlphaUpgradeUnavailable
	}
	directory := filepath.Join(root, link, "installer")
	parent, err := os.Lstat(directory)
	if errors.Is(err, os.ErrNotExist) {
		// Older Alpha payloads use the fixed executor in the Debian package.
		directory = recoveryDirectory
		parent, err = os.Lstat(directory)
	}
	if err != nil || !parent.IsDir() || !ownedBundleParent(parent) {
		return "", "", errAlphaUpgradeUnavailable
	}
	// Check the path from the host root so a writable ancestor or a second
	// symlink cannot redirect execution to a different script.
	for path := filepath.Dir(directory); path != "/"; path = filepath.Dir(path) {
		info, err := os.Lstat(path)
		if err != nil || !info.IsDir() || !ownedBundleParent(info) {
			return "", "", errAlphaUpgradeUnavailable
		}
	}
	helper := filepath.Join(directory, "upgrade-alpha.sh")
	info, err := os.Lstat(helper)
	if err != nil || !info.Mode().IsRegular() || !ownedBundleParent(info) {
		return "", "", errAlphaUpgradeUnavailable
	}
	return helper, link, nil
}

func runAlphaUpgrade(ctx context.Context, directory string, digest [sha256.Size]byte) error {
	stage, err := os.MkdirTemp("/run", "luminor-upgrade-alpha-")
	if err != nil {
		return errors.New("não foi possível preparar o diretório privado da atualização Alpha")
	}
	defer os.RemoveAll(stage)
	if err := os.Chmod(stage, 0700); err != nil {
		return errors.New("não foi possível proteger o diretório da atualização Alpha")
	}
	if _, err := verifyUpgradeReleaseTo(ctx, directory, digest, stage); err != nil {
		return err
	}
	helper, active, err := alphaUpgradeExecutor()
	if err != nil {
		return err
	}
	command := exec.Command("/usr/bin/bash", "--", helper, stage)
	command.Dir = "/"
	command.Env = []string{"PATH=/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL=C.UTF-8", "LUMINOR_ALPHA_UPGRADE_FROM=" + active}
	return runRecoveryProcess(ctx, command)
}
