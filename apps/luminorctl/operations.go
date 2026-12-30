package main

import (
	"context"
	"crypto/x509"
	"encoding/json"
	"encoding/pem"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"net/netip"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
)

type listener struct {
	Transport string `json:"transport"`
	Address   string `json:"address"`
	Port      uint16 `json:"port"`
	Loopback  bool   `json:"loopback"`
}

type mediaBinding struct {
	Name             string     `json:"name"`
	Address          netip.Addr `json:"address"`
	InLocalInventory *bool      `json:"in_local_inventory"`
}

type localNetwork struct {
	MediaBindings     []mediaBinding     `json:"media_bindings"`
	Schema            int                `json:"schema_version"`
	Interfaces        *network.Inventory `json:"inventory"`
	Links             json.RawMessage    `json:"links"`
	Routes4           json.RawMessage    `json:"routes_v4"`
	Routes6           json.RawMessage    `json:"routes_v6"`
	DNS               []string           `json:"dns_servers"`
	Listeners         []listener         `json:"known_port_listeners"`
	MediaInterfaces   *[]string          `json:"media_interfaces"`
	NAT               *string            `json:"nat"`
	MediaDeclarations *mediaDeclarations `json:"media_declarations,omitempty"`
	Errors            []string           `json:"unavailable"`
	Revision          *revisionNetwork   `json:"expected_revision,omitempty"`
}

func (report *localNetwork) fillMediaBindings(interfaces []mediaInterface) {
	if interfaces == nil {
		return
	}
	names := make([]string, 0, len(interfaces))
	report.MediaBindings = make([]mediaBinding, 0, len(interfaces))
	localAddresses := localInterfaceAddresses(report.Interfaces)
	for _, item := range interfaces {
		binding := mediaBinding{Name: item.Name, Address: item.Address}
		if report.Interfaces != nil {
			present := localAddresses[item.Address.Unmap().WithZone("")]
			binding.InLocalInventory = &present
		}
		if !slices.Contains(names, item.Name) {
			names = append(names, item.Name)
		}
		report.MediaBindings = append(report.MediaBindings, binding)
	}
	report.MediaInterfaces = &names
}

func boundedCommand(ctx context.Context, program string, args ...string) ([]byte, error) {
	probe, stop := context.WithTimeout(ctx, 650*time.Millisecond)
	defer stop()
	return localCommand(probe, 128<<10, program, args...)
}

func observeListeners(ctx context.Context) ([]listener, error) {
	return observeListenerScope(ctx, false, nil)
}

var internalListenerPorts = [...]uint16{8080, 18888, 2223, 2224, 22230, 22231}

func listenerFilter(includeRevisionSockets bool, expected []revisionSocket) string {
	ports := append([]uint16{5060, 5061, 5432}, internalListenerPorts[:]...)
	if includeRevisionSockets {
		ports = append(ports, 9061, 15060)
	}
	for _, item := range expected {
		if !slices.Contains(ports, item.Port) {
			ports = append(ports, item.Port)
		}
	}
	terms := make([]string, 0, len(ports))
	for _, port := range ports {
		terms = append(terms, "sport = :"+strconv.FormatUint(uint64(port), 10))
	}
	return "( " + strings.Join(terms, " or ") + " )"
}

func observeListenerScope(ctx context.Context, includeRevisionSockets bool, expected []revisionSocket) ([]listener, error) {
	data, err := boundedCommand(ctx, "/usr/bin/ss", "-H", "-lntu", listenerFilter(includeRevisionSockets, expected))
	if err != nil {
		return nil, err
	}
	items := make([]listener, 0)
	for line := range strings.SplitSeq(strings.TrimSpace(string(data)), "\n") {
		fields := strings.Fields(line)
		if len(fields) == 0 {
			continue
		}
		if len(fields) != 6 || (fields[0] != "tcp" && fields[0] != "udp") {
			return nil, errors.New("formato de listener desconhecido")
		}
		host, p, err := net.SplitHostPort(fields[4])
		port, pErr := strconv.ParseUint(p, 10, 16)
		if err != nil || pErr != nil || port == 0 {
			return nil, errors.New("listener inválido")
		}
		ip, parseErr := netip.ParseAddr(host)
		if parseErr != nil && host != "*" {
			return nil, errors.New("endereço de listener inválido")
		}
		items = append(items, listener{fields[0], host, uint16(port), ip.Unmap().IsLoopback()})
	}
	return items, nil
}

