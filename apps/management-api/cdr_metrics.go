package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"math"
	"mime"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

const cdrMetricsMaxBytes = 8 << 10
const cdrAdmissionMetric = "luminor_sbc_cdr_admission_total"
const cdrSpoolMetricPrefix = "luminor_sbc_cdr_spool_"
const cdrJournalMetricPrefix = "luminor_sbc_cdr_journal_"

var cdrAdmissionResults = [...]string{"rejected", "receive_error", "queue_full", "persist_error", "ack_sent", "ack_error"}

type cdrMetricGauge struct{ name, help string }

var cdrSpoolGauges = [...]cdrMetricGauge{
	{"pending_events", "Published records pending replay."},
	{"pending_bytes", "Logical bytes in published records pending replay."},
	{"limit_events", "Configured limit for pending records."},
	{"limit_bytes", "Configured logical byte limit for pending records."},
}

var cdrJournalGauges = [...]cdrMetricGauge{
	{"pending_bytes", "Bytes in journal segments pending a replay checkpoint."},
	{"retained_bytes", "Logical bytes in the active and sealed journal segments."},
	{"replay_up", "Whether the latest journal replay pass completed and its byte measurements are fresh."},
	{"last_checkpoint_timestamp_seconds", "Unix timestamp of the latest journal checkpoint saved by this process, or zero."},
}

var cdrJournalFilesystemGauges = [...]cdrMetricGauge{
	{"filesystem_stats_up", "Whether the latest journal filesystem statistics are valid and fresh."},
	{"filesystem_available_bytes", "Bytes available to unprivileged users on the journal filesystem."},
	{"filesystem_available_inodes", "Free inodes on the journal filesystem, or zero when inode accounting is unavailable."},
	{"filesystem_total_inodes", "Total inodes on the journal filesystem, or zero when the filesystem does not report the total."},
}

type cdrMetricsScraper struct {
	client     *http.Client
	credential *metricsCredential
}

func newCDRMetricsScraper(path string, credential *metricsCredential) (cdrMetricsScraper, error) {
	scraper := cdrMetricsScraper{credential: credential}
	if path == "" {
		return scraper, nil
	}
	if !filepath.IsAbs(path) || filepath.Clean(path) != path {
		return scraper, errors.New("CDR metrics socket must use an absolute canonical path")
	}
	scraper.client = &http.Client{
		Timeout: 2 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
		Transport: &http.Transport{
			DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
				dir, err := os.Lstat(filepath.Dir(path))
				if err != nil || (dir.Mode() != os.ModeDir|0700 && dir.Mode() != os.ModeDir|0750) {
					return nil, errors.New("CDR metrics socket directory is unavailable")
				}
				info, err := os.Lstat(path)
				socketMode := os.ModeSocket | 0600
				if dir.Mode().Perm() == 0750 {
					socketMode = os.ModeSocket | 0660
				}
				if err != nil || info.Mode() != socketMode {
					return nil, errors.New("CDR metrics socket is unavailable")
				}
				return (&net.Dialer{}).DialContext(ctx, "unix", path)
			},
			DisableKeepAlives:      true,
			MaxConnsPerHost:        4,
			MaxResponseHeaderBytes: 8 << 10,
		},
	}
	return scraper, nil
}

