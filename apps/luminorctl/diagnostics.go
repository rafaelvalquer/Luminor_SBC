package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"sync"
	"text/tabwriter"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
	"github.com/rafaelvalquer/Luminor_SBC/internal/sipmetrics"
	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

const agentSocket = "/run/luminor-sbc-agent/control.sock"
const schemaVersion = 1
const managedPostgresUnit = "postgresql@17-main.service"

type outputBuffer struct {
	bytes.Buffer
	limit int
}

func (b *outputBuffer) Write(data []byte) (int, error) {
	if len(data) > b.limit-b.Len() {
		return 0, errors.New("limite de saída excedido")
	}
	return b.Buffer.Write(data)
}

func localCommand(ctx context.Context, limit int, program string, args ...string) ([]byte, error) {
	command := exec.CommandContext(ctx, program, args...)
	command.Env = []string{"PATH=/usr/bin:/bin", "LC_ALL=C", "SYSTEMD_COLORS=0", "SYSTEMD_PAGER=cat"}
	command.WaitDelay = 100 * time.Millisecond
	// Use a writer without bytes.Buffer.ReadFrom so io.Copy enforces Write's limit.
	buffer := outputBuffer{limit: limit}
	command.Stdout = writerOnly{&buffer}
	err := command.Run()
	return buffer.Bytes(), err
}

type writerOnly struct{ io.Writer }

func readLocal(path string, limit int64) ([]byte, error) {
	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, limit+1))
	if int64(len(data)) > limit {
		return nil, errors.New("limite de leitura excedido")
	}
	return data, err
}

func agentRead(ctx context.Context, socket, path string, target any) error {
	dialer := net.Dialer{}
	transport := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return dialer.DialContext(ctx, "unix", socket)
	}}
	defer transport.CloseIdleConnections()
	client := http.Client{Transport: transport, CheckRedirect: func(*http.Request, []*http.Request) error {
		return http.ErrUseLastResponse
	}}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://localhost"+path, nil)
	if err != nil {
		return err
	}
	res, err := client.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return fmt.Errorf("Node Agent HTTP %d", res.StatusCode)
	}
	const limit = 256 << 10
	data, err := io.ReadAll(io.LimitReader(res.Body, limit+1))
	if err != nil || len(data) > limit {
		return errors.New("resposta do Node Agent indisponível ou acima do limite")
	}
	return json.Unmarshal(data, target)
}

type hostIdentity struct {
	Version string   `json:"version"`
	Node    string   `json:"node"`
	OS      string   `json:"os"`
	Arch    string   `json:"arch"`
	Uptime  *float64 `json:"uptime_seconds"`
}

func identifyHost() hostIdentity {
	name, _ := os.Hostname()
	if !system.ValidHealthNode(name) {
		name = "Unknown"
	}
	host := hostIdentity{Version: version, Node: name, OS: runtime.GOOS, Arch: runtime.GOARCH}
	if data, err := readLocal("/etc/os-release", 8192); err == nil {
		for line := range strings.SplitSeq(string(data), "\n") {
			if value, ok := strings.CutPrefix(line, "PRETTY_NAME="); ok {
				host.OS = strings.Trim(value, "\"")
				break
			}
		}
	}
	if data, err := readLocal("/proc/uptime", 256); err == nil {
		value, _, _ := strings.Cut(string(data), " ")
		if seconds, err := strconv.ParseFloat(value, 64); err == nil && seconds >= 0 && seconds < 9e9 {
			host.Uptime = &seconds
		}
	}
	return host
}

type service struct {
	unit, name string
	optional   bool
}

var services = []service{
	{system.SignalingUnit, "OpenSIPS", false},
	{system.MediaUnit, "RTPengine", false},
	{"luminor-sbc-api.service", "Management API", false},
	{"luminor-sbc-agent.service", "Node Agent", false},
	{managedPostgresUnit, "PostgreSQL", false},
	{"luminor-sbc-cdr-spool.service", "CDR Spool", true},
	{"luminor-sbc-sip-trace.service", "SIP Ladder", true},
	{system.RC2StandardUnit, "RC.2 Standard", true},
	{system.RC2OptimizedUnit, "Luminor Optimized", true},
}