func dnsServers() ([]string, error) {
	data, err := readLocal("/etc/resolv.conf", 16<<10)
	if err != nil {
		return nil, err
	}
	addresses := make([]string, 0)
	for line := range strings.SplitSeq(string(data), "\n") {
		fields := strings.Fields(line)
		if len(fields) < 2 || fields[0] != "nameserver" {
			continue
		}
		if addr, err := netip.ParseAddr(fields[1]); err == nil {
			addresses = append(addresses, addr.String())
		}
	}
	return addresses, nil
}

func networkCheck(ctx context.Context, includeRevisionSockets bool, expected []revisionSocket) localNetwork {
	report := localNetwork{Schema: schemaVersion, Errors: []string{}}
	if inventory, err := network.CollectInterfaces(); err == nil && len(inventory.Interfaces) <= 128 {
		report.Interfaces = &inventory
	} else {
		report.Errors = append(report.Errors, "interfaces")
	}
	for _, item := range []struct {
		key  string
		dst  *json.RawMessage
		args []string
	}{
		{"links", &report.Links, linkArgs},
		{"routes_v4", &report.Routes4, routeArgs("-4")},
		{"routes_v6", &report.Routes6, routeArgs("-6")},
	} {
		data, err := readNetworkJSON(ctx, item.args...)
		if err == nil {
			*item.dst = data
		} else {
			report.Errors = append(report.Errors, item.key)
		}
	}
	if dns, err := dnsServers(); err == nil {
		report.DNS = dns
	} else {
		report.Errors = append(report.Errors, "dns")
	}
	if listeners, err := observeListenerScope(ctx, includeRevisionSockets, expected); err == nil {
		report.Listeners = listeners
	} else {
		report.Errors = append(report.Errors, "listeners")
	}

	if _, observed := sampleMedia(ctx); observed != nil {
		report.fillMediaBindings(observed.Interfaces)
	}
	return report
}

type filePolicy struct {
	Path  string `json:"path"`
	Mode  string `json:"mode,omitempty"`
	State string `json:"state"`
}

func inspectFile(path string, credential bool) filePolicy {
	item := filePolicy{Path: path, State: "unknown"}
	info, err := os.Lstat(path)
	if err != nil {
		if os.IsNotExist(err) {
			item.State = "absent"
		}
		return item
	}
	item.Mode = fmt.Sprintf("%04o", info.Mode().Perm())
	if !info.Mode().IsRegular() {
		item.State = "non_regular"
	} else if info.Mode().Perm()&0022 != 0 || credential && info.Mode().Perm()&0077 != 0 {
		item.State = "broad_permissions"
	} else {
		item.State = "mode_observed"
	}
	return item
}

func configFiles() []filePolicy {
	return []filePolicy{
		inspectFile("/etc/luminor/sbc/opensips.cfg", false),
		inspectFile("/etc/luminor/sbc/rtpengine.conf", false),
		inspectFile("/etc/luminor/sbc/rtpengine-standard.conf", false),
		inspectFile("/etc/luminor/sbc/alpha/db-url", true),
		inspectFile("/etc/luminor/sbc/alpha/totp-key", true),
		inspectFile("/etc/luminor/sbc/api-db-url", true),
		inspectFile("/etc/luminor/sbc/totp-key", true),
	}
}

func internalListenerState(listeners []listener) string {
	state := "unknown"
	for _, item := range listeners {
		if !slices.Contains(internalListenerPorts[:], item.Port) {
			continue
		}
		if !item.Loopback {
			return "non_loopback_listener_observed"
		}
		state = "observed_loopback"
	}
	return state
}

type certificatePeriod struct {
	NotBefore time.Time `json:"not_before"`
	NotAfter  time.Time `json:"not_after"`
	State     string    `json:"state"`
}

