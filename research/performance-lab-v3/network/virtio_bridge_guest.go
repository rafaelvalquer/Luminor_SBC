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
	Profile      string        `json:"load_profile"`
	Calls        int           `json:"expected_calls"`
	CallMS       int           `json:"call_ms"`
	CallPeriodMS int           `json:"call_period_ms"`
	Shards       []bridgeShard `json:"shards"`
}

type bridgeShard struct {
	Index     int    `json:"index"`
	UACIP     string `json:"uac_ip"`
	UASIP     string `json:"uas_ip"`
	Calls     int    `json:"calls"`
	PeriodMS  int    `json:"period_ms"`
	OffsetMS  int    `json:"offset_ms"`
	UACRTPMin int    `json:"uac_rtp_min"`
	UACRTPMax int    `json:"uac_rtp_max"`
	UASRTPMin int    `json:"uas_rtp_min"`
	UASRTPMax int    `json:"uas_rtp_max"`
	Limit     int    `json:"limit"`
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
	if selected.Calls <= 0 || selected.CallMS <= 0 || selected.CallPeriodMS <= 0 {
		return bridgeLoad{}, fmt.Errorf("perfil de carga do guest inválido")
	}
	switch selected.Profile {
	case "c128", "c128-drain":
		if len(selected.Shards) != 0 {
			return bridgeLoad{}, fmt.Errorf("shards inesperados no perfil %s", selected.Profile)
		}
	case "c128-shards", "c128-shards-drain":
		if err := validateBridgeShards(selected); err != nil {
			return bridgeLoad{}, err
		}
	default:
		return bridgeLoad{}, fmt.Errorf("perfil de carga do guest desconhecido: %s", selected.Profile)
	}
	return selected, nil
}

func validateBridgeShards(load bridgeLoad) error {
	if len(load.Shards) != 4 {
		return fmt.Errorf("esperados quatro shards no guest")
	}
	used := map[string]bool{bridgeSBC: true}
	calls := 0
	for index, shard := range load.Shards {
		if shard.Index != index || shard.OffsetMS != index*load.CallPeriodMS ||
			shard.PeriodMS != len(load.Shards)*load.CallPeriodMS ||
			shard.Calls <= 0 || shard.Limit <= 0 || shard.UACRTPMin < 1024 ||
			shard.UACRTPMin >= shard.UACRTPMax || shard.UACRTPMax >= shard.UASRTPMin ||
			shard.UASRTPMin >= shard.UASRTPMax || shard.UASRTPMax > 65535 {
			return fmt.Errorf("plano inválido no shard %d", index)
		}
		for _, address := range []string{shard.UACIP, shard.UASIP} {
			ip := net.ParseIP(address).To4()
			if ip == nil || ip[0] != 192 || ip[1] != 168 || ip[2] != 56 ||
				ip[3] == 0 || ip[3] == 255 || used[address] {
				return fmt.Errorf("endereço inválido ou repetido no shard %d: %s", index, address)
			}
			used[address] = true
		}
		calls += shard.Calls
	}
	if calls != load.Calls {
		return fmt.Errorf("soma de chamadas dos shards diverge da carga")
	}
	return nil
}

func (load bridgeLoad) endpoints() []bridgeShard {
	if len(load.Shards) != 0 {
		return load.Shards
	}
	limit := 100
	if load.Profile != "c10" {
		limit = 160
	}
	return []bridgeShard{{
		UACIP: bridgeUAC, UASIP: bridgeUAS, Calls: load.Calls, PeriodMS: load.CallPeriodMS,
		UACRTPMin: 21000, UACRTPMax: 25040, UASRTPMin: 25140, UASRTPMax: 29180, Limit: limit,
	}}
}

func (load bridgeLoad) label(role string, index int) string {
	if len(load.Shards) == 0 {
		return role
	}
	return fmt.Sprintf("%s_%d", role, index)
}

func sippBridgeArgs(label, addr string, calls, limit, minimum, maximum int) []string {
	return []string{
		"-sf", filepath.Join(bridgeInputs, label+".xml"),
		"-i", addr, "-p", "5060", "-mi", addr,
		"-min_rtp_port", strconv.Itoa(minimum), "-max_rtp_port", strconv.Itoa(maximum),
		"-m", strconv.Itoa(calls), "-l", strconv.Itoa(limit), "-timeout", "115s", "-nostdin",
		"-trace_stat", "-stf", filepath.Join(bridgeEvidence, label+".csv"), "-fd", "1",
		"-trace_err", "-error_file", filepath.Join(bridgeEvidence, label+"_errors.log"),
	}
}

func startBridgeSIPp(ctx context.Context, label, cpus string, args []string) (*bridgeProcess, error) {
	const sipp = "/usr/bin/sipp"
	if cpus == "" {
		return startBridgeProcess(ctx, label+".log", sipp, args...)
	}
	return startBridgeProcess(ctx, label+".log", "/usr/bin/taskset",
		append([]string{"-c", cpus, sipp}, args...)...)
}

func sippExitAllowed(code int) bool {
	return code == 0 || code == 253
}

