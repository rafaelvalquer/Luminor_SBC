package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"strconv"
	"strings"
	"text/tabwriter"
	"time"
	"unicode/utf8"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
	"github.com/rafaelvalquer/Luminor_SBC/internal/sipmetrics"
	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

type trunkConfig struct {
	ID             string  `json:"id"`
	Direction      string  `json:"direction"`
	Address        string  `json:"address"`
	Port           int     `json:"port"`
	Transport      string  `json:"transport"`
	MaxCPS         *int    `json:"max_caps"`
	MaxSessions    *int    `json:"max_sessions"`
	MediaProfile   *string `json:"media_profile"`
	Authentication string  `json:"authentication"`
	Availability   *string `json:"availability"`
	Utilization    *int    `json:"utilization"`
}

func (trunk *trunkConfig) UnmarshalJSON(data []byte) error {
	type fields trunkConfig
	var input struct {
		fields
		Digest json.RawMessage `json:"digest"`
	}
	if err := json.Unmarshal(data, &input); err != nil {
		return err
	}
	*trunk = trunkConfig(input.fields)
	trunk.Availability, trunk.Utilization = nil, nil
	trunk.Authentication = "sem Digest no perfil"
	if len(input.Digest) > 0 && string(input.Digest) != "null" {
		trunk.Authentication = "Digest"
	}
	if trunk.Transport == "" {
		trunk.Transport = "udp"
	}
	return nil
}

func trunkCommand(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	return command(ctx, "sip trunks", "--revision ID [--token-file ARQUIVO] (config:read)", args, out, errOut, asJSON, func(flags *flag.FlagSet) action {
		tokenPath := flags.String("token-file", os.Getenv("LUMINOR_TOKEN_FILE"), "arquivo do token administrativo")
		revision := flags.Int64("revision", 0, "revisão de configuração consultada")
		return func(ctx context.Context, out io.Writer, asJSON bool) error {
			if *revision <= 0 {
				return usageError("--revision exige um ID positivo")
			}
			profile, err := readProfile[struct {
				Trunks []trunkConfig `json:"trunks"`
			}](ctx, *tokenPath, *revision)
			if err != nil {
				return err
			}
			if profile.Trunks == nil {
				return errors.New("revisão sem inventário de trunks")
			}
			if asJSON {
				return emit(out, struct {
					Schema   int           `json:"schema_version"`
					Revision int64         `json:"revision_id"`
					Trunks   []trunkConfig `json:"trunks"`
				}{schemaVersion, *revision, profile.Trunks})
			}
			fmt.Fprintf(out, "Trunks configurados · revisão %d · disponibilidade operacional Unknown\n", *revision)
			table := tabwriter.NewWriter(out, 0, 4, 2, ' ', 0)
			fmt.Fprintln(table, "TRUNK\tDIREÇÃO\tENDEREÇO\tPORTA\tTRANSPORTE\tCPS\tSESSÕES\tPERFIL\tAUTENTICAÇÃO")
			for _, item := range profile.Trunks {
				fmt.Fprintf(table, "%q\t%q\t%q\t%d\t%q\t%s\t%s\t%s\t%s\n", item.ID, item.Direction, item.Address, item.Port, item.Transport, printable(item.MaxCPS), printable(item.MaxSessions), printable(item.MediaProfile), item.Authentication)
			}
			return table.Flush()
		}
	})
}

func printable(value any) string {
	switch value := value.(type) {
	case *int:
		if value != nil {
			return strconv.Itoa(*value)
		}
	case *string:
		if value != nil {
			return strconv.Quote(*value)
		}
	}
	return "Unknown"
}

