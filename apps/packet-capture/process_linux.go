package main

import (
	"bufio"
	"bytes"
	"encoding/binary"
	"errors"
	"io"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"syscall"
	"time"

	"golang.org/x/sys/unix"
)

const pcapHeaderSize = 24

var (
	errSizeLimit = errors.New("limite de tamanho")
	errDiskLimit = errors.New("reserva do disco")
	errPCAP      = errors.New("PCAP inválido")
)

type packetProgress struct {
	bytes   int64
	packets int64
}

func copyPCAP(out io.Writer, in io.Reader, maximum int64, space func() bool, update func(packetProgress)) (packetProgress, error) {
	reader := bufio.NewReaderSize(in, 64*1024)
	var progress packetProgress
	var header [pcapHeaderSize]byte
	if _, err := io.ReadFull(reader, header[:]); err != nil {
		return progress, err
	}
	var order binary.ByteOrder
	switch binary.BigEndian.Uint32(header[:4]) {
	case 0xa1b2c3d4, 0xa1b23c4d:
		order = binary.BigEndian
	case 0xd4c3b2a1, 0x4d3cb2a1:
		order = binary.LittleEndian
	default:
		return progress, errPCAP
	}
	snap := order.Uint32(header[16:20])
	if order.Uint16(header[4:6]) != 2 || snap == 0 || snap > 262144 {
		return progress, errPCAP
	}
	if !space() {
		return progress, errDiskLimit
	}
	if _, err := out.Write(header[:]); err != nil {
		return progress, err
	}
	progress.bytes = pcapHeaderSize
	update(progress)
	if progress.bytes == maximum {
		return progress, errSizeLimit
	}
	packet := make([]byte, 16+int(snap))
	next := time.Now().Add(250 * time.Millisecond)
	for {
		if _, err := io.ReadFull(reader, packet[:16]); err != nil {
			return progress, err
		}
		length := order.Uint32(packet[8:12])
		if length > snap || length > order.Uint32(packet[12:16]) {
			return progress, errPCAP
		}
		size := 16 + int(length)
		if progress.bytes+int64(size) > maximum {
			return progress, errSizeLimit
		}
		if time.Now().After(next) {
			if !space() {
				return progress, errDiskLimit
			}
			update(progress)
			next = time.Now().Add(250 * time.Millisecond)
		}
		if _, err := io.ReadFull(reader, packet[16:size]); err != nil {
			return progress, err
		}
		if _, err := out.Write(packet[:size]); err != nil {
			return progress, err
		}
		progress.bytes += int64(size)
		progress.packets++
		if progress.bytes == maximum {
			return progress, errSizeLimit
		}
	}
}

type diagnosticsBuffer struct{ buffer bytes.Buffer }

func (b *diagnosticsBuffer) Write(input []byte) (int, error) {
	if count := min(4096-b.buffer.Len(), len(input)); count > 0 {
		_, _ = b.buffer.Write(input[:count])
	}
	return len(input), nil
}

func (b *diagnosticsBuffer) dropped() *int64 {
	for _, line := range strings.Split(b.buffer.String(), "\n") {
		if n, found := strings.CutSuffix(line, " packets dropped by kernel"); found {
			if value, err := strconv.ParseInt(strings.TrimSpace(n), 10, 64); err == nil && value >= 0 {
				return &value
			}
		}
	}
	return nil
}

