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
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

const activeConfig = "/etc/luminor/sbc/opensips.cfg"
const signalingUnit = "luminor-sbc-signaling.service"
const agentControlSocket = "/run/luminor-sbc-agent/control.sock"

var modulePath = regexp.MustCompile(`^/[A-Za-z0-9_/.-]+$`)

func main() {
	if err := run(); err != nil {
		log.Fatal(err)
	}
}

func run() error {
	var recoveryID int64
	if len(os.Args) != 1 {
		if len(os.Args) != 3 || os.Args[1] != "recover" {
			return errors.New("usage: luminor-config-deploy [recover ID]")
		}
		id, err := strconv.ParseInt(os.Args[2], 10, 64)
		if err != nil || id <= 0 {
			return errors.New("invalid recovery operation ID")
		}
		recoveryID = id
	}
	var legacyPrefix []byte
	if dir := os.Getenv("LUMINOR_OPENSIPS_MODULE_DIR"); modulePath.MatchString(dir) {
		legacyPrefix = []byte("mpath=\"" + filepath.Clean(dir) + "/\"\n")
	}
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
	lock, err := os.OpenFile(activeConfig+".deployment-lock", os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		return err
	}
	defer lock.Close()
	if err := syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		return fmt.Errorf("cannot lock local deployment: %w", err)
	}
	if recoveryID != 0 {
		return recoverDeployment(ctx, store, recoveryID, legacyPrefix)
	}
	operation, err := store.ClaimDeployment(ctx)
	if errors.Is(err, configuration.ErrNotFound) {
		return nil
	}
	if err != nil {
		return errors.New("could not reserve deployment")
	}
	status, applyErr := apply(store, operation, legacyPrefix)
	finish, stop := context.WithTimeout(context.Background(), 5*time.Second)
	defer stop()
	if err := store.CompleteDeployment(finish, operation.ID, status); err != nil {
		return fmt.Errorf("deployment %d: result %s could not be persisted; reconcile before retry", operation.ID, status)
	}
	return applyErr
}

func matchesRevision(config []byte, artifact string, legacyPrefix []byte) bool {
	return string(config) == artifact ||
		(len(legacyPrefix) != 0 && bytes.HasPrefix(config, legacyPrefix) && string(config[len(legacyPrefix):]) == artifact)
}

