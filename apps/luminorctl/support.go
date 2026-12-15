package main

import (
	"archive/tar"
	"bufio"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"time"
)

const maxJournalBytes = 128 << 10
const maxBundleBytes = 256 << 10

var journalUnits = map[string]string{
	"opensips": "luminor-sbc-signaling.service", "rtpengine": "luminor-sbc-media.service",
	"node-agent": "luminor-sbc-agent.service", "management-api": "luminor-sbc-api.service",
	"postgresql": "postgresql.service", "cdr-spool": "luminor-sbc-cdr-spool.service",
	"sip-ladder": "luminor-sbc-sip-trace.service",
	"standard":   "luminor-sbc-media-rc2@reference.service", "optimized": "luminor-sbc-media-rc2@optimized.service",
}

type journalEvent struct {
	Time     time.Time `json:"time"`
	Priority uint8     `json:"priority"`
}

func parseJournal(data []byte, limit int) ([]journalEvent, error) {
	events := make([]journalEvent, 0)
	lines := bufio.NewScanner(bytes.NewReader(data))
	lines.Buffer(make([]byte, 4096), maxJournalBytes)
	for lines.Scan() {
		var fields struct {
			Priority string `json:"PRIORITY"`
			Time     string `json:"__REALTIME_TIMESTAMP"`
		}
		if len(events) >= limit || json.Unmarshal(lines.Bytes(), &fields) != nil {
			return nil, errors.New("resposta do journal inválida ou acima do limite")
		}
		priority, err := strconv.ParseUint(fields.Priority, 10, 8)
		micros, timeErr := strconv.ParseInt(fields.Time, 10, 64)
		if err != nil || timeErr != nil || priority > 7 || micros <= 0 || micros > 253402300799999999 {
			return nil, errors.New("metadados do journal inválidos")
		}
		events = append(events, journalEvent{time.UnixMicro(micros).UTC(), uint8(priority)})
	}
	return events, lines.Err()
}

func journal(ctx context.Context, service string, lines, hours, priority int) ([]journalEvent, error) {
	unit, known := journalUnits[service]
	if !known || lines < 1 || lines > 200 || hours < 1 || hours > 24 || priority < 0 || priority > 7 {
		return nil, usageError("informe serviço conhecido, 1–200 linhas, 1–24 horas e prioridade 0–7")
	}
	probe, stop := context.WithTimeout(ctx, 2*time.Second)
	defer stop()
	data, err := localCommand(probe, maxJournalBytes, "/usr/bin/journalctl", "--no-pager", "--quiet", "--system", "--unit="+unit,
		"--output=json", "--output-fields=PRIORITY,__REALTIME_TIMESTAMP", "--lines="+strconv.Itoa(lines),
		"--since="+time.Now().Add(-time.Duration(hours)*time.Hour).UTC().Format("2006-01-02 15:04:05 UTC"),
		"--priority="+strconv.Itoa(priority))
	if err != nil {
		return nil, errors.New("journal indisponível, sem permissão ou acima do limite")
	}
	return parseJournal(data, lines)
}

func logCommand(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	return command(ctx, "logs", "--service COMPONENTE (requer acesso existente ao journal)", args, out, errOut, asJSON, func(flags *flag.FlagSet) action {
		component := flags.String("service", "", "opensips, rtpengine, node-agent, management-api, postgresql, cdr-spool, sip-ladder, standard ou optimized")
		lines := flags.Int("lines", 30, "eventos recentes, máximo 200")
		hours := flags.Int("hours", 1, "período em horas, máximo 24")
		priority := flags.Int("priority", 7, "prioridade máxima do journal, 0–7")
		return func(ctx context.Context, w io.Writer, asJSON bool) error {
			events, err := journal(ctx, *component, *lines, *hours, *priority)
			if err != nil {
				return err
			}
			if asJSON {
				return emit(w, map[string]any{"schema_version": schemaVersion, "service": *component, "events": events})
			}
			fmt.Fprintf(w, "Journal · %s · horário UTC e prioridade\n", *component)
			for _, event := range events {
				fmt.Fprintf(w, "%s  prioridade %d\n", event.Time.Format(time.RFC3339), event.Priority)
			}
			if len(events) == 0 {
				_, err = fmt.Fprintln(w, "Nenhum evento visível para o filtro e o usuário atual.")
			}
			return err
		}
	})
}

