package system

import (
	"context"
	"errors"
	"fmt"
	"runtime"
	"strings"
	"testing"
	"testing/fstest"
)

const interfaceHeader = "Inter-|   Receive                                                |  Transmit\n" +
	" face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n"

func interfaceRow(name string) string {
	return fmt.Sprintf(" %s: 9223372036854775808 21 1 0 0 0 0 0 703 11 0 0 0 0 0 0\n", name)
}

func procFixture() fstest.MapFS {
	return fstest.MapFS{
		"stat":    {Data: []byte("cpu  11 12 13 14 15 16 17 18 1000 2000\ncpu0 11 12 13 14 15 16 17 18 1000 2000\n")},
		"meminfo": {Data: []byte("MemTotal:        9999 kB\nMemFree:          456 kB\nMemAvailable:    7001 kB\n")},
		"net/dev": {Data: []byte(interfaceHeader + interfaceRow("eth0") + interfaceRow("vlan0.102"))},
	}
}

func TestLinuxStatisticsReadsProcCounters(t *testing.T) {
	sample, err := readLinuxStatistics(t.Context(), procFixture())
	if err != nil {
		t.Fatal(err)
	}
	wantCPU := LinuxCPUStatistics{User: 11, Nice: 12, System: 13, Idle: 14, IOWait: 15, IRQ: 16, SoftIRQ: 17, Steal: 18}
	if sample.CPU != wantCPU {
		t.Errorf("CPU = %+v, want %+v", sample.CPU, wantCPU)
	}
	wantMemory := LinuxMemoryStatistics{TotalBytes: 9999 * 1024, AvailableBytes: 7001 * 1024}
	if sample.Memory != wantMemory {
		t.Errorf("memory = %+v, want %+v", sample.Memory, wantMemory)
	}
	if len(sample.Interfaces) != 2 {
		t.Fatalf("interfaces = %+v, want two", sample.Interfaces)
	}
	if first := sample.Interfaces[0]; first != (LinuxInterfaceStatistics{Name: "eth0", ReceiveBytes: 1 << 63, TransmitBytes: 703}) {
		t.Errorf("first interface = %+v", first)
	}
	if sample.Interfaces[1].Name != "vlan0.102" {
		t.Errorf("second interface = %+v", sample.Interfaces[1])
	}
}

func TestLinuxStatisticsRejectsIncompleteSamples(t *testing.T) {
	for _, test := range []struct{ name, file, data string }{
		{"per-CPU row", "stat", "cpu0 1 2 3 4 5 6 7 8\n"},
		{"missing CPU mode", "stat", "cpu 1 2 3 4 5 6 7\n"},
		{"malformed CPU counter", "stat", "cpu 1 2 3 4 5 6 7 -8\n"},
		{"missing available memory", "meminfo", "MemTotal: 100 kB\nMemFree: 50 kB\n"},
		{"inconsistent memory counters", "meminfo", "MemTotal: 100 kB\nMemAvailable: 150 kB\n"},
		{"duplicate memory field", "meminfo", "MemTotal: 100 kB\nMemAvailable: 90 kB\nMemAvailable: 95 kB\n"},
		{"unexpected memory unit", "meminfo", "MemTotal: 100 B\nMemAvailable: 50 kB\n"},
		{"memory byte overflow", "meminfo", "MemTotal: 18014398509481984 kB\nMemAvailable: 5 kB\n"},
		{"interface headers absent", "net/dev", interfaceRow("eth0")},
		{"interface rows absent", "net/dev", interfaceHeader},
		{"interface with NUL", "net/dev", interfaceHeader + interfaceRow("eth\x000")},
		{"interface columns absent", "net/dev", interfaceHeader + "eth0: 5 0 0 0\n"},
		{"interface name absent", "net/dev", interfaceHeader + interfaceRow("")},
		{"interface name too long", "net/dev", interfaceHeader + interfaceRow(strings.Repeat("x", 16))},
		{"invalid UTF-8 in interface name", "net/dev", interfaceHeader + interfaceRow("e\xff0")},
		{"duplicate interface", "net/dev", interfaceHeader + interfaceRow("eth0") + interfaceRow("eth0")},
		{"interface counter overflow", "net/dev", interfaceHeader + strings.Replace(interfaceRow("eth0"), "703", "18446744073709551616", 1)},
	} {
		t.Run(test.name, func(t *testing.T) {
			proc := procFixture()
			proc[test.file] = &fstest.MapFile{Data: []byte(test.data)}
			sample, err := readLinuxStatistics(t.Context(), proc)
			if err == nil || sample.CPU != (LinuxCPUStatistics{}) ||
				sample.Memory != (LinuxMemoryStatistics{}) || sample.Interfaces != nil {
				t.Fatalf("failed sample = %+v, error = %v", sample, err)
			}
		})
	}
}

func TestLinuxStatisticsBoundsInterfaces(t *testing.T) {
	var content strings.Builder
	content.WriteString(interfaceHeader)
	for i := range MaxLinuxInterfaces {
		content.WriteString(interfaceRow(fmt.Sprintf("vlan-%d", i)))
	}
	interfaces, err := parseLinuxInterfaces(strings.NewReader(content.String()))
	if err != nil || len(interfaces) != MaxLinuxInterfaces {
		t.Fatalf("interfaces = %d, error = %v", len(interfaces), err)
	}
	content.WriteString(interfaceRow("additional"))
	if interfaces, err := parseLinuxInterfaces(strings.NewReader(content.String())); err == nil || interfaces != nil {
		t.Fatalf("over-limit interfaces = %d, error = %v", len(interfaces), err)
	}
}

func TestLinuxStatisticsRespectsCancellation(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	if _, err := readLinuxStatistics(ctx, fstest.MapFS{}); !errors.Is(err, context.Canceled) {
		t.Fatalf("error = %v, want cancellation before opening procfs", err)
	}
}

func TestReadLinuxStatisticsFromKernel(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("requires Linux procfs")
	}
	sample, err := ReadLinuxStatistics(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	var loopback bool
	for _, iface := range sample.Interfaces {
		loopback = loopback || iface.Name == "lo"
	}
	if sample.Memory.TotalBytes == 0 || !loopback {
		t.Fatalf("incomplete Linux sample: total memory = %d, loopback = %t", sample.Memory.TotalBytes, loopback)
	}
}
