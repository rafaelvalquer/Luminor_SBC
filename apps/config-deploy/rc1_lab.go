//go:build linux

package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

const (
	rc1WorkerLock        = "/var/lib/luminor-rc1-lab/config-deploy.lock"
	rc1DBTimeout         = 5 * time.Second
	rc1ControllerTimeout = 180 * time.Second
	maxRC1ReceiptBytes   = 1024 * 1024
)

// The opt-in Debian lab package binds its controller path at build time.
var rc1Controller = "/opt/luminor-rc1/repo/research/performance-lab-v3/multi-instance/rc1_systemd.py"
var rc1NativeAdmission string

type rc1Receipt struct {
	DeploymentID int64  `json:"deployment_id"`
	Previous     string `json:"previous"`
	Target       string `json:"target"`
	Status       string `json:"status"`
}

type rc1Result struct {
	DeploymentID int64  `json:"deployment_id"`
	Status       string `json:"status"`
	LocalStatus  string `json:"local_status"`
}

func runRC1Lab(args []string) error {
	var reconcileID int64
	var leaveApplying bool
	switch {
	case len(args) == 1 && args[0] == "apply":
	case len(args) == 2 && args[0] == "apply" && args[1] == "--leave-applying":
		leaveApplying = true
	case len(args) == 2 && args[0] == "reconcile":
		id, err := strconv.ParseInt(args[1], 10, 64)
		if err != nil || id <= 0 {
			return errors.New("invalid RC.1 deployment ID")
		}
		reconcileID = id
	default:
		return errors.New("usage: luminor-config-deploy rc1-lab {apply [--leave-applying]|reconcile ID}")
	}
	if err := requireRC1Guest(); err != nil {
		return err
	}
	lock, err := os.OpenFile(rc1WorkerLock, os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW, 0600)
	if err != nil {
		return fmt.Errorf("cannot open RC.1 worker lock: %w", err)
	}
	defer lock.Close()
	if err := syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		return fmt.Errorf("cannot lock RC.1 worker: %w", err)
	}
	directory := os.Getenv("CREDENTIALS_DIRECTORY")
	if !filepath.IsAbs(directory) {
		return errors.New("RC.1 database credential directory unavailable")
	}
	raw, err := os.ReadFile(filepath.Join(directory, "postgres-dsn"))
	if err != nil || len(strings.TrimSpace(string(raw))) == 0 {
		return errors.New("RC.1 deployment database credential unavailable")
	}
	ctx, cancel := context.WithTimeout(context.Background(), rc1DBTimeout)
	defer cancel()
	pool, err := pgxpool.New(ctx, strings.TrimSpace(string(raw)))
	if err != nil {
		return errors.New("RC.1 deployment database unavailable")
	}
	defer pool.Close()
	store := configuration.Store{Pool: pool}
	if reconcileID != 0 {
		return reconcileRC1(store, reconcileID, lock)
	}
	return applyRC1(ctx, store, leaveApplying, lock)
}

func requireRC1Guest() error {
	if rc1NativeAdmission != "" {
		if os.Geteuid() != 0 {
			return errors.New("RC.1 native worker requires the isolated laboratory supervisor")
		}
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		cmd := exec.CommandContext(ctx, "/usr/bin/python3", "-IB", rc1NativeAdmission)
		if err := cmd.Run(); err != nil {
			return errors.New("RC.1 native laboratory admission rejected")
		}
		return nil
	}
	init, initErr := os.ReadFile("/proc/1/comm")
	cmdline, cmdlineErr := os.ReadFile("/proc/cmdline")
	devices, deviceErr := net.Interfaces()
	if os.Geteuid() != 0 || initErr != nil || strings.TrimSpace(string(init)) != "systemd" ||
		cmdlineErr != nil || deviceErr != nil || len(devices) != 1 ||
		devices[0].Name != "lo" || devices[0].Flags&net.FlagLoopback == 0 {
		return errors.New("RC.1 worker requires the isolated systemd laboratory VM")
	}
	var markers int
	for _, token := range strings.Fields(string(cmdline)) {
		if strings.HasPrefix(token, "luminor.rc1_fixture=") {
			if token != "luminor.rc1_fixture=1" {
				return errors.New("invalid RC.1 laboratory VM marker")
			}
			markers++
		}
	}
	if markers != 1 {
		return errors.New("RC.1 laboratory VM marker required")
	}
	return nil
}

func applyRC1(ctx context.Context, store configuration.Store, leaveApplying bool, lock *os.File) error {
	claim, err := store.ClaimRC1Deployment(ctx)
	if errors.Is(err, configuration.ErrNotFound) {
		return nil
	}
	if err != nil {
		return errors.New("could not reserve RC.1 deployment")
	}
	execution, err := readRC1Execution(store, claim.ID, true)
	if err != nil {
		if errors.Is(err, configuration.ErrDeploymentUnavailable) {
			finish, cancel := context.WithTimeout(context.Background(), rc1DBTimeout)
			defer cancel()
			if err := store.CompleteRC1Deployment(finish, claim.ID, "failed"); err != nil {
				return fmt.Errorf("RC.1 deployment %d: authorization rejected before runtime; persist failed: %w", claim.ID, err)
			}
			return emitRC1Result(claim.ID, "failed", "not_started")
		}
		return rc1NeedsRecovery(store, claim.ID, claim.Status, errors.New("RC.1 execution authorization unavailable"))
	}
	_, applyErr := callRC1Controller(lock, "authorize-transition", rc1Arguments(execution)...)
	receipt, verifyErr := verifyRC1Receipt(execution, lock)
	if verifyErr != nil {
		return rc1NeedsRecovery(store, execution.ID, execution.Status, errors.Join(applyErr, verifyErr))
	}
	if leaveApplying {
		return emitRC1Result(execution.ID, "applying", receipt.Status)
	}
	return completeRC1Receipt(store, execution.ID, receipt)
}