func (s *captureStore) run(job *captureJob, r record, expression string) {
	defer close(job.done)
	defer func() {
		s.mu.Lock()
		defer s.mu.Unlock()
		if !r.Downloadable {
			_ = removeIfPresent(s.root, r.ID+".pcap")
		}
		s.records[r.ID], s.active = r, nil
		if err := s.persist(r); err != nil {
			audit("metadata_write_failed", r)
		}
		audit(r.Status, r)
	}()
	file, err := s.root.OpenFile(r.ID+".pcap", os.O_WRONLY|os.O_CREATE|os.O_EXCL|unix.O_NOFOLLOW, 0600)
	if err != nil {
		s.failed(&r, "capture_failed")
		return
	}
	defer file.Close()
	args := []string{"-i", r.Interface, "-p", "-n", "--immediate-mode", "-B", "2048", "-U", "-s", "0", "-w", "-"}
	if expression != "" {
		args = append(args, "--", expression)
	}
	cmd := exec.Command("/usr/bin/tcpdump", args...)
	cmd.Env = []string{"LC_ALL=C", "PATH=/usr/bin"}
	cmd.SysProcAttr = &syscall.SysProcAttr{Pdeathsig: syscall.SIGKILL}
	var diagnostics diagnosticsBuffer
	cmd.Stderr = &diagnostics
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		s.failed(&r, "capture_failed")
		return
	}
	defer stdout.Close()
	if err := cmd.Start(); err != nil {
		s.failed(&r, "capture_failed")
		return
	}
	started := time.Now().UTC()
	r.Started, r.Status = &started, "running"
	s.mu.Lock()
	if s.records[r.ID].Status == "stopping" {
		r.Status = "stopping"
	}
	s.records[r.ID] = r
	s.mu.Unlock()
	audit("started", r)

	type outcome struct {
		progress packetProgress
		err      error
	}
	result := make(chan outcome, 1)
	go func() {
		progress, err := copyPCAP(file, stdout, r.MaxBytes, func() bool { return s.available() > s.p.MinFreeBytes }, func(progress packetProgress) {
			s.mu.Lock()
			defer s.mu.Unlock()
			record := s.records[r.ID]
			record.Size, record.Packets = progress.bytes, progress.packets
			s.records[r.ID] = record
		})
		result <- outcome{progress, err}
	}()
	deadline := time.NewTimer(time.Duration(r.Duration) * time.Second)
	defer deadline.Stop()
	diskCheck := time.NewTicker(time.Second)
	defer diskCheck.Stop()
	configCheck := time.NewTicker(5 * time.Second)
	defer configCheck.Stop()
	var captured outcome
	var haveResult bool
	var reason string
	for reason == "" {
		select {
		case captured = <-result:
			haveResult = true
			switch {
			case errors.Is(captured.err, errSizeLimit):
				reason = "size_limit"
			case errors.Is(captured.err, errDiskLimit):
				reason = "disk_limit"
			case errors.Is(captured.err, io.EOF):
				reason = "source_closed"
			default:
				reason = "capture_failed"
			}
		case <-deadline.C:
			reason = "time_limit"
		case reason = <-job.stop:
		case <-diskCheck.C:
			if s.available() <= s.p.MinFreeBytes {
				reason = "disk_limit"
			}
		case <-configCheck.C:
			if s.p.verifyConfig(configDir) != nil {
				reason = "configuration_changed"
			}
		}
	}
	_ = cmd.Process.Signal(syscall.SIGINT)
	if !haveResult {
		select {
		case captured = <-result:
		case <-time.After(2 * time.Second):
			_ = cmd.Process.Kill()
			_ = stdout.Close()
			captured = <-result
			reason = "capture_failed"
		}
	}
	_ = stdout.Close()
	process := make(chan error, 1)
	go func() { process <- cmd.Wait() }()
	var processErr error
	select {
	case processErr = <-process:
	case <-time.After(2 * time.Second):
		_ = cmd.Process.Kill()
		<-process
		reason = "capture_failed"
	}
	validEnd := errors.Is(captured.err, io.EOF) || errors.Is(captured.err, errSizeLimit) || errors.Is(captured.err, errDiskLimit)
	if reason == "configuration_changed" || s.p.verifyConfig(configDir) != nil {
		s.failed(&r, "configuration_changed")
		return
	}
	if captured.progress.bytes == 0 && (reason == "user_stop" || reason == "executor_shutdown") {
		s.failed(&r, reason)
		r.Status = "cancelled"
		return
	}
	if reason == "capture_failed" || !validEnd || captured.progress.bytes < pcapHeaderSize || file.Sync() != nil ||
		(processErr != nil && reason == "source_closed") {
		s.failed(&r, "capture_failed")
		return
	}
	now := time.Now().UTC()
	expires := now.Add(time.Duration(s.p.RetentionSeconds) * time.Second)
	r.Status, r.Reason, r.Ended, r.Expires = "completed", reason, &now, &expires
	r.Size, r.Packets, r.Downloadable, r.Dropped = captured.progress.bytes, captured.progress.packets, true, diagnostics.dropped()
}
