//go:build linux

// Executa o canário Bridge PCMA no initramfs, com evidência em disco dedicado.
package main

import (
	"bytes"
	"context"
	"encoding/binary"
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
)

const (
	bridgeUAC      = "192.168.56.10"
	bridgeUAS      = "192.168.56.30"
	bridgeSBC      = "192.168.56.20"
	bridgeSIPPort  = 5060
	bridgeEvidence = "/bridge-evidence"
	bridgeInputs   = "/bridge"
	bridgeDisk     = "/dev/vda"
)

type bridgeProcess struct {
	cmd  *exec.Cmd
	done chan struct{}
	err  error
}

func startBridgeProcess(ctx context.Context, logName, binary string, args ...string) (*bridgeProcess, error) {
	log, err := os.OpenFile(filepath.Join(bridgeEvidence, logName), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return nil, err
	}
	defer log.Close()
	cmd := exec.CommandContext(ctx, binary, args...)
	cmd.Dir, cmd.Stdout, cmd.Stderr = bridgeInputs, log, log
	if err := cmd.Start(); err != nil {
		return nil, fmt.Errorf("partida de %s: %w", binary, err)
	}
	child := &bridgeProcess{cmd: cmd, done: make(chan struct{})}
	go func() {
		child.err = cmd.Wait()
		close(child.done)
	}()
	return child, nil
}

func (child *bridgeProcess) kill() {
	select {
	case <-child.done:
	default:
		_ = child.cmd.Process.Kill()
		<-child.done
	}
}

func (child *bridgeProcess) ready(label string, check func() (bool, error)) error {
	deadline := time.NewTimer(8 * time.Second)
	defer deadline.Stop()
	poll := time.NewTicker(25 * time.Millisecond)
	defer poll.Stop()
	for {
		select {
		case <-child.done:
			return fmt.Errorf("%s encerrou antes da prontidão: %v", label, child.err)
		case <-deadline.C:
			return fmt.Errorf("%s sem prontidão", label)
		case <-poll.C:
			ok, err := check()
			if err != nil || ok {
				return err
			}
		}
	}
}

type bridgeLoad struct {
	Profile      string `json:"load_profile"`
	Calls        int    `json:"expected_calls"`
	CallMS       int    `json:"call_ms"`
	CallPeriodMS int    `json:"call_period_ms"`
}

func readBridgeLoad() (bridgeLoad, error) {
	load := bridgeLoad{Profile: "c10", Calls: 142, CallMS: 5000, CallPeriodMS: 500}
	raw, err := os.ReadFile(filepath.Join(bridgeInputs, "load.json"))
	if errors.Is(err, os.ErrNotExist) {
		return load, nil
	}
	if err != nil {
		return bridgeLoad{}, err
	}
	var selected bridgeLoad
	if err := json.Unmarshal(raw, &selected); err != nil {
		return bridgeLoad{}, err
	}
	if (selected.Profile != "c128" && selected.Profile != "c128-drain") ||
		selected.Calls <= 0 || selected.CallMS <= 0 || selected.CallPeriodMS <= 0 {
		return bridgeLoad{}, fmt.Errorf("perfil de carga do guest inválido")
	}
	return selected, nil
}

func sippBridgeArgs(load bridgeLoad, role, addr, minimum, maximum string) []string {
	limit := "100"
	if load.Profile != "c10" {
		limit = "160"
	}
	return []string{
		"-sf", filepath.Join(bridgeInputs, role+".xml"),
		"-i", addr, "-p", "5060", "-mi", addr,
		"-min_rtp_port", minimum, "-max_rtp_port", maximum,
		"-m", strconv.Itoa(load.Calls), "-l", limit, "-timeout", "115s", "-nostdin",
		"-trace_stat", "-stf", filepath.Join(bridgeEvidence, role+".csv"), "-fd", "1",
		"-trace_err", "-error_file", filepath.Join(bridgeEvidence, role+"_errors.log"),
	}
}

func sippExitAllowed(code int) bool {
	return code == 0 || code == 253
}