func apply(store configuration.Store, operation configuration.Deployment, legacyPrefix []byte) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	draft, err := store.Get(ctx, operation.RevisionID)
	if err != nil || fmt.Sprintf("%x", sha256.Sum256(draft.Profile)) != draft.ProfileSHA256 ||
		fmt.Sprintf("%x", sha256.Sum256([]byte(draft.OpenSIPS))) != draft.OpenSIPSSHA256 {
		return "failed", errors.New("revision profile or artifact unavailable or inconsistent")
	}
	if err := configuration.CheckDeployableArtifact(draft.OpenSIPS); err != nil {
		return "failed", err
	}
	previous, mode, err := readActiveConfig()
	if err != nil {
		return "failed", err
	}
	ngIdentity, err := configuration.NGIdentityRequired()
	if err != nil {
		return "failed", err
	}
	if err := configuration.CheckNGIdentityArtifact(draft.OpenSIPS, ngIdentity); err != nil {
		return "failed", err
	}
	if err := configuration.CheckNGIdentityArtifact(string(previous), ngIdentity); err != nil {
		return "recovery_required", errors.New("active revision does not match the installed B2B NG identity capability; coordinated transition required")
	}
	registrant, err := configuration.RegistrantEnabled()
	if err != nil {
		return "failed", err
	}
	if err := configuration.CheckRegistrantArtifact(draft.OpenSIPS, registrant); err != nil {
		return "failed", err
	}
	if err := configuration.CheckRegistrantArtifact(string(previous), registrant); err != nil {
		return "recovery_required", errors.New("active revision does not match the local SIP registrant selection")
	}
	if operation.PreviousRevisionID != nil {
		base, err := store.Get(ctx, *operation.PreviousRevisionID)
		if err != nil || !matchesRevision(previous, base.OpenSIPS, legacyPrefix) {
			return "recovery_required", errors.New("active configuration differs from the last applied revision")
		}
	}
	next := []byte(draft.OpenSIPS)
	changed := !bytes.Equal(next, previous)
	if changed && !operation.RestartAuthorized {
		return "failed", errors.New("deployment requires explicit restart authorization")
	}
	file, err := stagedConfig(next, mode)
	if err != nil {
		return "failed", err
	}
	defer os.Remove(file)
	if err := validate(ctx, draft, agentControlSocket); err != nil {
		return "failed", fmt.Errorf("deployment %d revision %d: OpenSIPS did not validate the staged configuration: %w",
			operation.ID, operation.RevisionID, err)
	}
	const launcher = "/usr/lib/luminor/sbc/opensips-runtime.sh"
	if err := checkFixedG722Capability(ctx, launcher, file, next); err != nil {
		return "failed", err
	}
	approved, err := store.DeploymentApprovalCurrent(ctx, operation)
	if err != nil || !approved {
		return "failed", errors.New("recorded validation is no longer current")
	}
	policy, err := observabilityRequirements(draft.Profile, draft.OpenSIPS)
	if err != nil {
		return "failed", err
	}
	rollback := operation.Operation == "rollback"
	if rollback {
		if policy.ladderContextV2 {
			if err := checkLadderV2Capability(ctx, launcher, file); err != nil {
				return "failed", err
			}
		}
		if policy.mediaCodecHistory {
			if err := checkMediaObservationCapability(ctx, launcher, "--check-media-m3-artifact", file, "m3"); err != nil {
				return "failed", err
			}
		}
		if policy.mediaRefusalHistory {
			if err := checkMediaObservationCapability(ctx, launcher, "--check-media-mf1-artifact", file, "mf1"); err != nil {
				return "failed", err
			}
		}
	}
	if !rollback || policy.routingR4 {
		if err := policy.consumersReady(ctx); err != nil {
			return "failed", fmt.Errorf("observability preflight: %w", err)
		}
	}
	if !changed {
		if err := signalingReady(ctx, next); err != nil {
			return "failed", errors.New("signaling service is unavailable")
		}
		if err := checkActivatedObservability(policy, operation); err != nil {
			return "failed", err
		}
		return "applied", nil
	}
	backup, err := stagedConfig(previous, 0600)
	if err != nil {
		return "failed", err
	}
	defer os.Remove(backup)
	if err := os.Link(backup, backupPath(operation.ID)); err != nil {
		return "failed", errors.New("could not preserve the previous configuration")
	}
	if err := syncConfigDirectory(); err != nil {
		return "failed", err
	}
	if err := os.Rename(file, activeConfig); err != nil {
		return "failed", err
	}
	activationErr := activate(next)
	if activationErr == nil {
		activationErr = checkActivatedObservability(policy, operation)
	}
	if activationErr == nil {
		return "applied", nil
	}
	if err := restore(previous, mode); err != nil {
		return "recovery_required", err
	}
	return "failed", fmt.Errorf("activation failed and the previous configuration was restored: %w", activationErr)
}

func checkActivatedObservability(policy observabilityPolicy, operation configuration.Deployment) error {
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	err := policy.activeReady(ctx)
	if err == nil {
		return nil
	}
	if operation.Operation == "rollback" && !policy.routingR4 && !policy.mediaCodecHistory && !policy.mediaRefusalHistory {
		log.Printf("deployment %d: rollback restored signaling with degraded observability: %v", operation.ID, err)
		return nil
	}
	return fmt.Errorf("observability after activation: %w", err)
}

func backupPath(id int64) string {
	return fmt.Sprintf("%s.before-%d", activeConfig, id)
}

