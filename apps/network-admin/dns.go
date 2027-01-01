package main

import (
	"bytes"
	"crypto/rand"
	"errors"
	"fmt"
	"io"
	"net/netip"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"github.com/rafaelvalquer/Luminor_SBC/internal/networkconfig"
)

const maxResolverFileSize = 16 << 10

type dnsSystem struct {
	path         string
	nssPath      string
	resolvedPath string
	directory    string
	owner        uint32
}

func machineDNS() dnsSystem {
	return dnsSystem{
		path:         "/etc/resolv.conf",
		nssPath:      "/etc/nsswitch.conf",
		resolvedPath: "/run/systemd/resolve/resolv.conf",
		directory:    "/var/lib/luminor-network-resolver",
	}
}

func manualDNS(config *networkconfig.DNSConfiguration) bool {
	return config != nil && config.Mode == networkconfig.DNSManual
}

func sameDNS(left, right *networkconfig.DNSConfiguration) bool {
	if left == nil || right == nil {
		return left == right
	}
	return left.Mode == right.Mode && slices.Equal(left.Servers, right.Servers)
}

func boundedResolverFile(file *os.File) ([]byte, error) {
	content, err := io.ReadAll(io.LimitReader(file, maxResolverFileSize+1))
	if err != nil {
		return nil, err
	}
	if len(content) > maxResolverFileSize || bytes.IndexByte(content, 0) >= 0 {
		return nil, errors.New("Arquivo de DNS inválido ou acima do tamanho suportado.")
	}
	return content, nil
}

func readResolverPath(path string) ([]byte, error) {
	info, err := os.Stat(path)
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() {
		return nil, errors.New("A origem do DNS não é um arquivo regular.")
	}
	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	return boundedResolverFile(file)
}

func resolverFields(line string) []string {
	line, _, _ = strings.Cut(line, "#")
	line, _, _ = strings.Cut(line, ";")
	return strings.Fields(line)
}

func resolverServers(content []byte) []string {
	servers := []string{}
	for _, line := range strings.Split(string(content), "\n") {
		fields := resolverFields(line)
		if len(fields) != 2 || fields[0] != "nameserver" {
			continue
		}
		ip, err := netip.ParseAddr(fields[1])
		if err == nil && !ip.IsUnspecified() && !ip.IsMulticast() && ip != netip.MustParseAddr("255.255.255.255") {
			servers = append(servers, ip.String())
		}
	}
	return servers
}

func libcDNS(content []byte) bool {
	for _, line := range strings.Split(string(content), "\n") {
		key, value, ok := strings.Cut(line, ":")
		if !ok || strings.TrimSpace(key) != "hosts" {
			continue
		}
		fields := resolverFields(value)
		// Additional modules can perform resolution independently of resolv.conf.
		return slices.Equal(fields, []string{"files", "dns"}) || slices.Equal(fields, []string{"dns", "files"}) ||
			slices.Equal(fields, []string{"dns"})
	}
	return false
}

func renderManualDNS(original []byte, servers []string) []byte {
	var manual strings.Builder
	manual.WriteString("# Servidores DNS gerenciados pelo Luminor SBC\n")
	for _, server := range servers {
		fmt.Fprintf(&manual, "nameserver %s\n", server)
	}
	for _, line := range strings.Split(string(original), "\n") {
		fields := resolverFields(line)
		if len(fields) == 0 {
			continue
		}
		switch fields[0] {
		case "search", "domain", "sortlist":
			manual.WriteString(line)
			manual.WriteByte('\n')
		case "options":
			options := slices.DeleteFunc(fields[1:], func(option string) bool { return option == "rotate" || option == "no-reload" })
			if len(options) != 0 {
				fmt.Fprintf(&manual, "options %s\n", strings.Join(options, " "))
			}
		}
	}
	return []byte(manual.String())
}

func (dns dnsSystem) status(ready bool) networkconfig.DNSStatus {
	servers := []string{}
	if content, err := readResolverPath(dns.path); err == nil {
		servers = resolverServers(content)
		// With the systemd stub, show the upstream inventory instead of its loopback listener.
		if slices.Equal(servers, []string{"127.0.0.53"}) {
			if upstream, err := readResolverPath(dns.resolvedPath); err == nil {
				servers = resolverServers(upstream)
			}
		}
	}
	state := networkconfig.DNSStatus{Servers: servers}
	if !ready {
		state.Reason = "O executor de rede não está disponível para alterar o DNS."
		return state
	}
	root, err := dns.openQualified()
	if err != nil {
		state.Reason = err.Error()
		return state
	}
	defer root.Close()
	if _, _, err := currentDNS(root, dns.owner); err != nil {
		state.Reason = err.Error()
		return state
	}
	state.Writable = true
	return state
}

const automaticResolver = "automatic.conf"
const currentResolver = "resolv.conf"

func (dns dnsSystem) openQualified() (*os.Root, error) {
	link, err := os.Readlink(dns.path)
	if err != nil || link != filepath.Join(dns.directory, currentResolver) {
		return nil, errors.New("A configuração de DNS ainda não foi qualificada neste nó.")
	}
	nss, err := readResolverPath(dns.nssPath)
	if err != nil || !libcDNS(nss) {
		return nil, errors.New("O resolvedor deste nó não usa exclusivamente o arquivo local para consultas DNS.")
	}
	dir, err := os.Lstat(dns.directory)
	if err != nil || !dir.IsDir() || !resolverOwner(dir, dns.owner) || dir.Mode().Perm() != 0755 {
		return nil, errors.New("O diretório do resolvedor gerenciado não é confiável.")
	}
	if err := resolverWritable(dns.directory); err != nil {
		return nil, errors.New("O executor não tem permissão para editar a configuração de DNS.")
	}
	root, err := os.OpenRoot(dns.directory)
	if err != nil {
		return nil, err
	}
	source, err := readDNSOwned(root, automaticResolver, dns.owner)
	if err != nil {
		_ = root.Close()
		return nil, fmt.Errorf("A fonte de DNS automático não está disponível: %w", err)
	}
	if len(resolverServers(source)) == 0 {
		_ = root.Close()
		return nil, errors.New("Nenhum servidor DNS válido foi fornecido pelo modo automático.")
	}
	return root, nil
}