type bundleManifest struct {
	Schema      int               `json:"schema_version"`
	Version     string            `json:"cli_version"`
	Created     time.Time         `json:"created_at"`
	Policy      string            `json:"sanitization_policy"`
	Components  []string          `json:"components"`
	Collected   []string          `json:"collected"`
	Excluded    []string          `json:"excluded"`
	Unavailable []string          `json:"unavailable"`
	SHA256      map[string]string `json:"sha256"`
}

type bundleCheck struct {
	ID         string `json:"id"`
	Result     string `json:"result"`
	DurationMS int64  `json:"duration_ms"`
}

func collectBundle(ctx context.Context, journalEnabled bool, tokenFile string) (map[string]any, bundleManifest) {
	probe, stop := context.WithTimeout(ctx, 3*time.Second)
	report := collectDoctor(probe)
	stop()
	checks := make([]bundleCheck, 0, len(report.Checks))
	manifest := bundleManifest{
		Schema: schemaVersion, Version: version, Created: time.Now().UTC(), Policy: "luminor-support-allowlist-v2",
		Components: []string{}, Unavailable: []string{},
		Excluded: []string{"identidade do nó e boot", "endereços e rotas individuais", "mensagens de log", "SIP/SDP e áudio", "identificadores e detalhes de sessões", "perfis e credenciais"},
	}
	for _, item := range services {
		manifest.Components = append(manifest.Components, item.unit)
	}
	for _, check := range report.Checks {
		checks = append(checks, bundleCheck{check.ID, check.Result, check.DurationMS})
		if check.Result == "UNKNOWN" || check.Result == "SKIPPED" {
			manifest.Unavailable = append(manifest.Unavailable, check.ID)
		}
	}
	entries := map[string]any{
		"diagnostics/checks.json": checks, "diagnostics/summary.json": report.Summary,
		"versions/cli.json":   map[string]string{"version": version},
		"system/runtime.json": map[string]any{"arch": report.Host.Arch, "uptime_seconds": report.Host.Uptime},
	}
	addBundleObservations(entries, &manifest, report.Checks)
	addBundleRevision(ctx, entries, &manifest, tokenFile)
	if journalEnabled {
		for _, component := range []string{"opensips", "rtpengine"} {
			name := "services/" + component + "-events.json"
			events, err := journal(ctx, component, 25, 1, 7)
			if err != nil {
				manifest.Unavailable = append(manifest.Unavailable, name)
				continue
			}
			entries[name] = events
		}
	} else {
		manifest.Excluded = append(manifest.Excluded, "metadados do journal")
	}
	return entries, manifest
}