func bridgeUASListening(ip string) (bool, error) {
	table, err := os.ReadFile("/proc/net/udp")
	if err != nil {
		return false, err
	}
	address := binary.LittleEndian.Uint32(net.ParseIP(ip).To4())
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

func collectBridge(proof io.Writer, load bridgeLoad) (resultErr error) {
	names := []string{"uac.alaw", "uas.alaw"}
	for _, shard := range load.endpoints() {
		names = append(names, load.label("uac", shard.Index)+".xml", load.label("uas", shard.Index)+".xml")
	}
	for _, name := range names {
		info, err := os.Stat(filepath.Join(bridgeInputs, name))
		if err != nil {
			return err
		}
		if !info.Mode().IsRegular() || info.Size() == 0 {
			return fmt.Errorf("entrada Bridge vazia ou irregular: %s", name)
		}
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

	codes, callsErr := runBridgeCalls(ctx, proof, load)
	if codes == nil {
		return callsErr
	}
	status, err := json.Marshal(codes)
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
	return callsErr
}

func runBridgeCalls(ctx context.Context, proof io.Writer, load bridgeLoad) (map[string]int, error) {
	callCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	shards := load.endpoints()
	children := make(map[string]*bridgeProcess, 2*len(shards))
	defer func() {
		for _, child := range children {
			child.kill()
		}
	}()
	uacCPUs, uasCPUs := "", ""
	if len(load.Shards) != 0 {
		uacCPUs, uasCPUs = "0,1", "2,3"
	}
	for _, shard := range shards {
		label := load.label("uas", shard.Index)
		args := sippBridgeArgs(label, shard.UASIP, shard.Calls, shard.Limit, shard.UASRTPMin, shard.UASRTPMax)
		child, err := startBridgeSIPp(callCtx, label, uasCPUs, args)
		if err != nil {
			return nil, err
		}
		children[label] = child
	}
	for _, shard := range shards {
		label := load.label("uas", shard.Index)
		if err := children[label].ready(label, func() (bool, error) {
			return bridgeUASListening(shard.UASIP)
		}); err != nil {
			return nil, err
		}
	}
	if err := snapshot(proof, "BEFORE"); err != nil {
		return nil, err
	}
	start := time.Now()
	if _, err := fmt.Fprintf(proof, "LUMINOR_GUEST_LOAD_PROFILE=%s\nLUMINOR_GUEST_READY=1\nLUMINOR_GUEST_START=%d\n",
		load.Profile, start.UnixNano()); err != nil {
		return nil, err
	}
	type launch struct {
		Index    int   `json:"index"`
		LaunchNS int64 `json:"launch_ns"`
	}
	launches := make([]launch, 0, len(shards))
	for _, shard := range shards {
		if delay := time.Until(start.Add(time.Duration(shard.OffsetMS) * time.Millisecond)); delay > 0 {
			timer := time.NewTimer(delay)
			select {
			case <-callCtx.Done():
				timer.Stop()
				return nil, callCtx.Err()
			case <-timer.C:
			}
		}
		label := load.label("uac", shard.Index)
		args := []string{fmt.Sprintf("%s:%d", bridgeSBC, bridgeSIPPort)}
		args = append(args, sippBridgeArgs(label, shard.UACIP, shard.Calls, shard.Limit, shard.UACRTPMin, shard.UACRTPMax)...)
		args = append(args, "-r", "1", "-rp", strconv.Itoa(shard.PeriodMS), "-d", strconv.Itoa(load.CallMS))
		child, err := startBridgeSIPp(callCtx, label, uacCPUs, args)
		if err != nil {
			return nil, err
		}
		children[label] = child
		launches = append(launches, launch{Index: shard.Index, LaunchNS: time.Now().UnixNano()})
	}
	if len(load.Shards) != 0 {
		record, err := json.Marshal(launches)
		if err != nil {
			return nil, err
		}
		if _, err := fmt.Fprintf(proof, "LUMINOR_GUEST_SHARD_LAUNCH=%s\n", record); err != nil {
			return nil, err
		}
	}

	type exit struct {
		label string
		code  int
	}
	results := make(chan exit, len(children))
	for label, child := range children {
		go func() {
			<-child.done
			results <- exit{label, child.cmd.ProcessState.ExitCode()}
		}()
	}
	codes := make(map[string]int, len(children))
	var callErr error
	for range children {
		result := <-results
		codes[result.label+"_exit"] = result.code
		if !sippExitAllowed(result.code) && callErr == nil {
			callErr = fmt.Errorf("SIPp %s encerrou com código %d", result.label, result.code)
			cancel()
		}
	}
	return codes, callErr
}

func runBridge(proof io.Writer, load bridgeLoad) error {
	if err := mountBridgeEvidence(); err != nil {
		return err
	}
	collectErr := collectBridge(proof, load)
	syscall.Sync()
	detachErr := syscall.Unmount(bridgeEvidence, 0)
	if err := errors.Join(collectErr, detachErr); err != nil {
		return err
	}
	_, err := fmt.Fprintln(proof, "LUMINOR_GUEST_STATUS=0")
	return err
}