func cachedHealth(ctx context.Context) (*system.HealthSnapshot, error) {
	var snapshot system.HealthSnapshot
	if err := agentRead(ctx, agentSocket, "/v1/health/history", &snapshot); err != nil {
		return nil, err
	}
	return &snapshot, nil
}

func observedComponent(snapshot *system.HealthSnapshot, unit string) (system.HealthComponent, bool) {
	if snapshot == nil || snapshot.Stale || snapshot.ObservedAt.IsZero() {
		return system.HealthComponent{}, false
	}
	components := snapshot.Components
	if snapshot.Transcoding != nil && (unit == system.RC2StandardUnit || unit == system.RC2OptimizedUnit) {
		components = snapshot.Transcoding.Components
	}
	for _, item := range components {
		if item.Unit == unit && !item.ObservedAt.IsZero() {
			return item, true
		}
	}
	return system.HealthComponent{}, false
}

type sipStatusDetail struct {
	ProcessUptimeSeconds *float64          `json:"process_uptime_seconds"`
	Listeners            []listener        `json:"conventional_listeners"`
	Statistics           sipmetrics.Sample `json:"statistics"`
}
type mediaStatusDetail struct {
	Runtime    *mediaRuntime                `json:"runtime"`
	Instances  []system.TranscodingInstance `json:"transcoding_instances"`
	Statistics *media.Statistics            `json:"statistics"`
	RC2        []rc2MediaObservation        `json:"rc2_observations,omitempty"`
}
type statusReport struct {
	Services []checkResult      `json:"services,omitempty"`
	SIP      *sipStatusDetail   `json:"sip,omitempty"`
	Media    *mediaStatusDetail `json:"media,omitempty"`
	system.Report
	Host   hostIdentity           `json:"host"`
	Health *system.HealthSnapshot `json:"health_intelligence"`
}

type checkResult struct {
	ID         string    `json:"id"`
	Component  string    `json:"component"`
	Category   string    `json:"category"`
	Result     string    `json:"result"`
	Evidence   any       `json:"evidence"`
	ObservedAt time.Time `json:"observed_at"`
	DurationMS int64     `json:"duration_ms"`
	Reason     string    `json:"reason"`
	Resolution string    `json:"resolution,omitempty"`
}

type doctorReport struct {
	Schema  int            `json:"schema_version"`
	Host    hostIdentity   `json:"host"`
	Checks  []checkResult  `json:"checks"`
	Summary map[string]int `json:"summary"`
}

type observation func(context.Context) (string, any, string)

func (report *doctorReport) check(ctx context.Context, id, component, category, resolution string, observe observation) {
	report.record(measure(ctx, id, component, category, resolution, observe))
}

func (report *doctorReport) record(check checkResult) {
	report.Checks = append(report.Checks, check)
	report.Summary[check.Result]++
}

func measure(ctx context.Context, id, component, category, resolution string, observe observation) checkResult {
	start := time.Now()
	probe, cancel := context.WithTimeout(ctx, 600*time.Millisecond)
	defer cancel()
	state, evidence, reason := observe(probe)
	return checkResult{id, component, category, state, evidence, start.UTC(), time.Since(start).Milliseconds(), reason, resolution}
}

func unitObservation(ctx context.Context, target service) (string, any, string) {
	data, err := localCommand(ctx, 4096, "/usr/bin/systemctl", "show", "--no-pager",
		"--property=LoadState,ActiveState,SubState,UnitFileState", "--", target.unit)
	if err != nil {
		return "UNKNOWN", nil, "Consulta ao systemd indisponível"
	}
	fields := make(map[string]string, 4)
	for line := range strings.SplitSeq(string(data), "\n") {
		key, value, _ := strings.Cut(line, "=")
		switch key {
		case "LoadState", "ActiveState", "SubState", "UnitFileState":
			fields[key] = value
		}
	}
	load, active := fields["LoadState"], fields["ActiveState"]
	switch {
	case load == "" || active == "":
		return "UNKNOWN", nil, "Estado incompleto"
	case target.optional && load == "not-found":
		return "SKIPPED", fields, "Unidade opcional ausente"
	case target.optional && active == "inactive" && (fields["UnitFileState"] == "disabled" || fields["UnitFileState"] == "masked"):
		return "SKIPPED", fields, "Unidade opcional desabilitada"
	case load == "loaded" && active == "active":
		return "PASS", fields, "Unidade ativa no systemd"
	case target.optional:
		return "WARN", fields, "Unidade opcional sem processo ativo"
	default:
		return "FAIL", fields, "Unidade obrigatória sem processo ativo"
	}
}

