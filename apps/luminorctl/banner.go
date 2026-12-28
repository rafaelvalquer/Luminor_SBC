package main

import (
	"bytes"
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/netip"
	"os"
	"strings"
	"text/tabwriter"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

const bannerPath = "/etc/luminor/sbc/banner.conf"
const bannerTimeout = 180 * time.Millisecond
const brandMark = "#     #   # #   # ##### #   #  ###  ####\n#     #   # ## ##   #   ##  # #   # #   #\n#     #   # # # #   #   # # # #   # ####\n#     #   # #   #   #   #  ## #   # #  #\n#####  ###  #   # ##### #   #  ###  #   #"

type bannerConfig struct {
	enabled, operations, color            bool
	mode, node, environment, managementIP string
}

func bannerDefaults() bannerConfig {
	return bannerConfig{mode: "full", operations: true, color: true}
}

func parseBanner(data []byte) (bannerConfig, error) {
	cfg := bannerDefaults()
	seen := make(map[string]bool)
	for line := range strings.SplitSeq(string(data), "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		key, value, ok := strings.Cut(line, "=")
		if !ok || seen[key] {
			return cfg, errors.New("configuração de banner inválida")
		}
		seen[key] = true
		switch key {
		case "ENABLED", "OPERATIONS":
			if value != "yes" && value != "no" {
				return cfg, errors.New("opção de banner requer yes ou no")
			}
			if key == "ENABLED" {
				cfg.enabled = value == "yes"
			} else {
				cfg.operations = value == "yes"
			}
		case "COLOR":
			if value != "auto" && value != "no" {
				return cfg, errors.New("cor do banner requer auto ou no")
			}
			cfg.color = value == "auto"
		case "MODE":
			if value != "full" && value != "simple" && value != "logo" {
				return cfg, errors.New("modo de banner inválido")
			}
			cfg.mode = value
		case "NODE", "ENVIRONMENT":
			if !system.ValidHealthNode(value) {
				return cfg, errors.New("identificador de banner inválido")
			}
			if key == "NODE" {
				cfg.node = value
			} else {
				cfg.environment = value
			}
		case "MANAGEMENT_IP":
			ip, err := netip.ParseAddr(value)
			if err != nil || ip.Zone() != "" {
				return cfg, errors.New("IP de gerenciamento inválido")
			}
			cfg.managementIP = ip.String()
		default:
			return cfg, errors.New("opção de banner desconhecida")
		}
	}
	return cfg, nil
}

func loadBannerConfig() (bannerConfig, error) {
	file, err := openProtected(bannerPath)
	if os.IsNotExist(err) {
		return bannerDefaults(), nil
	}
	if err != nil {
		return bannerConfig{}, errors.New("configuração de banner indisponível")
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0022 != 0 {
		return bannerConfig{}, errors.New("modo de configuração de banner inválido")
	}
	data, err := io.ReadAll(io.LimitReader(file, 4097))
	if err != nil || len(data) > 4096 {
		return bannerConfig{}, errors.New("configuração de banner indisponível")
	}
	return parseBanner(data)
}

func bannerTTY(out io.Writer) bool {
	file, ok := out.(*os.File)
	return ok && isTerminal(file)
}

func unicodeTerminal() bool {
	for _, env := range []string{"LC_ALL", "LC_CTYPE", "LANG"} {
		if locale := os.Getenv(env); locale != "" {
			tag := strings.ToLower(locale)
			return strings.Contains(tag, "utf-8") || strings.Contains(tag, "utf8")
		}
	}
	return false
}

func bannerLabel(value string) string {
	var text strings.Builder
	for _, r := range value {
		if text.Len() >= 60 {
			break
		}
		if r < 32 || r > 126 {
			r = '?'
		}
		text.WriteRune(r)
	}
	return text.String()
}

func bannerHealth(snapshot *system.HealthSnapshot, unit string) (string, string) {
	item, ok := observedComponent(snapshot, unit)
	if !ok {
		return "Unknown", "Unknown"
	}
	process := "Unknown"
	switch item.Process {
	case "running":
		process = "Running"
	case "stopped":
		process = "Stopped"
	}
	state := item.Assessment.State
	if state == "" {
		state = string(item.Functional)
	}
	switch state {
	case "healthy":
		return process, "Healthy"
	case "degraded":
		return process, "Degraded"
	case "unavailable":
		return process, "Unavailable"
	default:
		return process, "Unknown"
	}
}

func overallBanner(snapshot *system.HealthSnapshot) string {
	_, sip := bannerHealth(snapshot, system.SignalingUnit)
	_, media := bannerHealth(snapshot, system.MediaUnit)
	for _, state := range []string{"Unavailable", "Degraded", "Unknown"} {
		if state == sip || state == media {
			return state
		}
	}
	return "Healthy"
}

func renderBanner(out io.Writer, cfg bannerConfig, host hostIdentity, snapshot *system.HealthSnapshot, blocks, color bool) error {
	var display bytes.Buffer
	paint := func(code, text string) string {
		if !color {
			return text
		}
		return "\x1b[" + code + "m" + text + "\x1b[0m"
	}
	brand := brandMark
	if blocks {
		brand = strings.ReplaceAll(brand, "#", "█")
	}
	for index, line := range strings.Split(brand, "\n") {
		code := "94"
		if index >= 3 {
			code = "96"
		}
		fmt.Fprintln(&display, paint(code, line))
	}
	fmt.Fprintln(&display, paint("97", "SESSION BORDER CONTROLLER"))
	if cfg.mode != "logo" {
		fmt.Fprintln(&display, paint("90", "Luminor Software | luminorsoftware.com.br"))
	}
	if cfg.mode == "full" && cfg.operations {
		if cfg.node != "" {
			host.Node = cfg.node
		}
		if host.Uptime != nil {
			fmt.Fprintf(&display, "Uptime        %s\n", time.Duration(*host.Uptime*float64(time.Second)).Truncate(time.Second))
		} else {
			fmt.Fprintln(&display, "Uptime        Unknown")
		}
		fmt.Fprintf(&display, "Versao        %s\nNode          %s\nSistema       %s\nArquitetura   %s\n",
			bannerLabel(host.Version), bannerLabel(host.Node), bannerLabel(host.OS), bannerLabel(host.Arch))
		if snapshot != nil && !snapshot.Stale && snapshot.Operations != nil && system.ValidHealthNode(snapshot.Operations.Node) && cfg.node == "" {
			fmt.Fprintf(&display, "Node do SBC   %s\n", bannerLabel(snapshot.Operations.Node))
		}
		if cfg.environment != "" {
			fmt.Fprintf(&display, "Ambiente      %s\n", bannerLabel(cfg.environment))
		}
		if cfg.managementIP != "" {
			fmt.Fprintf(&display, "Gerenciamento %s\n", cfg.managementIP)
		}
		statusColor := map[string]string{"Healthy": "92", "Degraded": "93", "Unavailable": "91", "Unknown": "90"}
		overall := overallBanner(snapshot)
		fmt.Fprintf(&display, "SIP e RTP     %s\n\n", paint(statusColor[overall], overall))
		table := tabwriter.NewWriter(&display, 0, 4, 3, ' ', 0)
		fmt.Fprintln(table, "COMPONENTE\tPROCESSO\tFUNCIONAL")
		for _, service := range services {
			process, state := bannerHealth(snapshot, service.unit)
			fmt.Fprintf(table, "%s\t%s\t%s\n", service.name, process, state)
		}
		_ = table.Flush()
	}
	_, err := out.Write(display.Bytes())
	return err
}

func bannerCommand(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	return command(ctx, "banner", "[--mode full|simple|logo] [--ascii] [--no-color]", args, out, errOut, asJSON, func(flags *flag.FlagSet) action {
		mode := flags.String("mode", "", "apresentação completa, simplificada ou somente marca")
		noColor := flags.Bool("no-color", false, "desativar cores ANSI")
		ascii := flags.Bool("ascii", false, "usar caracteres ASCII")
		login := flags.Bool("login", false, "exibir somente em TTY quando habilitado no perfil")
		return func(ctx context.Context, w io.Writer, jsonOutput bool) error {
			if jsonOutput {
				if *login {
					return nil
				}
				return usageError("banner usa saída de terminal")
			}
			tty := bannerTTY(w)
			if *login && (!tty || !isTerminal(os.Stdin)) {
				return nil
			}
			cfg, err := loadBannerConfig()
			if *login && (err != nil || !cfg.enabled) {
				return nil
			}
			if err != nil {
				return err
			}
			if *mode != "" {
				if *mode != "full" && *mode != "simple" && *mode != "logo" {
					return usageError("modo de banner inválido")
				}
				cfg.mode = *mode
			}
			var host hostIdentity
			var snapshot *system.HealthSnapshot
			if cfg.mode == "full" && cfg.operations {
				host = identifyHost()
				probe, stop := context.WithTimeout(ctx, bannerTimeout)
				snapshot, _ = cachedHealth(probe)
				stop()
			}
			term := os.Getenv("TERM")
			_, noColorEnv := os.LookupEnv("NO_COLOR")
			color := tty && term != "" && term != "dumb" && cfg.color && !noColorEnv && !*noColor
			blocks := tty && term != "" && term != "dumb" && unicodeTerminal() && !*ascii
			return renderBanner(w, cfg, host, snapshot, blocks, color)
		}
	})
}