func recoverDeployment(ctx context.Context, store configuration.Store, id int64, legacyPrefix []byte) error {
	operation, err := store.GetDeployment(ctx, id)
	if err != nil || (operation.Status != "applying" && operation.Status != "recovery_required") {
		return errors.New("operation is unavailable or does not require recovery")
	}
	path := backupPath(id)
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm() != 0600 ||
		info.Size() <= 0 || info.Size() > configuration.MaxArtifactBytes+4096 {
		return errors.New("previous configuration backup is unavailable or invalid")
	}
	previous, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	if operation.PreviousRevisionID != nil {
		base, err := store.Get(ctx, *operation.PreviousRevisionID)
		if err != nil || !matchesRevision(previous, base.OpenSIPS, legacyPrefix) {
			return errors.New("backup differs from the previous published revision")
		}
	}
	current, mode, err := readActiveConfig()
	if err != nil {
		return err
	}
	if !bytes.Equal(current, previous) {
		target, err := store.Get(ctx, operation.RevisionID)
		if err != nil || !matchesRevision(current, target.OpenSIPS, legacyPrefix) {
			return errors.New("active configuration differs from both known versions")
		}
	}
	if err := restore(previous, mode); err != nil {
		return err
	}
	finish, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := store.RecordDeploymentRecovery(finish, id); err != nil {
		return fmt.Errorf("deployment %d: previous configuration restored but database reconciliation failed", id)
	}
	return nil
}

func restore(previous []byte, mode os.FileMode) error {
	ngIdentity, err := configuration.NGIdentityRequired()
	if err != nil {
		return err
	}
	if err := configuration.CheckNGIdentityArtifact(string(previous), ngIdentity); err != nil {
		return err
	}
	registrant, err := configuration.RegistrantEnabled()
	if err != nil {
		return err
	}
	if err := configuration.CheckRegistrantArtifact(string(previous), registrant); err != nil {
		return err
	}
	file, err := stagedConfig(previous, mode)
	if err != nil {
		return err
	}
	defer os.Remove(file)
	if err := replaceRestoredConfig(file, activeConfig, previous, "/usr/lib/luminor/sbc/opensips-runtime.sh"); err != nil {
		return err
	}
	if err := activate(previous); err != nil {
		// A bad revision can exhaust systemd's start budget before compensation.
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		state, queryErr := exec.CommandContext(ctx, "/usr/bin/systemctl", "show", "--property=ActiveState", "--value", signalingUnit).Output()
		if queryErr != nil || strings.TrimSpace(string(state)) != "failed" {
			return err
		}
		if resetErr := exec.CommandContext(ctx, "/usr/bin/systemctl", "reset-failed", signalingUnit).Run(); resetErr != nil {
			return fmt.Errorf("could not clear signaling start limit for restoration: %w", resetErr)
		}
		return activate(previous)
	}
	return nil
}