func inspectServices(ctx context.Context, targets []service) []checkResult {
	results := make([]checkResult, len(targets))
	var group sync.WaitGroup
	workers := make(chan struct{}, 3)
	for i, target := range targets {
		group.Go(func() {
			workers <- struct{}{}
			defer func() { <-workers }()
			results[i] = measure(ctx, target.unit, target.name, "unidade", "Consultar a unidade local e o journal autorizado.", func(ctx context.Context) (string, any, string) {
				return unitObservation(ctx, target)
			})
		})
	}
	group.Wait()
	return results
}

func functionalObservation(item system.HealthComponent) (string, any, string) {
	evidence := map[string]any{"functional": item.Functional, "assessment": item.Assessment, "sample_time": item.ObservedAt}
	if item.RC2OutOfScope() {
		return "SKIPPED", evidence, "Instância RC.2 fora do escopo operacional"
	}
	const reason = "Avaliação existente do Health Intelligence"
	switch item.Assessment.State {
	case "healthy":
		return "PASS", evidence, reason
	case "degraded":
		return "WARN", evidence, reason
	case "unavailable":
		return "FAIL", evidence, reason
	}
	switch item.Functional {
	case system.HealthHealthy:
		return "PASS", evidence, reason
	case system.HealthUnavailable:
		return "FAIL", evidence, reason
	default:
		return "UNKNOWN", evidence, reason
	}
}

func collectDoctor(ctx context.Context) doctorReport {
	report := doctorReport{Schema: schemaVersion, Host: identifyHost(), Summary: map[string]int{"PASS": 0, "WARN": 0, "FAIL": 0, "UNKNOWN": 0, "SKIPPED": 0}}
	for _, result := range inspectServices(ctx, services) {
		report.record(result)
	}
	report.check(ctx, "kernel", "Linux", "sistema", "", func(context.Context) (string, any, string) {
		kernel, kErr := readLocal("/proc/sys/kernel/osrelease", 256)
		boot, bErr := readLocal("/proc/sys/kernel/random/boot_id", 64)
		if kErr != nil || bErr != nil || report.Host.Uptime == nil {
			return "UNKNOWN", nil, "Inventário do kernel incompleto"
		}
		return "PASS", map[string]any{"kernel": strings.TrimSpace(string(kernel)), "boot_id": strings.TrimSpace(string(boot)), "logical_cpus": runtime.NumCPU()}, "Inventário do kernel disponível"
	})
	report.check(ctx, "memory", "Linux", "sistema", "", func(ctx context.Context) (string, any, string) {
		stats, err := system.ReadLinuxStatistics(ctx)
		if err != nil {
			return "UNKNOWN", nil, "Medição de memória indisponível"
		}
		evidence := map[string]any{"memory": stats.Memory, "swap_total_kib": nil, "swap_free_kib": nil}
		if data, err := readLocal("/proc/meminfo", 16<<10); err == nil {
			for line := range strings.SplitSeq(string(data), "\n") {
				parts := strings.Fields(line)
				if len(parts) == 3 && parts[2] == "kB" {
					if n, err := strconv.ParseUint(parts[1], 10, 64); err == nil {
						switch parts[0] {
						case "SwapTotal:":
							evidence["swap_total_kib"] = n
						case "SwapFree:":
							evidence["swap_free_kib"] = n
						}
					}
				}
			}
		}
		return "PASS", evidence, "Memória medida pelo kernel"
	})
	for _, disk := range []struct{ id, option string }{{"disk", "-Pk"}, {"inodes", "-Pi"}} {
		report.check(ctx, disk.id, "Linux", "sistema", "Verificar utilização do volume do sistema.", func(ctx context.Context) (string, any, string) {
			data, err := localCommand(ctx, 4096, "/usr/bin/df", disk.option, "--", "/")
			fields := strings.Fields(string(data))
			if err != nil || len(fields) < 6 {
				return "UNKNOWN", nil, "Uso do volume indisponível"
			}
			used, err := strconv.Atoi(strings.TrimSuffix(fields[len(fields)-2], "%"))
			if err != nil {
				return "UNKNOWN", nil, "Uso do volume indisponível"
			}
			if used >= 90 {
				return "WARN", used, "Uso igual ou superior a 90%"
			}
			return "PASS", used, "Percentual de uso observado"
		})
	}
	var snapshot *system.HealthSnapshot
	report.check(ctx, "health-intelligence", "Node Agent", "funcional", "Verificar a coleta de saúde e a permissão existente sobre o socket.", func(ctx context.Context) (string, any, string) {
		var err error
		snapshot, err = cachedHealth(ctx)
		if err != nil || snapshot.Stale || snapshot.ObservedAt.IsZero() {
			return "UNKNOWN", nil, "Amostra ausente, inacessível ou desatualizada"
		}
		return "PASS", snapshot.ObservedAt, "Amostra de saúde disponível"
	})
	for _, target := range services {
		item, observed := observedComponent(snapshot, target.unit)
		if !observed {
			continue
		}
		report.check(ctx, target.unit+"/functional", target.name, "funcional", "Consultar a última amostra funcional e as evidências da engine.", func(context.Context) (string, any, string) {
			return functionalObservation(item)
		})
	}
	diagnoseOperations(ctx, &report)
	return report
}