func checkCertificate(path string, now time.Time) (*certificatePeriod, error) {
	absolute, err := filepath.Abs(path)
	if err != nil {
		return nil, err
	}
	file, err := openProtected(absolute)
	if err != nil {
		return nil, errors.New("certificado público indisponível")
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0022 != 0 {
		return nil, errors.New("certificado público inacessível ou modo inesperado")
	}
	const limit = 64 << 10
	data, err := io.ReadAll(io.LimitReader(file, limit+1))
	if err != nil || len(data) > limit {
		return nil, errors.New("certificado público indisponível")
	}
	block, _ := pem.Decode(data)
	if block == nil || block.Type != "CERTIFICATE" {
		return nil, errors.New("certificado PEM público requerido")
	}
	cert, err := x509.ParseCertificate(block.Bytes)
	if err != nil {
		return nil, errors.New("certificado PEM inválido")
	}
	state := "within_period"
	if now.Before(cert.NotBefore) || now.After(cert.NotAfter) {
		state = "outside_period"
	}
	return &certificatePeriod{cert.NotBefore, cert.NotAfter, state}, nil
}

type securityReport struct {
	Schema               int                   `json:"schema_version"`
	Files                []filePolicy          `json:"files"`
	Listeners            []listener            `json:"known_port_listeners"`
	InternalBindings     string                `json:"internal_bindings"`
	Firewall             string                `json:"nftables_inventory"`
	Certificate          *certificatePeriod    `json:"certificate_period"`
	Unverified           []string              `json:"unverified_controls"`
	ActivePolicy         *activeSecurityPolicy `json:"active_policy,omitempty"`
	AdministrativePolicy *administrativePolicy `json:"administrative_policy,omitempty"`
	LocalTLS             *localTLSReport       `json:"local_tls,omitempty"`
}

func securityStatus(ctx context.Context, certificate, tokenFile, rolesTokenFile string, tlsProbe localTLSOptions) (securityReport, error) {
	report := securityReport{Schema: schemaVersion, Files: configFiles(), InternalBindings: "unknown", Firewall: "unknown",
		Unverified: []string{"efetividade do firewall", "ACLs e autenticação SIP ativas", "RBAC e MFA efetivos", "TLS negociado", "CPS e quotas aplicados"}}
	var policyErr error
	if tlsProbe.enabled() {
		address, err := tlsProbe.endpoint()
		if err != nil {
			return report, err
		}
		report.LocalTLS, policyErr = observeLocalTLS(ctx, address, tlsProbe)
		if report.LocalTLS.State == "observed" {
			if i := slices.Index(report.Unverified, "TLS negociado"); i >= 0 {
				report.Unverified[i] = "TLS negociado nos demais listeners"
			}
		}
	}
	if tokenFile != "" {
		var activeErr error
		report.ActivePolicy, activeErr = observeActiveSecurityPolicy(ctx, tokenFile)
		policyErr = errors.Join(policyErr, activeErr)
	}
	if rolesTokenFile != "" {
		var rolesErr error
		report.AdministrativePolicy, rolesErr = observeAdministrativePolicy(ctx, managementAPI+"roles", rolesTokenFile)
		policyErr = errors.Join(policyErr, rolesErr)
	}
	listeners, listenErr := observeListeners(ctx)
	report.Listeners = listeners
	report.InternalBindings = internalListenerState(listeners)
	problem := report.InternalBindings == "non_loopback_listener_observed"
	data, nftErr := boundedCommand(ctx, "/usr/sbin/nft", "-j", "list", "tables")
	if nftErr == nil {
		var inventory struct {
			Tables []json.RawMessage `json:"nftables"`
		}
		if json.Unmarshal(data, &inventory) == nil && inventory.Tables != nil {
			report.Firewall = "inventory_read"
		}
	}
	if certificate != "" {
		cert, err := checkCertificate(certificate, time.Now())
		if err != nil {
			return report, err
		}
		report.Certificate = cert
		problem = problem || cert.State == "outside_period"
	}
	for _, file := range report.Files {
		problem = problem || file.State == "broad_permissions" || file.State == "non_regular"
	}
	if policyErr != nil {
		return report, policyErr
	}
	if problem || listenErr != nil || report.InternalBindings == "unknown" || report.Firewall == "unknown" {
		return report, errors.New("verificações de segurança incompletas ou com alertas")
	}
	return report, nil
}

func diagnoseOperations(ctx context.Context, report *doctorReport) {
	report.check(ctx, "rtpengine-ng", "RTPengine", "funcional", "Verificar o socket NG no namespace do RTPengine.", func(ctx context.Context) (string, any, string) {
		if err := media.Ping(ctx); err != nil {
			return "UNKNOWN", nil, "Ping NG local sem pong verificável; conferir namespace e amostra funcional"
		}
		return "PASS", "pong", "Resposta ao ping NG"
	})
	report.check(ctx, "rtpengine-media-runtime", "RTPengine", "mídia", "Consultar media status e conferir a ocupação dos pools e os contadores da engine.", func(ctx context.Context) (string, any, string) {
		stats, runtime := sampleMedia(ctx)
		return assessMediaRuntime(stats, runtime)
	})
	report.check(ctx, "postgresql-ready", "PostgreSQL", "funcional", "Verificar o cluster, o socket e o estado do PostgreSQL.", func(ctx context.Context) (string, any, string) {
		_, err := localCommand(ctx, 4096, "/usr/bin/pg_isready", "-q", "-h", "/var/run/postgresql", "-p", "5432", "-t", "1")
		if err == nil {
			return "PASS", "accepting_connections", "PostgreSQL aceita conexões no socket convencional"
		}
		var exit *exec.ExitError
		if errors.As(err, &exit) && exit.ExitCode() == 1 {
			return "FAIL", "rejecting_connections", "PostgreSQL rejeita conexões no socket convencional"
		}
		return "UNKNOWN", nil, "Prontidão do PostgreSQL não confirmada no socket convencional"
	})
	report.check(ctx, "management-api-http", "Management API", "funcional", "Conferir o listener local e a proteção da rota de estado.", func(ctx context.Context) (string, any, string) {
		return probeManagementHTTP(ctx, managementAPI+"system/status")
	})
	report.check(ctx, "interfaces", "Linux", "rede", "Verificar o namespace e as interfaces.", func(context.Context) (string, any, string) {
		inventory, err := network.CollectInterfaces()
		if err != nil {
			return "UNKNOWN", nil, "Inventário indisponível"
		}
		return "PASS", len(inventory.Interfaces), "Interfaces enumeradas"
	})
	report.check(ctx, "listeners", "Linux", "rede", "Consultar network check no namespace apropriado.", func(ctx context.Context) (string, any, string) {
		items, err := observeListeners(ctx)
		if err != nil {
			return "UNKNOWN", nil, "Listeners indisponíveis"
		}
		if len(items) == 0 {
			return "WARN", items, "Nenhum listener observado nas portas convencionais"
		}
		return "PASS", items, "Listeners convencionais observados"
	})
	report.check(ctx, "dns", "Linux", "rede", "Verificar a política local de resolução.", func(context.Context) (string, any, string) {
		addresses, err := dnsServers()
		if err != nil {
			return "UNKNOWN", nil, "Configuração local de DNS indisponível"
		}
		if len(addresses) == 0 {
			return "WARN", 0, "Nenhum nameserver explícito"
		}
		return "PASS", len(addresses), "Nameservers configurados no resolvedor local"
	})
	report.check(ctx, "compiler", "Compilador", "configuração", "Verificar os componentes instalados pelo pacote de configuração.", func(context.Context) (string, any, string) {
		path := "/opt/luminor/sbc/lib/opensips/compile-trunks.py"
		python, pyErr := os.Stat("/usr/bin/python3")
		compiler, compileErr := os.Stat(path)
		if pyErr != nil || compileErr != nil || !compiler.Mode().IsRegular() || python.Mode().Perm()&0111 == 0 {
			return "UNKNOWN", nil, "Compilador ou Python indisponível no caminho do pacote"
		}
		return "PASS", "regular_file", "Compilador instalado e interpretador acessível"
	})
	report.check(ctx, "kernel-rtpengine", "RTPengine", "mídia", "Correlacionar módulo, regras do kernel e fluxos da engine.", func(context.Context) (string, any, string) {
		if dir, err := os.Stat("/sys/module/xt_RTPENGINE"); err == nil && dir.IsDir() {
			return "PASS", "module_present", "Módulo observado; encaminhamento por fluxo não verificado"
		}
		return "UNKNOWN", nil, "Fast Path não confirmado"
	})
	for _, file := range configFiles()[:2] {
		report.check(ctx, filepath.Base(file.Path), "Configuração", "configuração", "Verificar caminho, proprietário e modo da configuração ativa.", func(context.Context) (string, any, string) {
			switch file.State {
			case "mode_observed":
				return "PASS", file, "Arquivo regular com modo observado"
			case "absent", "broad_permissions", "non_regular":
				return "FAIL", file, "Presença ou modo incompatível"
			default:
				return "UNKNOWN", nil, "Metadados indisponíveis"
			}
		})
	}
	diagnoseLinkRoutes(ctx, report)
}

func operationsCommand(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) (int, bool) {
	if len(args) == 0 {
		return 0, false
	}
	switch args[0] {
	case "upgrade":
		return upgradeCommand(ctx, args[1:], out, errOut, asJSON), true
	case "restore":
		return restoreCommand(ctx, args[1:], out, errOut, asJSON), true
	case "backup":
		return dependencyCommand(ctx, args[0], "Operação de produção indisponível: falta interface homologada de "+args[0], args[1:], out, errOut, asJSON), true
	}
	if len(args) < 2 {
		return 0, false
	}
	switch strings.Join(args[:2], " ") {
	case "network check":
		return command(ctx, "network check", "[--revision ID --token-file ARQUIVO] [--media-config ARQUIVO] (inventário no namespace local)", args[2:], out, errOut, asJSON, func(flags *flag.FlagSet) action {
			revision := flags.Int64("revision", 0, "comparar com os sockets de uma revisão via config:read")
			mediaConfig := flags.String("media-config", "", "arquivo RTPengine para conferir endereços de mídia declarados")
			tokenPath := flags.String("token-file", os.Getenv("LUMINOR_TOKEN_FILE"), "arquivo do token administrativo")
			return func(ctx context.Context, w io.Writer, jsonOutput bool) error {
				var selected bool
				flags.Visit(func(option *flag.Flag) {
					if option.Name == "revision" {
						selected = true
					}
				})
				if selected && *revision <= 0 {
					return usageError("--revision exige ID positivo")
				}
				var revisionErr error
				var expected *revisionNetwork
				if *revision > 0 {
					probe, stop := context.WithTimeout(ctx, time.Second)
					expected, revisionErr = readNetworkRevision(probe, *revision, *tokenPath)
					stop()
				}
				var sockets []revisionSocket
				if expected != nil {
					sockets = expected.Sockets
				}
				report := networkCheck(ctx, *revision > 0, sockets)
				if *mediaConfig != "" {
					declaration, err := readMediaDeclarations(*mediaConfig)
					if err != nil {
						report.Errors = append(report.Errors, "media_config")
					} else {
						declaration.compare(report.Interfaces, report.MediaBindings)
						report.MediaDeclarations = declaration
					}
				}
				if expected != nil {
					expected.Sockets = compareRevisionSockets(sockets, report.Interfaces, report.Listeners)
					report.Revision = expected
				}
				if revisionErr != nil {
					report.Errors = append(report.Errors, "expected_revision")
				}
				if !jsonOutput {
					fmt.Fprintln(w, "Rede local · inventário de interfaces e listeners consultados")
				}
				if err := emit(w, report); err != nil {
					return err
				}
				if revisionErr != nil {
					return revisionErr
				}
				if len(report.Errors) > 0 {
					return errors.New("inventário de rede parcial")
				}
				if report.Revision != nil {
					for _, item := range report.Revision.Sockets {
						if item.Local == nil || !*item.Local || item.Binding != "exact" {
							return errors.New("endereços ou sockets da revisão sem correspondência exata")
						}
					}
				}
				return nil
			}
		}), true
	case "security status":
		return command(ctx, "security status", "[--certificate ARQUIVO_PEM_PÚBLICO] [--token-file ARQUIVO] [--roles-token-file ARQUIVO] [--tls-target IP:PORTA --tls-name NOME --tls-ca PEM [--tls-client-pem PEM]] (nftables sujeito às permissões do usuário)", args[2:], out, errOut, asJSON, func(flags *flag.FlagSet) action {
			cert := flags.String("certificate", "", "certificado público para verificar datas")
			tokenFile := flags.String("token-file", "", "sessão config:read para conferir a política da revisão aplicada")
			rolesTokenFile := flags.String("roles-token-file", "", "sessão users:manage para consultar o catálogo de papéis")
			var tlsProbe localTLSOptions
			flags.StringVar(&tlsProbe.target, "tls-target", "", "IP literal e porta de um listener local")
			flags.StringVar(&tlsProbe.name, "tls-name", "", "identidade do servidor TLS a verificar")
			flags.StringVar(&tlsProbe.ca, "tls-ca", "", "arquivo PEM de autoridades confiáveis")
			flags.StringVar(&tlsProbe.clientPEM, "tls-client-pem", "", "arquivo PEM protegido com certificado e chave do cliente")
			return func(ctx context.Context, w io.Writer, jsonOutput bool) error {
				if tlsProbe.enabled() {
					if _, err := tlsProbe.endpoint(); err != nil {
						return err
					}
				}
				report, err := securityStatus(ctx, *cert, *tokenFile, *rolesTokenFile, tlsProbe)
				if !jsonOutput {
					fmt.Fprintln(w, "Segurança · controles observados")
				}
				if writeErr := emit(w, report); writeErr != nil {
					return writeErr
				}
				return err
			}
		}), true
	}
	return 0, false
}