func routingCommand(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	return command(ctx, "routing test", "--revision ID --inbound TRUNK [--destination NÚMERO] [--source NÚMERO] [--message-file ARQUIVO] [--at RFC3339] [--call-id ID] (config:read; somente simulação)", args, out, errOut, asJSON, func(flags *flag.FlagSet) action {
		tokenPath := flags.String("token-file", os.Getenv("LUMINOR_TOKEN_FILE"), "arquivo do token administrativo")
		revision := flags.Int64("revision", 0, "revisão persistida")
		inbound := flags.String("inbound", "", "trunk de ingresso")
		source := flags.String("source", "", "número A (simulador V2)")
		destination := flags.String("destination", "", "número B")
		at := flags.String("at", "", "instante RFC3339")
		callID := flags.String("call-id", "", "identificador opcional para seleção determinística")
		messageFile := flags.String("message-file", "", "arquivo UTF-8 para prévia de cabeçalhos SIP")
		return func(ctx context.Context, out io.Writer, asJSON bool) error {
			preview := false
			flags.Visit(func(option *flag.Flag) {
				preview = preview || option.Name == "message-file"
			})
			if *revision <= 0 || len(*inbound) == 0 || len(*inbound) > 32 ||
				len(*destination) > configuration.MaxRoutingNumberBytes ||
				len(*source) > configuration.MaxRoutingNumberBytes || len(*callID) > 255 {
				return usageError("informe revisão positiva e trunk, respeitando os limites da API")
			}
			if !preview && *destination == "" {
				return usageError("informe --destination para simular a decisão de roteamento")
			}
			if preview && (*messageFile == "" || *destination == "" && (*source != "" || *callID != "")) {
				return usageError("a prévia exige um arquivo e, para --source ou --call-id, o destino original")
			}
			input := map[string]any{"revision_id": *revision, "inbound": *inbound}
			if *at != "" {
				instant, err := time.Parse(time.RFC3339, *at)
				if err != nil || instant.Nanosecond() != 0 {
					return usageError("--at exige RFC3339 com segundos inteiros")
				}
				input["at"] = instant.UTC().Format(time.RFC3339)
			}
			if *callID != "" {
				input["call_id"] = *callID
			}
			token, err := readAccessToken(*tokenPath)
			if err != nil {
				return err
			}
			path, label, limit := "routing/simulate", "Simulação de roteamento", int64(configuration.MaxArtifactBytes)
			switch {
			case preview:
				message, err := readRoutingMessage(*messageFile)
				if err != nil {
					return err
				}
				path, label, limit = "routing/simulate-headers", "Prévia de cabeçalhos SIP", configuration.MaxSIPPreviewJSON
				input["message"] = message
				if *destination != "" {
					input["number"] = *destination
				}
				if *source != "" {
					input["number_a"] = *source
				}
			case *source != "":
				path += "-v2"
				input["number_a"], input["number_b"] = *source, *destination
			default:
				input["number"] = *destination
			}
			payload, err := json.Marshal(input)
			if err != nil {
				return err
			}
			var result json.RawMessage
			if _, err := apiRequest(ctx, managementAPI+path, token, http.MethodPost, payload, &result, limit); err != nil {
				return err
			}
			if !asJSON {
				fmt.Fprintf(out, "%s · revisão %d\n", label, *revision)
			}
			return emit(out, result)
		}
	})
}