func showDoctor(ctx context.Context, out io.Writer, asJSON bool, tokenFile, mediaConfig, postgresDatabase, cdrTokenFile string, sipLadderCounters, mediaCodecs bool) error {
	report := collectDoctor(ctx)
	if mediaCodecs {
		report.check(ctx, "rtpengine-codecs", "RTPengine", "mídia", "Conferir o pacote RTPengine instalado no nó.", probeLocalCodecs)
	}
	if sipLadderCounters {
		report.check(ctx, "sip-ladder-counters", "SIP Ladder", "funcional", "Conferir o journal da execução atual e a persistência de metadados do coletor.", probeSIPLadderCounters)
	}
	if cdrTokenFile != "" {
		report.check(ctx, "cdr-spool-queue", "CDR Spool", "funcional", "Conferir a origem das métricas CDR, os limites da fila e a persistência no PostgreSQL.", func(ctx context.Context) (string, any, string) {
			return probeCDRQueue(ctx, cdrTokenFile)
		})
	}
	if postgresDatabase != "" {
		report.check(ctx, "postgresql-query", "PostgreSQL", "funcional", "Conferir o cliente psql, o socket PostgreSQL e o acesso da identidade local ao banco.", func(ctx context.Context) (string, any, string) {
			return probePostgreSQL(ctx, postgresDatabase)
		})
	}
	if mediaConfig != "" {
		report.check(ctx, "media-advertisement-config", "RTPengine", "rede", "Comparar os endereços declarados com network check --media-config e validar o SDP na ponta remota.", func(context.Context) (string, any, string) {
			declaration, err := readMediaDeclarations(mediaConfig)
			if err != nil {
				return "UNKNOWN", nil, "Declarações de mídia indisponíveis ou fora do formato suportado"
			}
			return "PASS", declaration, "Endereços de mídia declarados no arquivo"
		})
	}
	if tokenFile != "" {
		var inspection configInspection
		integrity := measure(ctx, "opensips-config-integrity", "OpenSIPS", "configuração", "Consultar config deployment --current e conferir o arquivo ativo com o artefato da revisão.", func(ctx context.Context) (string, any, string) {
			return probeActiveConfig(ctx, tokenFile, &inspection)
		})
		report.record(integrity)
		state, evidence, reason := assessDeploymentQueue(inspection.deployments)
		report.record(checkResult{
			ID: "config-deployment-queue", Component: "Management API", Category: "configuração",
			Result: state, Evidence: evidence, Reason: reason,
			ObservedAt: integrity.ObservedAt, DurationMS: integrity.DurationMS,
			Resolution: "Consultar config deployment --current e o journal do executor para acompanhar a solicitação.",
		})
		report.check(ctx, "opensips-config-tls-certificates", "OpenSIPS", "configuração", "Conferir a revisão aplicada e os períodos dos certificados públicos declarados.", func(ctx context.Context) (string, any, string) {
			if integrity.Result == "SKIPPED" {
				return "SKIPPED", nil, "Nenhuma revisão aplicada registrada"
			}
			return assessConfiguredCertificates(ctx, inspection.artifact, time.Now())
		})
	}
	if asJSON {
		if err := writeJSON(out, report); err != nil {
			return err
		}
	} else {
		if _, err := fmt.Fprintln(out, "LUMINOR SBC · DOCTOR"); err != nil {
			return err
		}
		for _, check := range report.Checks {
			fmt.Fprintf(out, "[%s] %s / %s — %s\n", check.Result, check.Component, check.ID, check.Reason)
		}
		fmt.Fprintf(out, "PASS %d  WARN %d  FAIL %d  UNKNOWN %d  SKIPPED %d\n", report.Summary["PASS"], report.Summary["WARN"], report.Summary["FAIL"], report.Summary["UNKNOWN"], report.Summary["SKIPPED"])
	}
	if report.Summary["FAIL"] > 0 || report.Summary["UNKNOWN"] > 0 {
		return errors.New("Doctor detectou falhas ou verificações indisponíveis")
	}
	return nil
}

