package main

import (
	"context"
	"net/http"
	"strconv"
	"strings"
)

type cdrQueueSample struct {
	PendingEvents uint64 `json:"pending_events"`
	PendingBytes  uint64 `json:"pending_bytes"`
	LimitEvents   uint64 `json:"limit_events"`
	LimitBytes    uint64 `json:"limit_bytes"`
	JournalReplay *bool  `json:"journal_replay_up,omitempty"`
}

func probeCDRQueue(ctx context.Context, tokenFile string) (string, any, string) {
	token, err := readAccessToken(tokenFile)
	if err != nil {
		return "UNKNOWN", nil, "Arquivo de credencial CDR inseguro, inválido ou indisponível"
	}
	const limit = 8 << 10
	status, data, err := readAPIResponse(ctx, managementAPI+"cdr/metrics", token, http.MethodGet, nil, limit)
	if err != nil {
		return "UNKNOWN", nil, "Consulta local de métricas CDR indisponível"
	}
	switch status {
	case http.StatusUnauthorized, http.StatusForbidden:
		return "UNKNOWN", nil, "A Management API recusou a credencial de métricas CDR"
	case http.StatusServiceUnavailable:
		return "UNKNOWN", nil, "Origem de métricas CDR indisponível na Management API"
	case http.StatusOK:
		return assessCDRQueue(data)
	default:
		return "UNKNOWN", nil, "Resposta inesperada da Management API para métricas CDR"
	}
}

func assessCDRQueue(data []byte) (string, any, string) {
	const prefix = "luminor_sbc_cdr_spool_"
	const replayMetric = "luminor_sbc_cdr_journal_replay_up"
	var sample cdrQueueSample
	targets := map[string]*uint64{
		prefix + "pending_events": &sample.PendingEvents,
		prefix + "pending_bytes":  &sample.PendingBytes,
		prefix + "limit_events":   &sample.LimitEvents,
		prefix + "limit_bytes":    &sample.LimitBytes,
	}
	seen := make(map[string]bool, len(targets)+1)
	for line := range strings.SplitSeq(string(data), "\n") {
		name, value, _ := strings.Cut(strings.TrimSpace(line), " ")
		target, required := targets[name]
		if !required && name != replayMetric {
			continue
		}
		n, err := strconv.ParseUint(strings.TrimSpace(value), 10, 63)
		if err != nil || seen[name] || name == replayMetric && n > 1 {
			return "UNKNOWN", nil, "Amostra inconsistente de ocupação da fila CDR"
		}
		seen[name] = true
		if required {
			*target = n
		} else {
			up := n == 1
			sample.JournalReplay = &up
		}
	}
	for name := range targets {
		if !seen[name] {
			return "UNKNOWN", nil, "Amostra incompleta de ocupação da fila CDR"
		}
	}
	if sample.LimitEvents == 0 || sample.LimitBytes == 0 ||
		sample.PendingEvents > sample.LimitEvents || sample.PendingBytes > sample.LimitBytes {
		return "UNKNOWN", nil, "Limites inconsistentes com a ocupação da fila CDR"
	}
	switch {
	case sample.PendingEvents == sample.LimitEvents || sample.PendingBytes == sample.LimitBytes:
		return "FAIL", sample, "A fila CDR atingiu seu limite de eventos ou bytes"
	case sample.JournalReplay != nil && !*sample.JournalReplay:
		return "WARN", sample, "Última verificação da reprodução do journal CDR indisponível"
	default:
		return "PASS", sample, "Ocupação da fila CDR abaixo dos limites"
	}
}