func readRoutingMessage(path string) (string, error) {
	file, err := openProtected(path)
	if err != nil {
		return "", errors.New("arquivo da mensagem SIP inacessível")
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() > configuration.MaxSIPPreviewBytes {
		return "", errors.New("a prévia exige um arquivo regular dentro do limite da API")
	}
	data, err := io.ReadAll(io.LimitReader(file, configuration.MaxSIPPreviewBytes+1))
	message := string(data)
	if err != nil || len(data) == 0 || len(data) > configuration.MaxSIPPreviewBytes || !utf8.ValidString(message) || strings.IndexByte(message, 0) >= 0 {
		return "", errors.New("arquivo da mensagem SIP vazio, inválido ou acima do limite da API")
	}
	return message, nil
}

type codecProfile struct {
	Allowed   []string `json:"allowed_codecs"`
	Preferred []string `json:"preferred_codecs"`
	Engine    string   `json:"transcoding_engine"`
}

func readProfile[T any](ctx context.Context, tokenPath string, revision int64) (T, error) {
	var draft struct {
		Profile T `json:"profile"`
	}
	token, err := readAccessToken(tokenPath)
	if err != nil {
		return draft.Profile, err
	}
	target := managementAPI + "config/versions/" + strconv.FormatInt(revision, 10)
	_, err = apiRequest(ctx, target, token, http.MethodGet, nil, &draft, 4<<20)
	return draft.Profile, err
}

type codecReport struct {
	Schema     int                          `json:"schema_version"`
	Instances  []system.TranscodingInstance `json:"instances"`
	Configured map[string]codecProfile      `json:"configured"`
	Revision   int64                        `json:"revision_id,omitempty"`
	Available  []string                     `json:"available"`
	LocalBuild *codecBuild                  `json:"local_build"`
	Observed   []media.SessionAudioCodec    `json:"observed"`
	Negotiated *[]string                    `json:"negotiated"`
}

func codecCommand(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	return command(ctx, "media codecs", "[--session CALL-ID] [--revision ID --token-file ARQUIVO] (binário local, mídia observada e perfis com config:read)", args, out, errOut, asJSON, func(flags *flag.FlagSet) action {
		revision := flags.Int64("revision", 0, "consultar codecs configurados na revisão")
		session := flags.String("session", "", "consultar o codec predominante da sessão RTPengine")
		tokenPath := flags.String("token-file", os.Getenv("LUMINOR_TOKEN_FILE"), "arquivo do token administrativo")
		return func(ctx context.Context, out io.Writer, asJSON bool) error {
			if *revision < 0 {
				return usageError("--revision exige ID positivo")
			}
			var sessionSet bool
			flags.Visit(func(option *flag.Flag) {
				if option.Name == "session" {
					sessionSet = true
				}
			})
			if sessionSet && !media.ValidCallID(*session) {
				return usageError("--session exige um Call-ID válido de até 256 bytes")
			}
			probe, stop := context.WithTimeout(ctx, 2*time.Second)
			instances := readTranscoding(probe)
			stop()
			report := codecReport{Schema: schemaVersion, Instances: instances.Instances, Revision: *revision}
			report.LocalBuild, report.Available = debianCodecBuild(ctx)
			var observedErr error
			if *session != "" {
				query, cancel := context.WithTimeout(ctx, 450*time.Millisecond)
				report.Observed, observedErr = media.SessionAudioCodecs(query, *session)
				cancel()
			}
			var configErr error
			if *revision > 0 {
				profile, err := readProfile[struct {
					Media map[string]codecProfile `json:"media_profiles"`
				}](ctx, *tokenPath, *revision)
				configErr = err
				if err == nil {
					report.Configured = profile.Media
					if report.Configured == nil {
						report.Configured = map[string]codecProfile{}
					}
				}
			}
			if asJSON {
				if err := emit(out, report); err != nil {
					return err
				}
			} else {
				for _, item := range instances.Instances {
					fmt.Fprintf(out, "%s · %s · versão %q · biblioteca %q · verificada %t\n", item.Engine, item.Status, item.Version, item.LibraryPath, item.StartupVerified)
				}
				if report.Configured == nil {
					fmt.Fprintln(out, "Codecs configurados: Unknown")
				} else {
					fmt.Fprintf(out, "Perfis configurados · revisão %d\n", *revision)
					if err := emit(out, report.Configured); err != nil {
						return err
					}
				}
				renderCodecBuild(out, report.LocalBuild)
				if *session != "" {
					renderObservedCodecs(out, report.Observed)
				}
				fmt.Fprintln(out, "Codecs negociados: Unknown")
			}
			if configErr != nil {
				return configErr
			}
			if observedErr != nil {
				return errors.New("amostra de codecs da sessão RTPengine indisponível")
			}
			for _, item := range instances.Instances {
				if item.Status == "status_unavailable" {
					return errors.New("inventário de transcodificação incompleto")
				}
			}
			return nil
		}
	})
}

func renderCodecBuild(out io.Writer, build *codecBuild) {
	if build == nil {
		fmt.Fprintln(out, "Capacidades do binário local: Unknown")
		return
	}
	fmt.Fprintf(out, "Capacidades do binário local %s · versão do pacote %q\n", build.Binary, build.PackageVersion)
	for _, item := range build.Capabilities {
		fmt.Fprintf(out, "%s · %s\n", item.Codec, item.Support)
	}
}

func renderObservedCodecs(out io.Writer, observed []media.SessionAudioCodec) {
	if len(observed) == 0 {
		fmt.Fprintln(out, "Codecs predominantes observados: Unknown")
		return
	}
	for _, row := range observed {
		codec := "Unknown"
		if row.Codec != nil {
			codec = *row.Codec
		}
		fmt.Fprintf(out, "Codec predominante · perna NG %d · mídia %d · %s\n", row.Leg, row.MediaIndex, codec)
	}
}

func readTranscoding(ctx context.Context) system.TranscodingReport {
	var report system.TranscodingReport
	probe, cancel := context.WithTimeout(ctx, 350*time.Millisecond)
	err := agentRead(probe, agentSocket, "/v1/media/transcoding/instances", &report)
	cancel()
	if err == nil && len(report.Instances) == 2 {
		return report
	}
	return system.InspectTranscoding(ctx)
}

func signalStatistics(ctx context.Context) sipmetrics.Sample {
	probe, stop := context.WithTimeout(ctx, 350*time.Millisecond)
	defer stop()
	var sample sipmetrics.Sample
	if agentRead(probe, agentSocket, "/v1/sip/statistics", &sample) == nil {
		return sample
	}
	return nil
}

func dependencyCommand(ctx context.Context, name, reason string, args []string, out, errOut io.Writer, asJSON bool) int {
	return command(ctx, name, "(dependência operacional)", args, out, errOut, asJSON, func(*flag.FlagSet) action {
		return func(_ context.Context, w io.Writer, jsonOutput bool) error {
			if jsonOutput {
				if err := emit(w, map[string]any{"schema_version": schemaVersion, "status": "unavailable", "reason": reason}); err != nil {
					return err
				}
			}
			return errors.New(reason)
		}
	})
}

func telephonyCommand(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) (int, bool) {
	if len(args) < 2 {
		return 0, false
	}
	switch strings.Join(args[:2], " ") {
	case "sip trunks":
		return trunkCommand(ctx, args[2:], out, errOut, asJSON), true
	case "sip sessions":
		return dependencyCommand(ctx, "sip sessions", "Inventário de diálogos SIP ativos por perna indisponível no contrato atual", args[2:], out, errOut, asJSON), true
	case "media codecs":
		return codecCommand(ctx, args[2:], out, errOut, asJSON), true
	case "routing test":
		return routingCommand(ctx, args[2:], out, errOut, asJSON), true
	}
	return 0, false
}
