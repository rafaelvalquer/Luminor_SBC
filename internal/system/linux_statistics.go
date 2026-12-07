package system

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"math"
	"os"
	"strconv"
	"strings"
	"unicode/utf8"
)

const MaxLinuxInterfaces = 128
const maxLinuxInterfaceNameBytes = 15

type LinuxStatistics struct {
	CPU        LinuxCPUStatistics         `json:"cpu"`
	Memory     LinuxMemoryStatistics      `json:"memory"`
	Interfaces []LinuxInterfaceStatistics `json:"interfaces"`
}

type LinuxCPUStatistics struct {
	User    uint64 `json:"user"`
	Nice    uint64 `json:"nice"`
	System  uint64 `json:"system"`
	Idle    uint64 `json:"idle"`
	IOWait  uint64 `json:"io_wait"`
	IRQ     uint64 `json:"irq"`
	SoftIRQ uint64 `json:"soft_irq"`
	Steal   uint64 `json:"steal"`
}

type LinuxMemoryStatistics struct {
	TotalBytes     uint64 `json:"total_bytes"`
	AvailableBytes uint64 `json:"available_bytes"`
}

type LinuxInterfaceStatistics struct {
	Name          string `json:"name"`
	ReceiveBytes  uint64 `json:"receive_bytes"`
	TransmitBytes uint64 `json:"transmit_bytes"`
}

// ReadLinuxStatistics samples kernel CPU ticks, memory in bytes, and the
// interface byte counters in the Node Agent's network namespace.
func ReadLinuxStatistics(ctx context.Context) (LinuxStatistics, error) {
	return readLinuxStatistics(ctx, os.DirFS("/proc"))
}

func readLinuxStatistics(ctx context.Context, proc fs.FS) (LinuxStatistics, error) {
	cpu, err := readProcStatistics(ctx, proc, "stat", parseLinuxCPU)
	if err != nil {
		return LinuxStatistics{}, err
	}
	memory, err := readProcStatistics(ctx, proc, "meminfo", parseLinuxMemory)
	if err != nil {
		return LinuxStatistics{}, err
	}
	interfaces, err := readProcStatistics(ctx, proc, "net/dev", parseLinuxInterfaces)
	if err != nil {
		return LinuxStatistics{}, err
	}
	return LinuxStatistics{CPU: cpu, Memory: memory, Interfaces: interfaces}, nil
}

func readProcStatistics[T any](ctx context.Context, proc fs.FS, path string, parse func(io.Reader) (T, error)) (T, error) {
	var zero T
	if err := ctx.Err(); err != nil {
		return zero, err
	}
	file, err := proc.Open(path)
	if err != nil {
		return zero, err
	}
	defer file.Close()
	value, err := parse(file)
	if err != nil {
		return zero, fmt.Errorf("parse /proc/%s: %w", path, err)
	}
	if err := ctx.Err(); err != nil {
		return zero, err
	}
	return value, nil
}

func parseLinuxCPU(reader io.Reader) (LinuxCPUStatistics, error) {
	var cpu LinuxCPUStatistics
	scanner := bufio.NewScanner(reader)
	if !scanner.Scan() {
		if err := scanner.Err(); err != nil {
			return cpu, err
		}
		return cpu, errors.New("missing aggregate CPU row")
	}
	fields := strings.Fields(scanner.Text())
	// guest and guest_nice are already counted in user and nice.
	counters := []*uint64{&cpu.User, &cpu.Nice, &cpu.System, &cpu.Idle, &cpu.IOWait, &cpu.IRQ, &cpu.SoftIRQ, &cpu.Steal}
	if len(fields) < 1+len(counters) || fields[0] != "cpu" {
		return cpu, errors.New("incomplete aggregate CPU row")
	}
	for i, counter := range counters {
		var err error
		*counter, err = strconv.ParseUint(fields[i+1], 10, 64)
		if err != nil {
			return LinuxCPUStatistics{}, errors.New("invalid aggregate CPU counter")
		}
	}
	return cpu, nil
}

func parseLinuxMemory(reader io.Reader) (LinuxMemoryStatistics, error) {
	var memory LinuxMemoryStatistics
	var totalSeen, availableSeen bool
	scanner := bufio.NewScanner(reader)
	for scanner.Scan() {
		key, value, _ := strings.Cut(scanner.Text(), ":")
		var target *uint64
		var seen *bool
		switch key {
		case "MemTotal":
			target, seen = &memory.TotalBytes, &totalSeen
		case "MemAvailable":
			target, seen = &memory.AvailableBytes, &availableSeen
		default:
			continue
		}
		fields := strings.Fields(value)
		if *seen || len(fields) != 2 || fields[1] != "kB" {
			return LinuxMemoryStatistics{}, fmt.Errorf("invalid %s row", key)
		}
		kib, err := strconv.ParseUint(fields[0], 10, 64)
		if err != nil || kib > math.MaxUint64/1024 {
			return LinuxMemoryStatistics{}, fmt.Errorf("invalid %s value", key)
		}
		*target, *seen = kib*1024, true
	}
	if err := scanner.Err(); err != nil {
		return LinuxMemoryStatistics{}, err
	}
	if !totalSeen || !availableSeen || memory.TotalBytes == 0 || memory.AvailableBytes > memory.TotalBytes {
		return LinuxMemoryStatistics{}, errors.New("inconsistent memory totals")
	}
	return memory, nil
}

func parseLinuxInterfaces(reader io.Reader) ([]LinuxInterfaceStatistics, error) {
	scanner := bufio.NewScanner(reader)
	for _, expected := range []string{"Inter-|", "face |"} {
		if !scanner.Scan() || !strings.HasPrefix(strings.TrimLeft(scanner.Text(), " "), expected) {
			if err := scanner.Err(); err != nil {
				return nil, err
			}
			return nil, errors.New("invalid interface header")
		}
	}
	interfaces := make([]LinuxInterfaceStatistics, 0)
	names := make(map[string]struct{})
	for scanner.Scan() {
		name, values, found := strings.Cut(strings.TrimLeft(scanner.Text(), " \t"), ":")
		fields := strings.Fields(values)
		if !found || name == "" || name == "." || name == ".." || len(name) > maxLinuxInterfaceNameBytes || !utf8.ValidString(name) ||
			strings.ContainsAny(name, "\x00 \t\r\n\f\v/") || len(fields) != 16 {
			return nil, errors.New("invalid interface statistics row")
		}
		if _, exists := names[name]; exists || len(interfaces) == MaxLinuxInterfaces {
			return nil, errors.New("duplicate interface or interface limit exceeded")
		}
		received, receiveErr := strconv.ParseUint(fields[0], 10, 64)
		transmitted, transmitErr := strconv.ParseUint(fields[8], 10, 64)
		if receiveErr != nil || transmitErr != nil {
			return nil, errors.New("invalid interface byte counter")
		}
		names[name] = struct{}{}
		interfaces = append(interfaces, LinuxInterfaceStatistics{
			Name: name, ReceiveBytes: received, TransmitBytes: transmitted,
		})
	}
	if err := scanner.Err(); err != nil {
		return nil, err
	}
	if len(interfaces) == 0 {
		return nil, errors.New("missing interface statistics")
	}
	return interfaces, nil
}