func renderObservedHealth(out io.Writer, snapshot *system.HealthSnapshot, units ...string) {
	if snapshot == nil || snapshot.Stale || snapshot.ObservedAt.IsZero() {
		fmt.Fprintln(out, "Health Intelligence: Unknown")
		return
	}
	fmt.Fprintf(out, "Health Intelligence · %s\n", snapshot.ObservedAt.Format(time.RFC3339))
	table := tabwriter.NewWriter(out, 0, 4, 2, ' ', 0)
	fmt.Fprintln(table, "COMPONENTE\tPROCESSO\tFUNCIONAL\tAVALIAÇÃO")
	for _, service := range services {
		if len(units) > 0 && !slices.Contains(units, service.unit) {
			continue
		}
		if item, ok := observedComponent(snapshot, service.unit); ok {
			fmt.Fprintf(table, "%s\t%q\t%q\t%q\n", service.name, item.Process, item.Functional, item.Assessment.State)
		}
	}
	_ = table.Flush()
}

func doctorCommand(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	return command(ctx, "doctor", "[--token-file ARQUIVO] [--media-config ARQUIVO] [--postgres-database BANCO] [--cdr-token-file ARQUIVO] [--sip-ladder-counters] [--media-codecs] (diagnóstico somente leitura)", args, out, errOut, asJSON, func(flags *flag.FlagSet) action {
		tokenFile := flags.String("token-file", "", "arquivo de sessão com permissão config:read")
		mediaConfig := flags.String("media-config", "", "arquivo RTPengine com endereços de mídia a conferir")
		postgresDatabase := flags.String("postgres-database", "", "banco PostgreSQL a consultar com a identidade local")
		cdrTokenFile := flags.String("cdr-token-file", "", "sessão system:read ou credencial de scrape das métricas CDR")
		sipLadderCounters := flags.Bool("sip-ladder-counters", false, "comparar contadores recentes do coletor SIP Ladder no journal")
		mediaCodecs := flags.Bool("media-codecs", false, "consultar capacidades do binário RTPengine instalado")
		return func(ctx context.Context, out io.Writer, asJSON bool) error {
			return showDoctor(ctx, out, asJSON, *tokenFile, *mediaConfig, *postgresDatabase, *cdrTokenFile, *sipLadderCounters, *mediaCodecs)
		}
	})
}