func waitBridgeCalls(uac, uas *bridgeProcess) (int, int) {
	// Encerra o processo remanescente se a outra ponta falhar.
	select {
	case <-uac.done:
		if !sippExitAllowed(uac.cmd.ProcessState.ExitCode()) {
			uas.kill()
		}
	case <-uas.done:
		if !sippExitAllowed(uas.cmd.ProcessState.ExitCode()) {
			uac.kill()
		}
	}
	<-uac.done
	<-uas.done
	return uac.cmd.ProcessState.ExitCode(), uas.cmd.ProcessState.ExitCode()
}

func bridgeUASListening() (bool, error) {
	table, err := os.ReadFile("/proc/net/udp")
	if err != nil {
		return false, err
	}
	address := binary.LittleEndian.Uint32(net.ParseIP(bridgeUAS).To4())
	endpoint := fmt.Sprintf("%08X:%04X", address, bridgeSIPPort)
	for _, line := range strings.Split(string(table), "\n") {
		fields := strings.Fields(line)
		if len(fields) > 1 && fields[1] == endpoint {
			return true, nil
		}
	}
	return false, nil
}

func mountBridgeEvidence() error {
	if err := os.MkdirAll(bridgeEvidence, 0700); err != nil {
		return err
	}
	if _, err := os.Stat(bridgeDisk); os.IsNotExist(err) {
		if _, err := command("modprobe", "virtio_blk"); err != nil {
			return err
		}
	}
	deadline := time.Now().Add(3 * time.Second)
	for {
		info, err := os.Stat(bridgeDisk)
		if err == nil {
			if info.Mode()&(os.ModeDevice|os.ModeCharDevice) != os.ModeDevice {
				return fmt.Errorf("%s não é dispositivo de bloco", bridgeDisk)
			}
			break
		}
		if !os.IsNotExist(err) || time.Now().After(deadline) {
			return err
		}
		time.Sleep(25 * time.Millisecond)
	}
	const flags = syscall.MS_NODEV | syscall.MS_NOEXEC | syscall.MS_NOSUID
	err := syscall.Mount(bridgeDisk, bridgeEvidence, "ext4", flags, "")
	if errors.Is(err, syscall.ENODEV) {
		if _, err := command("modprobe", "ext4"); err != nil {
			return err
		}
		err = syscall.Mount(bridgeDisk, bridgeEvidence, "ext4", flags, "")
	}
	if err != nil {
		return fmt.Errorf("montagem do disco de evidência: %w", err)
	}
	return nil
}

func persistBridgeCapture(capture *bridgeProcess, ramPCAP string) error {
	signalErr := capture.cmd.Process.Signal(os.Interrupt)
	if signalErr != nil {
		capture.kill()
	}
	<-capture.done
	if err := errors.Join(signalErr, capture.err, copyBridgePCAP(ramPCAP)); err != nil {
		return fmt.Errorf("encerramento ou preservação do tcpdump: %w", err)
	}
	return nil
}

func copyBridgePCAP(ramPCAP string) error {
	input, err := os.Open(ramPCAP)
	if err != nil {
		return err
	}
	defer input.Close()
	output, err := os.CreateTemp(bridgeEvidence, ".guest-pcap-*")
	if err != nil {
		return err
	}
	defer os.Remove(output.Name())
	_, copyErr := io.Copy(output, input)
	if err := errors.Join(copyErr, output.Close()); err != nil {
		return err
	}
	return os.Rename(output.Name(), filepath.Join(bridgeEvidence, "guest.pcap"))
}