func readSpoolMetrics(ctx context.Context, client *http.Client, path string) (map[string]uint64, error) {
	if client == nil {
		return nil, errors.New("CDR metrics socket is not configured")
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://localhost"+path, nil)
	if err != nil {
		return nil, err
	}
	response, err := client.Do(request)
	if err != nil {
		return nil, err
	}
	defer response.Body.Close()
	mediaType, params, typeErr := mime.ParseMediaType(response.Header.Get("Content-Type"))
	if response.StatusCode != http.StatusOK || typeErr != nil || mediaType != "text/plain" || params["version"] != "0.0.4" {
		return nil, errors.New("invalid CDR metrics response")
	}
	body, err := io.ReadAll(io.LimitReader(response.Body, cdrMetricsMaxBytes+1))
	if err != nil || len(body) > cdrMetricsMaxBytes {
		return nil, errors.New("invalid CDR metrics response size")
	}
	values := make(map[string]uint64)
	for _, line := range strings.Split(string(body), "\n") {
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		key, encoded, ok := strings.Cut(line, " ")
		number, parseErr := strconv.ParseUint(encoded, 10, 64)
		if _, duplicate := values[key]; !ok || duplicate || parseErr != nil {
			return nil, errors.New("invalid or duplicate CDR metric")
		}
		values[key] = number
	}
	return values, nil
}

func readCDRMetrics(ctx context.Context, client *http.Client) (map[string]uint64, error) {
	values, err := readSpoolMetrics(ctx, client, "/metrics")
	if err != nil {
		return nil, err
	}
	baseCount := len(cdrAdmissionResults) + len(cdrSpoolGauges)
	journalCount := baseCount + len(cdrJournalGauges)
	fullCount := journalCount + len(cdrJournalFilesystemGauges)
	for _, result := range cdrAdmissionResults {
		if _, ok := values[cdrAdmissionMetric+"{outcome="+strconv.Quote(result)+"}"]; !ok {
			return nil, errors.New("incomplete CDR admission metrics")
		}
	}
	for _, gauge := range cdrSpoolGauges {
		if _, ok := values[cdrSpoolMetricPrefix+gauge.name]; !ok {
			return nil, errors.New("incomplete CDR spool metrics")
		}
	}
	for _, unit := range []string{"events", "bytes"} {
		limit := values[cdrSpoolMetricPrefix+"limit_"+unit]
		if limit == 0 || limit > math.MaxInt64 || values[cdrSpoolMetricPrefix+"pending_"+unit] > limit {
			return nil, errors.New("inconsistent CDR spool limits")
		}
	}
	if len(values) == baseCount {
		return values, nil
	}
	if len(values) != journalCount && len(values) != fullCount {
		return nil, errors.New("unexpected CDR metric")
	}
	for _, gauge := range cdrJournalGauges {
		if _, ok := values[cdrJournalMetricPrefix+gauge.name]; !ok {
			return nil, errors.New("incomplete CDR journal metrics")
		}
	}
	if values[cdrJournalMetricPrefix+"replay_up"] > 1 ||
		values[cdrJournalMetricPrefix+"pending_bytes"] > values[cdrJournalMetricPrefix+"retained_bytes"] {
		return nil, errors.New("inconsistent CDR journal metrics")
	}
	if len(values) == fullCount {
		for _, gauge := range cdrJournalFilesystemGauges {
			if _, ok := values[cdrJournalMetricPrefix+gauge.name]; !ok {
				return nil, errors.New("incomplete CDR journal filesystem metrics")
			}
		}
		up := values[cdrJournalMetricPrefix+"filesystem_stats_up"]
		bytes := values[cdrJournalMetricPrefix+"filesystem_available_bytes"]
		inodes := values[cdrJournalMetricPrefix+"filesystem_available_inodes"]
		total := values[cdrJournalMetricPrefix+"filesystem_total_inodes"]
		if up > 1 || inodes > total || (up == 0 && (bytes != 0 || inodes != 0 || total != 0)) {
			return nil, errors.New("inconsistent CDR journal filesystem metrics")
		}
	}
	return values, nil
}

func (scraper cdrMetricsScraper) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	values, err := readCDRMetrics(r.Context(), scraper.client)
	if err != nil {
		w.Header().Set("Cache-Control", "no-store")
		jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "CDR spool metrics unavailable"})
		return
	}
	setPrometheusHeaders(w)
	_, _ = fmt.Fprintf(w, "# HELP %s Completed CDR admission connections by outcome.\n# TYPE %s counter\n", cdrAdmissionMetric, cdrAdmissionMetric)
	for _, result := range cdrAdmissionResults {
		key := cdrAdmissionMetric + "{outcome=" + strconv.Quote(result) + "}"
		_, _ = fmt.Fprintf(w, "%s %d\n", key, values[key])
	}
	for _, gauge := range cdrSpoolGauges {
		name := cdrSpoolMetricPrefix + gauge.name
		_, _ = fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s gauge\n%s %d\n", name, gauge.help, name, name, values[name])
	}
	for _, family := range [][]cdrMetricGauge{cdrJournalGauges[:], cdrJournalFilesystemGauges[:]} {
		for _, gauge := range family {
			name := cdrJournalMetricPrefix + gauge.name
			if value, ok := values[name]; ok {
				_, _ = fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s gauge\n%s %d\n", name, gauge.help, name, name, value)
			}
		}
	}
}