func readDNSOwned(root *os.Root, name string, owner uint32) ([]byte, error) {
	info, err := root.Lstat(name)
	if err != nil || !info.Mode().IsRegular() || !resolverOwner(info, owner) ||
		info.Mode().Perm()&0022 != 0 || info.Mode().Perm()&0044 != 0044 {
		return nil, errors.New("Arquivo de DNS ausente ou com propriedade ou permissões incompatíveis.")
	}
	file, err := root.Open(name)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	opened, err := file.Stat()
	if err != nil || !os.SameFile(info, opened) {
		return nil, errors.New("O arquivo de DNS mudou durante a verificação.")
	}
	return boundedResolverFile(file)
}

func currentDNS(root *os.Root, owner uint32) (bool, []string, error) {
	info, err := root.Lstat(currentResolver)
	if err != nil {
		return false, nil, err
	}
	if info.Mode()&os.ModeSymlink != 0 {
		target, err := root.Readlink(currentResolver)
		if err != nil || target != automaticResolver {
			return false, nil, errors.New("Destino externo na configuração de DNS automática.")
		}
		data, err := readDNSOwned(root, automaticResolver, owner)
		return false, resolverServers(data), err
	}
	data, err := readDNSOwned(root, currentResolver, owner)
	return true, resolverServers(data), err
}

func (dns dnsSystem) prepare(target, prior *networkconfig.DNSConfiguration) error {
	if sameDNS(target, prior) {
		return nil
	}
	root, err := dns.openQualified()
	if err != nil {
		return err
	}
	defer root.Close()
	manual, _, err := currentDNS(root, dns.owner)
	if err == nil && !manualDNS(prior) && !manualDNS(target) && manual {
		return errors.New("O DNS observado está manual e diverge do perfil anterior.")
	}
	return err
}

func dnsMatches(manual bool, servers []string, config *networkconfig.DNSConfiguration) bool {
	if manual != manualDNS(config) {
		return false
	}
	return !manual || slices.Equal(servers, config.Servers)
}

func (dns dnsSystem) verify(config, other *networkconfig.DNSConfiguration) error {
	if !manualDNS(config) && !manualDNS(other) {
		return nil
	}
	return dns.verifyMode(config)
}

func (dns dnsSystem) verifyMode(config *networkconfig.DNSConfiguration) error {
	root, err := dns.openQualified()
	if err != nil {
		return err
	}
	defer root.Close()
	manual, servers, err := currentDNS(root, dns.owner)
	if err != nil {
		return err
	}
	if !dnsMatches(manual, servers, config) {
		return errors.New("O resolvedor ativo diverge da configuração de DNS esperada.")
	}
	return nil
}

func (dns dnsSystem) reconcile(config, other *networkconfig.DNSConfiguration) error {
	if !manualDNS(config) && !manualDNS(other) {
		return nil
	}
	return dns.reconcileMode(config)
}

func (dns dnsSystem) recover(config *networkconfig.DNSConfiguration) error {
	if config == nil {
		return nil
	}
	if !manualDNS(config) {
		// While automatic, keep unrelated network operations available if the
		// automatic DNS provider stops publishing or the administrator changes it.
		root, err := dns.openQualified()
		if err != nil {
			return nil
		}
		_ = root.Close()
	}
	return dns.reconcileMode(config)
}

func (dns dnsSystem) reconcileMode(config *networkconfig.DNSConfiguration) error {
	root, err := dns.openQualified()
	if err != nil {
		return err
	}
	defer root.Close()
	manual, servers, err := currentDNS(root, dns.owner)
	if err != nil {
		return err
	}
	if dnsMatches(manual, servers, config) {
		return nil
	}
	var entropy [16]byte
	if _, err := rand.Read(entropy[:]); err != nil {
		return err
	}
	temporary := fmt.Sprintf(".resolver-%x", entropy)
	// Both profiles are replaced atomically under the same trusted directory.
	// The externally published automatic file is never written by this executor.
	defer root.Remove(temporary)
	if manualDNS(config) {
		baseline, err := readDNSOwned(root, automaticResolver, dns.owner)
		if err != nil {
			return err
		}
		if err := writeManualResolver(root, temporary, renderManualDNS(baseline, config.Servers)); err != nil {
			return err
		}
	} else if err := root.Symlink(automaticResolver, temporary); err != nil {
		return err
	}
	if err := root.Rename(temporary, currentResolver); err != nil {
		return err
	}
	dir, err := root.Open(".")
	if err != nil {
		return err
	}
	defer dir.Close()
	if err := dir.Sync(); err != nil {
		return err
	}
	return dns.verifyMode(config)
}

func writeManualResolver(root *os.Root, name string, content []byte) error {
	if len(content) > maxResolverFileSize {
		return errors.New("Configuração DNS manual acima do tamanho suportado.")
	}
	file, err := root.OpenFile(name, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	if _, err = file.Write(content); err == nil {
		err = file.Chmod(0644)
	}
	if err == nil {
		err = file.Sync()
	}
	if closeErr := file.Close(); err == nil {
		err = closeErr
	}
	return err
}
