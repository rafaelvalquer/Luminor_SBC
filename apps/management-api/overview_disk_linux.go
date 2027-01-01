//go:build linux

package main

import (
	"bufio"
	"math"
	"os"
	"strings"

	"golang.org/x/sys/unix"
)

const overviewObservability = "/var/lib/luminor-observability"
const overviewInstall = "/opt/luminor/sbc"

func readOverviewDisk() *overviewDisk {
	file, err := os.Open("/proc/self/mountinfo")
	if err != nil {
		return nil
	}
	defer file.Close()
	mount := ""
	lines := bufio.NewScanner(file)
	for lines.Scan() {
		fields := strings.Fields(lines.Text())
		if len(fields) < 5 {
			continue
		}
		candidate := fields[4]
		if candidate == overviewObservability {
			mount = candidate
			break
		}
		if (candidate == "/" || overviewInstall == candidate || strings.HasPrefix(overviewInstall, candidate+"/")) &&
			len(candidate) > len(mount) {
			mount = candidate
		}
	}
	if lines.Err() != nil || mount == "" {
		return nil
	}
	var stats unix.Statfs_t
	if err := unix.Statfs(mount, &stats); err != nil || stats.Bsize <= 0 || stats.Blocks == 0 ||
		stats.Bfree > stats.Blocks || stats.Blocks > math.MaxUint64/uint64(stats.Bsize) {
		return nil
	}
	return &overviewDisk{Mount: mount, TotalBytes: stats.Blocks * uint64(stats.Bsize),
		UsedBytes: (stats.Blocks - stats.Bfree) * uint64(stats.Bsize)}
}
