package main

import (
	"context"
	"encoding/hex"
	"encoding/json"
	"strconv"
	"strings"
	"time"
)

const sipLadderUnit = "luminor-sbc-sip-trace.service"
const sipLadderCounterMessage = "INFO SIP trace collector counters "

var sipLadderCounterNames = [...]string{
	"stored", "invalid", "queue_full", "trace_limit", "identity_rejected", "persist_errors", "prune_errors", "pruned",
}

type sipLadderRun struct {
	state, loadState, invocation, pid string
}

func readSIPLadderRun(ctx context.Context) (sipLadderRun, error) {
	var run sipLadderRun
	data, err := localCommand(ctx, 4096, "/usr/bin/systemctl", "show", "--no-pager",
		"--property=LoadState,ActiveState,InvocationID,MainPID", "--", sipLadderUnit)
	for line := range strings.SplitSeq(string(data), "\n") {
		key, value, _ := strings.Cut(line, "=")
		switch key {
		case "LoadState":
			run.loadState = value
		case "ActiveState":
			run.state = value
		case "InvocationID":
			run.invocation = value
		case "MainPID":
			run.pid = value
		}
	}
	return run, err
}

func probeSIPLadderCounters(ctx context.Context) (string, any, string) {
	run, err := readSIPLadderRun(ctx)
	if err != nil {
		return "UNKNOWN", nil, "Estado da unidade SIP Ladder indisponível"
	}
	if run.loadState == "not-found" {
		return "SKIPPED", nil, "Unidade SIP Ladder ausente"
	}
	pid, pidErr := strconv.ParseUint(run.pid, 10, 31)
	invocation, idErr := hex.DecodeString(run.invocation)
	if run.state != "active" || pidErr != nil || pid < 2 || idErr != nil ||
		len(invocation) != 16 || run.invocation == strings.Repeat("0", 32) {
		return "UNKNOWN", nil, "Execução ativa do coletor SIP Ladder indisponível"
	}
	since := time.Now().Add(-150 * time.Second).UTC().Format("2006-01-02 15:04:05 UTC")
	data, err := localCommand(ctx, 8<<10, "/usr/bin/journalctl", "--no-pager", "--quiet", "--system", "--boot=0",
		"--output=json", "--output-fields=MESSAGE,__REALTIME_TIMESTAMP", "--lines=2", "--reverse",
		"--since="+since, "--grep="+sipLadderCounterMessage, "_SYSTEMD_UNIT="+sipLadderUnit,
		"_SYSTEMD_INVOCATION_ID="+run.invocation, "_PID="+run.pid)
	if err != nil {
		return "UNKNOWN", nil, "Journal do coletor SIP Ladder sem amostra recente ou sem acesso"
	}
	current, err := readSIPLadderRun(ctx)
	if err != nil || current != run {
		return "UNKNOWN", nil, "A execução do coletor SIP Ladder mudou durante a leitura"
	}
	return assessSIPLadderCounters(data, time.Now())
}

type sipLadderSample struct {
	at     time.Time
	counts map[string]uint64
}

type sipLadderEvidence struct {
	LatestAt   time.Time         `json:"latest_at"`
	PreviousAt *time.Time        `json:"previous_at,omitempty"`
	Totals     map[string]uint64 `json:"totals"`
	Delta      map[string]uint64 `json:"delta,omitempty"`
}

func parseSIPLadderSample(line string) (sipLadderSample, bool) {
	var fields struct {
		Message string `json:"MESSAGE"`
		Time    string `json:"__REALTIME_TIMESTAMP"`
	}
	if json.Unmarshal([]byte(line), &fields) != nil {
		return sipLadderSample{}, false
	}
	micros, err := strconv.ParseInt(fields.Time, 10, 64)
	_, counters, found := strings.Cut(fields.Message, sipLadderCounterMessage)
	values := strings.Fields(counters)
	if len(values) == len(sipLadderCounterNames)+1 {
		// Accept the current collector format while keeping the legacy evidence fields.
		name, value, _ := strings.Cut(values[len(sipLadderCounterNames)], "=")
		if _, err := strconv.ParseUint(value, 10, 64); err != nil || name != "profile_skipped" {
			return sipLadderSample{}, false
		}
		values = values[:len(sipLadderCounterNames)]
	}
	if err != nil || micros <= 0 || micros > 253402300799999999 || !found || len(values) != len(sipLadderCounterNames) {
		return sipLadderSample{}, false
	}
	sample := sipLadderSample{at: time.UnixMicro(micros).UTC(), counts: make(map[string]uint64, len(values))}
	for index, field := range values {
		name, value, _ := strings.Cut(field, "=")
		count, err := strconv.ParseUint(value, 10, 64)
		if err != nil || name != sipLadderCounterNames[index] {
			return sipLadderSample{}, false
		}
		sample.counts[name] = count
	}
	return sample, true
}

func assessSIPLadderCounters(data []byte, now time.Time) (string, any, string) {
	lines := strings.Split(strings.TrimSpace(string(data)), "\n")
	latest, ok := parseSIPLadderSample(lines[0])
	if !ok || len(lines) > 2 || latest.at.After(now) || now.Sub(latest.at) > 90*time.Second {
		return "UNKNOWN", nil, "Amostra de contadores SIP Ladder ausente, inválida ou desatualizada"
	}
	evidence := sipLadderEvidence{LatestAt: latest.at, Totals: latest.counts}
	if len(lines) == 1 {
		return "UNKNOWN", evidence, "Apenas uma amostra SIP Ladder recente da execução ativa"
	}
	previous, ok := parseSIPLadderSample(lines[1])
	if !ok || !previous.at.Before(latest.at) || now.Sub(previous.at) > 150*time.Second {
		return "UNKNOWN", nil, "Janela de amostragem SIP Ladder inconsistente"
	}
	evidence.PreviousAt = &previous.at
	evidence.Delta = make(map[string]uint64, len(latest.counts))
	for name, count := range latest.counts {
		if count < previous.counts[name] {
			return "UNKNOWN", nil, "Contadores SIP Ladder retrocederam entre as amostras"
		}
		evidence.Delta[name] = count - previous.counts[name]
	}
	if evidence.Delta["queue_full"] != 0 || evidence.Delta["persist_errors"] != 0 || evidence.Delta["prune_errors"] != 0 {
		return "WARN", evidence, "O intervalo registrou descarte por fila cheia ou erros de persistência ou retenção"
	}
	return "PASS", evidence, "O intervalo observado ficou sem descarte por fila cheia ou erros de persistência ou retenção"
}