func collectBridge(proof io.Writer) (resultErr error) {
	for _, name := range []string{"uac.xml", "uas.xml", "uac.alaw", "uas.alaw"} {
		info, err := os.Stat(filepath.Join(bridgeInputs, name))
		if err != nil {
			return err
		}
		if !info.Mode().IsRegular() || info.Size() == 0 {
			return fmt.Errorf("entrada Bridge vazia ou irregular: %s", name)
		}
	}
	load, err := readBridgeLoad()
	if err != nil {
		return err
	}

	ctx, cancel := context.WithTimeout(context.Background(), 125*time.Second)
	defer cancel()
	// A raiz do initramfs reside em RAM, fora do disco virtio de evidência.
	ram, err := os.MkdirTemp("/", "bridge-capture-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(ram)
	ramPCAP := filepath.Join(ram, "guest.pcap")
	captureBuffer := "16384"
	if load.Profile != "c10" {
		captureBuffer = "65536"
		var evidence syscall.Statfs_t
		if err := syscall.Statfs(bridgeEvidence, &evidence); err != nil {
			return err
		}
		if evidence.Bavail*uint64(evidence.Bsize) < 340*1024*1024 {
			return fmt.Errorf("disco do guest abaixo da reserva de 340 MiB")
		}
	}
	capture, err := startBridgeProcess(ctx, "guest-tcpdump.log", "tcpdump",
		"-Z", "root", "-i", ifaceName, "-n", "--immediate-mode", "-B", captureBuffer, "-s", "0",
		"-w", ramPCAP, "ip and udp and host "+bridgeSBC)
	if err != nil {
		return err
	}
	defer func() {
		resultErr = errors.Join(resultErr, persistBridgeCapture(capture, ramPCAP))
	}()
	if err := capture.ready("tcpdump", func() (bool, error) {
		log, err := os.ReadFile(filepath.Join(bridgeEvidence, "guest-tcpdump.log"))
		return bytes.Contains(log, []byte("listening on "+ifaceName)), err
	}); err != nil {
		return err
	}

	uas, err := startBridgeProcess(ctx, "uas.log", "/usr/bin/sipp", sippBridgeArgs(load, "uas", bridgeUAS, "25140", "29180")...)
	if err != nil {
		return err
	}
	defer uas.kill()
	if err := uas.ready("SIPp UAS", bridgeUASListening); err != nil {
		return err
	}
	if err := snapshot(proof, "BEFORE"); err != nil {
		return err
	}
	if _, err := fmt.Fprintf(proof, "LUMINOR_GUEST_LOAD_PROFILE=%s\nLUMINOR_GUEST_READY=1\nLUMINOR_GUEST_START=%d\n",
		load.Profile, time.Now().UnixNano()); err != nil {
		return err
	}

	args := append([]string{fmt.Sprintf("%s:%d", bridgeSBC, bridgeSIPPort)}, sippBridgeArgs(load, "uac", bridgeUAC, "21000", "25040")...)
	args = append(args, "-r", "1", "-rp", strconv.Itoa(load.CallPeriodMS), "-d", strconv.Itoa(load.CallMS))
	uac, err := startBridgeProcess(ctx, "uac.log", "/usr/bin/sipp", args...)
	if err != nil {
		return err
	}
	defer uac.kill()
	uacExit, uasExit := waitBridgeCalls(uac, uas)
	status, err := json.Marshal(map[string]int{"uac_exit": uacExit, "uas_exit": uasExit})
	if err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(bridgeEvidence, "sipp-status.json"), append(status, '\n'), 0600); err != nil {
		return err
	}
	if _, err := fmt.Fprintf(proof, "LUMINOR_GUEST_END_NS=%d\n", time.Now().UnixNano()); err != nil {
		return err
	}
	if err := snapshot(proof, "AFTER"); err != nil {
		return err
	}
	if !sippExitAllowed(uacExit) || !sippExitAllowed(uasExit) {
		return fmt.Errorf("SIPp encerrou com UAC=%d UAS=%d", uacExit, uasExit)
	}
	return nil
}

func runBridge(proof io.Writer) error {
	if err := mountBridgeEvidence(); err != nil {
		return err
	}
	collectErr := collectBridge(proof)
	syscall.Sync()
	detachErr := syscall.Unmount(bridgeEvidence, 0)
	if err := errors.Join(collectErr, detachErr); err != nil {
		return err
	}
	_, err := fmt.Fprintln(proof, "LUMINOR_GUEST_STATUS=0")
	return err
}