func replaceRestoredConfig(staged, destination string, previous []byte, launcher string) error {
	const marker = "# luminor-requires: b2b-setup-retention-v1"
	needsRetention, needsOpus, needsRoutingR3 := false, false, false
	for _, line := range bytes.Split(previous, []byte{'\n'}) {
		line = bytes.TrimSpace(line)
		directive := bytes.HasPrefix(line, []byte("modparam")) && bytes.Contains(line, []byte(`"setup_retention"`))
		needsRetention = needsRetention || string(line) == marker || directive
		needsOpus = needsOpus || string(line) == configuration.FixedOpusV3Marker
		needsRoutingR3 = needsRoutingR3 || string(line) == routingR3Requirement || bytes.HasPrefix(line, []byte(routingR3Emitter))
	}
	needsMediaCodecs, validMediaCodecArtifact := mediaCodecArtifactState(string(previous))
	if !validMediaCodecArtifact {
		return errors.New("previous configuration has an invalid media codec history declaration")
	}
	needsMediaRefusals, validMediaRefusalArtifact := mediaRefusalArtifactState(string(previous))
	if !validMediaRefusalArtifact {
		return errors.New("previous configuration has an invalid media offer refusal history declaration")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if needsRetention {
		if err := exec.CommandContext(ctx, launcher, "--check-setup-retention-artifact", staged).Run(); err != nil {
			return fmt.Errorf("previous configuration requires a compatible OpenSIPS setup retention pair: %w", err)
		}
	}
	if needsOpus {
		if err := exec.CommandContext(ctx, launcher, "--check-opus-v3-artifact", staged).Run(); err != nil {
			return fmt.Errorf("previous configuration requires the negotiated Opus v3 runtime: %w", err)
		}
	}
	if err := checkFixedG722Capability(ctx, launcher, staged, previous); err != nil {
		return err
	}
	if needsRoutingR3 {
		output, err := exec.CommandContext(ctx, launcher, "--check-routing-r3-artifact", staged).Output()
		if err != nil || string(output) != "r3\n" {
			return errors.New("previous configuration requires a compatible routing evaluation r3 launcher")
		}
	}
	r4Markers, r4Emitters := routingRelayAffinityArtifact(string(previous))
	if r4Markers != 0 || r4Emitters != 0 {
		output, err := exec.CommandContext(ctx, launcher, "--check-routing-r4-artifact", staged).Output()
		if err != nil || string(output) != "r4\n" {
			return errors.New("previous configuration requires a compatible routing relay affinity r4 launcher")
		}
	}
	if needsMediaCodecs {
		// Restore the previous signaling policy even when the collector is down.
		// The guarded launcher will emit the older format until it has active proof.
		if err := checkMediaObservationCapability(ctx, launcher, "--check-media-m3-offline-artifact", staged, "m3"); err != nil {
			return err
		}
	}
	if needsMediaRefusals {
		if err := checkMediaObservationCapability(ctx, launcher, "--check-media-mf1-offline-artifact", staged, "mf1"); err != nil {
			return err
		}
	}
	if ladderV2Required(string(previous)) {
		if err := checkLadderV2Capability(ctx, launcher, staged); err != nil {
			return err
		}
	}
	return os.Rename(staged, destination)
}

func checkFixedG722Capability(ctx context.Context, launcher, artifact string, contents []byte) error {
	for line := range bytes.SplitSeq(contents, []byte{'\n'}) {
		if string(bytes.TrimSpace(line)) != configuration.FixedG722V5Marker {
			continue
		}
		output, err := exec.CommandContext(ctx, launcher, "--check-g722-v5-artifact", artifact).Output()
		if err != nil || string(output) != "g722-v5\n" {
			return errors.New("configuration requires the negotiated G.722 v5 runtime")
		}
		break
	}
	return nil
}

func checkMediaObservationCapability(ctx context.Context, launcher, mode, artifact, format string) error {
	output, err := exec.CommandContext(ctx, launcher, mode, artifact).Output()
	if err != nil || string(output) != format+"\n" {
		return fmt.Errorf("configuration requires an OpenSIPS runtime and collector compatible with media observation %s", format)
	}
	return nil
}

func checkLadderV2Capability(ctx context.Context, launcher, artifact string) error {
	output, err := exec.CommandContext(ctx, launcher, "--check-ladder-b2-artifact", artifact).Output()
	if err != nil || string(output) != "b2\n" {
		return errors.New("configuration requires a compatible SIP Ladder b2 runtime and collector")
	}
	return nil
}

func validate(ctx context.Context, draft configuration.Draft, socket string) error {
	transport := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", socket)
	}}
	defer transport.CloseIdleConnections()
	client := http.Client{Transport: transport, CheckRedirect: func(*http.Request, []*http.Request) error {
		return http.ErrUseLastResponse
	}}
	request, err := http.NewRequestWithContext(ctx, http.MethodPost,
		"http://localhost/v1/config/validate", bytes.NewReader(draft.Profile))
	if err != nil {
		return errors.New("cannot prepare Node Agent validation request")
	}
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("X-Luminor-Artifact-SHA256", draft.OpenSIPSSHA256)
	response, err := client.Do(request)
	if err != nil {
		if ctx.Err() != nil {
			return fmt.Errorf("Node Agent validation interrupted: %w", ctx.Err())
		}
		return errors.New("cannot reach Node Agent validation socket")
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return fmt.Errorf("Node Agent declined the revision (HTTP %d)", response.StatusCode)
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

func activate(config []byte) error {
	if err := syncConfigDirectory(); err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
	defer cancel()
	if err := exec.CommandContext(ctx, "/usr/bin/systemctl", "restart", signalingUnit).Run(); err != nil {
		return err
	}
	return signalingReady(ctx, config)
}
