//go:build linux

package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

const activeConfig = "/etc/luminor/sbc/opensips.cfg"
const signalingUnit = "luminor-sbc-signaling.service"

var modulePath = regexp.MustCompile(`^/[A-Za-z0-9_/.-]+$`)

func main() {
	if err := run(); err != nil {
		log.Fatal(err)
	}
}

func run() error {
	dir := os.Getenv("LUMINOR_OPENSIPS_MODULE_DIR")
	if !modulePath.MatchString(dir) {
		return errors.New("OpenSIPS module directory is required")
	}
	modules := []byte("mpath=\"" + filepath.Clean(dir) + "/\"\n")
	raw, err := os.ReadFile(filepath.Join(os.Getenv("CREDENTIALS_DIRECTORY"), "postgres-dsn"))
	if err != nil || os.Getenv("CREDENTIALS_DIRECTORY") == "" {
		return errors.New("deployment database credential unavailable")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	pool, err := pgxpool.New(ctx, strings.TrimSpace(string(raw)))
	if err != nil {
		return errors.New("deployment database unavailable")
	}
	defer pool.Close()
	store := configuration.Store{Pool: pool}
	operation, err := store.ClaimDeployment(ctx)
	if errors.Is(err, configuration.ErrNotFound) {
		return nil
	}
	if err != nil {
		return errors.New("could not reserve deployment")
	}
	status, applyErr := apply(store, operation, modules)
	finish, stop := context.WithTimeout(context.Background(), 5*time.Second)
	defer stop()
	if err := store.CompleteDeployment(finish, operation.ID, status); err != nil {
		return fmt.Errorf("deployment %d: result %s could not be persisted; reconcile before retry", operation.ID, status)
	}
	return applyErr
}

func apply(store configuration.Store, operation configuration.Deployment, modules []byte) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	draft, err := store.Get(ctx, operation.RevisionID)
	if err != nil || fmt.Sprintf("%x", sha256.Sum256([]byte(draft.OpenSIPS))) != draft.OpenSIPSSHA256 {
		return "failed", errors.New("revision artifact unavailable or inconsistent")
	}
	previous, mode, err := readActiveConfig()
	if err != nil {
		return "failed", err
	}
	if operation.PreviousRevisionID != nil {
		base, err := store.Get(ctx, *operation.PreviousRevisionID)
		if err != nil || !bytes.Equal(previous, append(bytes.Clone(modules), base.OpenSIPS...)) {
			return "recovery_required", errors.New("active configuration differs from the last applied revision")
		}
	}
	next := append(bytes.Clone(modules), draft.OpenSIPS...)
	changed := !bytes.Equal(next, previous)
	if changed && !operation.RestartAuthorized {
		return "failed", errors.New("deployment requires explicit restart authorization")
	}
	file, err := stagedConfig(next, mode)
	if err != nil {
		return "failed", err
	}
	defer os.Remove(file)
	if err := validate(ctx, draft); err != nil {
		return "failed", errors.New("OpenSIPS did not validate the staged configuration")
	}
	approved, err := store.DeploymentApprovalCurrent(ctx, operation)
	if err != nil || !approved {
		return "failed", errors.New("recorded validation is no longer current")
	}
	if !changed {
		if err := exec.CommandContext(ctx, "/usr/bin/systemctl", "is-active", "--quiet", signalingUnit).Run(); err != nil {
			return "failed", errors.New("signaling service is unavailable")
		}
		return "applied", nil
	}
	backup, err := stagedConfig(previous, 0600)
	if err != nil {
		return "failed", err
	}
	defer os.Remove(backup)
	backupPath := fmt.Sprintf("%s.before-%d", activeConfig, operation.ID)
	if err := os.Link(backup, backupPath); err != nil {
		return "failed", errors.New("could not preserve the previous configuration")
	}
	if err := syncConfigDirectory(); err != nil {
		return "failed", err
	}
	if err := os.Rename(file, activeConfig); err != nil {
		return "failed", err
	}
	if err := activate(); err == nil {
		return "applied", nil
	}
	restored, err := stagedConfig(previous, mode)
	if err != nil {
		return "recovery_required", err
	}
	defer os.Remove(restored)
	if err := os.Rename(restored, activeConfig); err != nil {
		return "recovery_required", err
	}
	if err := activate(); err != nil {
		return "recovery_required", err
	}
	return "failed", errors.New("activation failed and the previous configuration was restored")
}

func validate(ctx context.Context, draft configuration.Draft) error {
	transport := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", "/run/luminor-sbc-agent/control.sock")
	}}
	defer transport.CloseIdleConnections()
	client := http.Client{Transport: transport, CheckRedirect: func(*http.Request, []*http.Request) error {
		return http.ErrUseLastResponse
	}}
	request, err := http.NewRequestWithContext(ctx, http.MethodPost,
		"http://localhost/v1/config/validate", bytes.NewReader(draft.Profile))
	if err != nil {
		return err
	}
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("X-Luminor-Artifact-SHA256", draft.OpenSIPSSHA256)
	response, err := client.Do(request)
	if err != nil {
		return err
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return errors.New("Node Agent declined the revision")
	}
	return nil
}

func readActiveConfig() ([]byte, os.FileMode, error) {
	info, err := os.Lstat(activeConfig)
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0004 == 0 || info.Mode().Perm()&0022 != 0 {
		return nil, 0, errors.New("active configuration must be a regular file readable by the signaling service")
	}
	file, err := os.Open(activeConfig)
	if err != nil {
		return nil, 0, err
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, configuration.MaxArtifactBytes+4097))
	if err != nil || len(data) == 0 || len(data) > configuration.MaxArtifactBytes+4096 {
		return nil, 0, errors.New("active configuration could not be read within size limits")
	}
	return data, info.Mode().Perm(), nil
}

func stagedConfig(data []byte, mode os.FileMode) (string, error) {
	file, err := os.CreateTemp(filepath.Dir(activeConfig), ".opensips-config-*")
	if err != nil {
		return "", err
	}
	name := file.Name()
	_, err = file.Write(data)
	if err == nil {
		err = file.Chmod(mode)
	}
	if err == nil {
		err = file.Sync()
	}
	err = errors.Join(err, file.Close())
	if err != nil {
		os.Remove(name)
		return "", err
	}
	return name, nil
}

func syncConfigDirectory() error {
	dir, err := os.Open(filepath.Dir(activeConfig))
	if err != nil {
		return err
	}
	defer dir.Close()
	return dir.Sync()
}

func activate() error {
	if err := syncConfigDirectory(); err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
	defer cancel()
	if err := exec.CommandContext(ctx, "/usr/bin/systemctl", "restart", signalingUnit).Run(); err != nil {
		return err
	}
	return exec.CommandContext(ctx, "/usr/bin/systemctl", "is-active", "--quiet", signalingUnit).Run()
}