func reconcileRC1(store configuration.Store, id int64, lock *os.File) error {
	execution, err := readRC1Execution(store, id, false)
	if err != nil {
		return rc1NeedsRecovery(store, id, "", errors.New("RC.1 execution binding unavailable"))
	}
	receipt, verifyErr := verifyRC1Receipt(execution, lock)
	if verifyErr == nil {
		return completeRC1Receipt(store, id, receipt)
	}
	pending, readErr := callRC1Controller(lock, "receipt", strconv.FormatInt(id, 10))
	if readErr != nil || pending.Status != "pending" || !pending.matches(execution) {
		return rc1NeedsRecovery(store, id, execution.Status, errors.Join(verifyErr, readErr))
	}
	_, recoverErr := callRC1Controller(lock, "recover-authorized", rc1Arguments(execution)...)
	receipt, verifyErr = verifyRC1Receipt(execution, lock)
	if verifyErr != nil {
		return rc1NeedsRecovery(store, id, execution.Status, errors.Join(recoverErr, verifyErr))
	}
	return completeRC1Receipt(store, id, receipt)
}

func readRC1Execution(store configuration.Store, id int64, requireCurrentApproval bool) (configuration.RC1Execution, error) {
	ctx, cancel := context.WithTimeout(context.Background(), rc1DBTimeout)
	defer cancel()
	return store.GetRC1Execution(ctx, id, requireCurrentApproval)
}

func rc1Arguments(execution configuration.RC1Execution) []string {
	return []string{strconv.FormatInt(execution.ID, 10), execution.PreviousGeneration, execution.TargetGeneration,
		execution.PreviousSealedSHA256, execution.TargetSealedSHA256}
}

func (r rc1Receipt) matches(execution configuration.RC1Execution) bool {
	return r.DeploymentID == execution.ID && r.Previous == execution.PreviousGeneration && r.Target == execution.TargetGeneration
}

func verifyRC1Receipt(execution configuration.RC1Execution, lock *os.File) (rc1Receipt, error) {
	receipt, err := callRC1Controller(lock, "verify-receipt", rc1Arguments(execution)...)
	if err != nil {
		return rc1Receipt{}, err
	}
	if !receipt.matches(execution) || (receipt.Status != "applied" && receipt.Status != "restored" && receipt.Status != "rejected") {
		return rc1Receipt{}, errors.New("RC.1 receipt conflicts with the authorized deployment")
	}
	return receipt, nil
}

func callRC1Controller(lock *os.File, action string, args ...string) (rc1Receipt, error) {
	ctx, cancel := context.WithTimeout(context.Background(), rc1ControllerTimeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, "/usr/bin/python3", append([]string{"-B", rc1Controller, action}, args...)...)
	cmd.ExtraFiles = []*os.File{lock}
	cmd.Stderr = os.Stderr
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return rc1Receipt{}, err
	}
	if err := cmd.Start(); err != nil {
		return rc1Receipt{}, fmt.Errorf("could not start RC.1 controller %s: %w", action, err)
	}
	data, readErr := io.ReadAll(io.LimitReader(stdout, maxRC1ReceiptBytes+1))
	if readErr != nil || len(data) > maxRC1ReceiptBytes {
		cancel()
		_ = cmd.Wait()
		return rc1Receipt{}, fmt.Errorf("incomplete or oversized RC.1 %s response", action)
	}
	if err := cmd.Wait(); err != nil {
		return rc1Receipt{}, fmt.Errorf("RC.1 controller %s failed: %w", action, err)
	}
	var receipt rc1Receipt
	if err := json.Unmarshal(data, &receipt); err != nil {
		return rc1Receipt{}, fmt.Errorf("invalid RC.1 %s receipt: %w", action, err)
	}
	return receipt, nil
}

func completeRC1Receipt(store configuration.Store, id int64, receipt rc1Receipt) error {
	status := "applied"
	if receipt.Status == "restored" || receipt.Status == "rejected" {
		status = "failed"
	}
	ctx, cancel := context.WithTimeout(context.Background(), rc1DBTimeout)
	defer cancel()
	if err := store.CompleteRC1Deployment(ctx, id, status); err != nil {
		return fmt.Errorf("RC.1 deployment %d: verified result %s could not be persisted; reconcile before retry", id, status)
	}
	return emitRC1Result(id, status, receipt.Status)
}

func rc1NeedsRecovery(store configuration.Store, id int64, current string, cause error) error {
	if current != "recovery_required" {
		ctx, cancel := context.WithTimeout(context.Background(), rc1DBTimeout)
		defer cancel()
		if err := store.CompleteRC1Deployment(ctx, id, "recovery_required"); err != nil {
			return fmt.Errorf("RC.1 deployment %d: could not persist recovery requirement: %w", id, cause)
		}
	}
	return fmt.Errorf("RC.1 deployment %d: recovery required: %w", id, cause)
}

func emitRC1Result(id int64, status, localStatus string) error {
	return json.NewEncoder(os.Stdout).Encode(rc1Result{DeploymentID: id, Status: status, LocalStatus: localStatus})
}
