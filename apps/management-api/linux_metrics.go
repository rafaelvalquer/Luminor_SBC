package main

import (
	"fmt"
	"net/http"
	"strings"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

var prometheusLabelEscape = strings.NewReplacer(`\`, `\\`, `"`, `\"`, "\n", `\n`)

func linuxMetrics(client *http.Client) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var sample struct {
			CPU        *system.LinuxCPUStatistics        `json:"cpu"`
			Memory     system.LinuxMemoryStatistics      `json:"memory"`
			Interfaces []system.LinuxInterfaceStatistics `json:"interfaces"`
		}
		status, err := agentRequest(r.Context(), client, "/v1/system/statistics", &sample)
		if err != nil || status != http.StatusOK || sample.CPU == nil || sample.Memory.TotalBytes == 0 ||
			sample.Memory.AvailableBytes > sample.Memory.TotalBytes || len(sample.Interfaces) == 0 ||
			len(sample.Interfaces) > system.MaxLinuxInterfaces {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "Linux statistics unavailable"})
			return
		}

		var body strings.Builder
		body.WriteString("# HELP luminor_sbc_linux_cpu_ticks_total Aggregate CPU time in Linux USER_HZ ticks, excluding iowait.\n" +
			"# TYPE luminor_sbc_linux_cpu_ticks_total counter\n")
		cpu := sample.CPU
		for _, mode := range []struct {
			name  string
			ticks uint64
		}{
			{"user", cpu.User}, {"nice", cpu.Nice}, {"system", cpu.System}, {"idle", cpu.Idle},
			{"irq", cpu.IRQ}, {"softirq", cpu.SoftIRQ}, {"steal", cpu.Steal},
		} {
			fmt.Fprintf(&body, "luminor_sbc_linux_cpu_ticks_total{mode=\"%s\"} %d\n", mode.name, mode.ticks)
		}
		body.WriteString("# HELP luminor_sbc_linux_cpu_iowait_ticks Reported CPU I/O wait ticks, which can decrease.\n" +
			"# TYPE luminor_sbc_linux_cpu_iowait_ticks gauge\n")
		fmt.Fprintf(&body, "luminor_sbc_linux_cpu_iowait_ticks %d\n", cpu.IOWait)

		for _, metric := range []struct {
			name, help string
			value      uint64
		}{
			{"memory_total_bytes", "Total usable memory in bytes.", sample.Memory.TotalBytes},
			{"memory_available_bytes", "Estimated memory available without swapping, in bytes.", sample.Memory.AvailableBytes},
		} {
			name := "luminor_sbc_linux_" + metric.name
			fmt.Fprintf(&body, "# HELP %s %s\n# TYPE %s gauge\n%s %d\n", name, metric.help, name, name, metric.value)
		}

		const traffic = "luminor_sbc_linux_network_bytes_total"
		fmt.Fprintf(&body, "# HELP %s Bytes counted by Linux in the Node Agent network namespace.\n# TYPE %s counter\n", traffic, traffic)
		for _, device := range sample.Interfaces {
			label := prometheusLabelEscape.Replace(device.Name)
			fmt.Fprintf(&body, "%s{interface=\"%s\",direction=\"receive\"} %d\n", traffic, label, device.ReceiveBytes)
			fmt.Fprintf(&body, "%s{interface=\"%s\",direction=\"transmit\"} %d\n", traffic, label, device.TransmitBytes)
		}

		setPrometheusHeaders(w)
		_, _ = w.Write([]byte(body.String()))
	}
}
