package main

import (
	"context"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"fmt"
	"io"
	"net"
	"net/netip"
	"strings"
	"time"
)

type localTLSOptions struct {
	target, name, ca, clientPEM string
}

type localTLSReport struct {
	State        string             `json:"state"`
	Version      string             `json:"version,omitempty"`
	Cipher       string             `json:"cipher_suite,omitempty"`
	PeerSHA256   string             `json:"peer_sha256,omitempty"`
	PeerValidity *certificatePeriod `json:"peer_validity,omitempty"`
}

func (o localTLSOptions) enabled() bool {
	return o != (localTLSOptions{})
}

func (o localTLSOptions) endpoint() (netip.AddrPort, error) {
	address, err := netip.ParseAddrPort(o.target)
	name := strings.TrimSpace(o.name)
	if err != nil || address.Port() == 0 || address.Addr().Zone() != "" ||
		name == "" || name != o.name || len(name) > 253 || strings.ContainsAny(name, " \t\r\n\x00") || o.ca == "" {
		return netip.AddrPort{}, usageError("informe --tls-target com IP literal e porta, --tls-name e --tls-ca para conferir TLS")
	}
	return netip.AddrPortFrom(address.Addr().Unmap(), address.Port()), nil
}

func isLocalTLSAddress(target netip.Addr) bool {
	if target.IsLoopback() {
		return true
	}
	if !target.IsGlobalUnicast() {
		return false
	}
	addresses, err := net.InterfaceAddrs()
	if err != nil {
		return false
	}
	for _, item := range addresses {
		prefix, err := netip.ParsePrefix(item.String())
		if err == nil && prefix.Addr().Unmap() == target {
			return true
		}
	}
	return false
}

func readTLSProbePEM(path string, private bool) ([]byte, error) {
	const maximum = 64 << 10
	file, err := openProtected(path)
	if err != nil {
		return nil, errors.New("arquivo PEM inacessível")
	}
	defer file.Close()
	stat, err := file.Stat()
	if err != nil || !stat.Mode().IsRegular() || stat.Size() > maximum ||
		stat.Mode().Perm()&0022 != 0 ||
		private && stat.Mode().Perm() != 0600 && stat.Mode().Perm() != 0400 {
		return nil, errors.New("arquivo PEM fora da política de tipo, tamanho ou proteção")
	}
	data, err := io.ReadAll(io.LimitReader(file, maximum+1))
	if err != nil || len(data) > maximum {
		return nil, errors.New("leitura do arquivo PEM indisponível")
	}
	return data, nil
}

func observeLocalTLS(ctx context.Context, address netip.AddrPort, options localTLSOptions) (*localTLSReport, error) {
	report := &localTLSReport{State: "unavailable"}
	if !isLocalTLSAddress(address.Addr()) {
		report.State = "target_not_local"
		return report, errors.New("a consulta TLS exige um endereço de interface local")
	}
	ca, err := readTLSProbePEM(options.ca, false)
	roots := x509.NewCertPool()
	if err != nil || !roots.AppendCertsFromPEM(ca) {
		report.State = "invalid_ca"
		return report, errors.New("CA fornecida para a consulta TLS inválida ou indisponível")
	}
	config := &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots, ServerName: options.name}
	if options.clientPEM != "" {
		data, err := readTLSProbePEM(options.clientPEM, true)
		pair, pairErr := tls.X509KeyPair(data, data)
		clear(data)
		if err != nil || pairErr != nil {
			report.State = "invalid_client_identity"
			return report, errors.New("identidade de cliente TLS inválida ou indisponível")
		}
		config.Certificates = []tls.Certificate{pair}
	}

	probe, stop := context.WithTimeout(ctx, time.Second)
	defer stop()
	dialer := net.Dialer{LocalAddr: &net.TCPAddr{IP: net.IP(address.Addr().AsSlice())}}
	connection, err := dialer.DialContext(probe, "tcp", address.String())
	if err != nil {
		return report, errors.New("conexão TCP indisponível para a consulta TLS")
	}
	defer connection.Close()
	if !isLocalTLSAddress(address.Addr()) {
		report.State = "target_not_local"
		return report, errors.New("o endereço deixou de pertencer a uma interface local durante a consulta TLS")
	}
	client := tls.Client(connection, config)
	if err := client.HandshakeContext(probe); err != nil {
		report.State = "handshake_failed"
		return report, errors.New("negociação TLS ou validação do certificado indisponível")
	}
	state := client.ConnectionState()
	peer := state.PeerCertificates[0]
	report.State = "observed"
	report.Version = tls.VersionName(state.Version)
	report.Cipher = tls.CipherSuiteName(state.CipherSuite)
	report.PeerSHA256 = fmt.Sprintf("%x", sha256.Sum256(peer.Raw))
	report.PeerValidity = &certificatePeriod{peer.NotBefore, peer.NotAfter, "within_period"}
	return report, nil
}