func encodeBundle(ctx context.Context, entries map[string]any, manifest bundleManifest, limit int) ([]byte, error) {
	var names []string
	for name := range entries {
		names = append(names, name)
	}
	slices.Sort(names)
	manifest.Collected = names
	manifest.SHA256 = make(map[string]string, len(names))
	checksums := bytes.Buffer{}
	output := outputBuffer{limit: limit}
	compression := gzip.NewWriter(writerOnly{&output})
	archive := tar.NewWriter(compression)
	var uncompressed int
	add := func(name string, data []byte) error {
		uncompressed += len(data)
		if uncompressed > limit {
			return errors.New("limite de tamanho do pacote excedido")
		}
		if err := ctx.Err(); err != nil {
			return err
		}
		if err := archive.WriteHeader(&tar.Header{Name: name, Mode: 0600, Size: int64(len(data)), ModTime: manifest.Created}); err != nil {
			return err
		}
		_, err := archive.Write(data)
		return err
	}
	for _, name := range names {
		data, err := json.MarshalIndent(entries[name], "", "  ")
		if err != nil {
			return nil, err
		}
		data = append(data, '\n')
		digest := fmt.Sprintf("%x", sha256.Sum256(data))
		manifest.SHA256[name] = digest
		fmt.Fprintf(&checksums, "%s  %s\n", digest, name)
		if err := add(name, data); err != nil {
			return nil, err
		}
	}
	data, err := json.MarshalIndent(manifest, "", "  ")
	if err != nil {
		return nil, err
	}
	data = append(data, '\n')
	fmt.Fprintf(&checksums, "%x  manifest.json\n", sha256.Sum256(data))
	if err := add("manifest.json", data); err != nil {
		return nil, err
	}
	if err := add("checksums.sha256", checksums.Bytes()); err != nil {
		return nil, err
	}
	if err := archive.Close(); err != nil {
		return nil, err
	}
	if err := compression.Close(); err != nil {
		return nil, err
	}
	return output.Bytes(), nil
}

func saveBundle(ctx context.Context, parent string, data []byte) (string, error) {
	destination, err := filepath.Abs(parent)
	if err != nil {
		return "", err
	}
	before, err := os.Lstat(destination)
	if err != nil || !before.IsDir() || !ownedBundleParent(before) {
		return "", errors.New("selecione diretório do operador sem escrita para grupo ou outros e sem link simbólico na entrada")
	}
	root, err := os.OpenRoot(destination)
	if err != nil {
		return "", err
	}
	defer root.Close()
	actual, err := root.Stat(".")
	if err != nil || !os.SameFile(before, actual) || !ownedBundleParent(actual) {
		return "", errors.New("diretório de destino alterado")
	}
	dir := "luminor-support-" + rand.Text()
	if err := root.Mkdir(dir, 0700); err != nil {
		return "", err
	}
	archive := filepath.Join(dir, "luminor-support.tar.gz")
	partial := filepath.Join(dir, "luminor-support.part")
	success := false
	defer func() {
		if !success {
			_ = root.Remove(partial)
			_ = root.Remove(dir)
		}
	}()
	file, err := root.OpenFile(partial, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return "", err
	}
	_, writeErr := file.Write(data)
	if writeErr == nil {
		writeErr = file.Sync()
	}
	if err := errors.Join(writeErr, file.Close(), ctx.Err()); err != nil {
		return "", err
	}
	if err := root.Rename(partial, archive); err != nil {
		return "", err
	}
	success = true
	return filepath.Join(destination, archive), nil
}

func bundleCommand(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	return command(ctx, "support-bundle", "[--output-dir DIRETÓRIO] [--journal] [--token-file ARQUIVO]", args, out, errOut, asJSON, func(flags *flag.FlagSet) action {
		home, _ := os.UserHomeDir()
		parent := flags.String("output-dir", home, "diretório local do operador")
		logs := flags.Bool("journal", false, "incluir horário e prioridade de eventos recentes de OpenSIPS e RTPengine")
		tokenFile := flags.String("token-file", "", "arquivo da sessão config:read para incluir os IDs da revisão aplicada e verificada")
		return func(ctx context.Context, w io.Writer, asJSON bool) error {
			entries, manifest := collectBundle(ctx, *logs, *tokenFile)
			data, err := encodeBundle(ctx, entries, manifest, maxBundleBytes)
			if err != nil {
				return err
			}
			path, err := saveBundle(ctx, *parent, data)
			if err != nil {
				return err
			}
			sum := fmt.Sprintf("%x", sha256.Sum256(data))
			if asJSON {
				return emit(w, map[string]any{"schema_version": schemaVersion, "path": path, "sha256": sum, "bytes": len(data), "unavailable": manifest.Unavailable})
			}
			_, err = fmt.Fprintf(w, "Pacote de suporte · %q\nSHA-256 %s\n", path, sum)
			return err
		}
	})
}
