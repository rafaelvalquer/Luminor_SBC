package main

import (
	"context"
	"regexp"
	"slices"
	"strings"
	"time"
)

var (
	tlsServerDomain = regexp.MustCompile(`^modparam\("tls_mgm", "server_domain", "([A-Za-z0-9_]+)"\)$`)
	tlsCertificate  = regexp.MustCompile(`^modparam\("tls_mgm", "certificate", "\[([A-Za-z0-9_]+)\](/[A-Za-z0-9_/.-]+\.pem)"\)$`)
)

type configuredCertificate struct {
	Domain string             `json:"domain"`
	Period *certificatePeriod `json:"period"`
}

func assessConfiguredCertificates(ctx context.Context, artifact []byte, now time.Time) (string, any, string) {
	if ctx.Err() != nil {
		return "UNKNOWN", nil, "Verificação dos certificados TLS cancelada"
	}
	if len(artifact) == 0 {
		return "UNKNOWN", nil, "Revisão aplicada sem arquivo conferido"
	}

	// Match the exact declarations emitted by the Luminor compiler.
	const maxDomains = 16
	var domains []string
	certificates := make(map[string]string)
	hasTLS := false
	for line := range strings.SplitSeq(string(artifact), "\n") {
		line := strings.TrimSpace(line)
		switch {
		case strings.HasPrefix(line, "socket=tls:") || strings.HasPrefix(line, `loadmodule "proto_tls.so"`):
			hasTLS = true
		case strings.HasPrefix(line, `modparam("tls_mgm", "server_domain",`):
			match := tlsServerDomain.FindStringSubmatch(line)
			if match == nil || len(domains) == maxDomains || slices.Contains(domains, match[1]) {
				return "UNKNOWN", nil, "Domínios TLS fora do formato do compilador"
			}
			domains = append(domains, match[1])
		case strings.HasPrefix(line, `modparam("tls_mgm", "certificate",`):
			match := tlsCertificate.FindStringSubmatch(line)
			if match == nil || certificates[match[1]] != "" || len(certificates) == maxDomains {
				return "UNKNOWN", nil, "Declarações de certificados TLS inválidas ou ambíguas"
			}
			certificates[match[1]] = match[2]
		}
	}

	if !hasTLS && len(domains) == 0 && len(certificates) == 0 {
		return "SKIPPED", nil, "TLS ausente no artefato conferido"
	}
	if !hasTLS || len(domains) == 0 {
		return "UNKNOWN", nil, "Artefato sem domínio TLS de servidor no formato do compilador"
	}

	results := make([]configuredCertificate, 0, len(domains))
	var outsidePeriod, unavailable bool
	for _, domain := range domains {
		if ctx.Err() != nil {
			return "UNKNOWN", nil, "Verificação dos certificados TLS cancelada"
		}
		path := certificates[domain]
		var period *certificatePeriod
		if path != "" {
			period, _ = checkCertificate(path, now)
		}
		unavailable = unavailable || period == nil
		outsidePeriod = outsidePeriod || period != nil && period.State == "outside_period"
		results = append(results, configuredCertificate{Domain: domain, Period: period})
	}
	switch {
	case outsidePeriod:
		return "FAIL", results, "Certificado público declarado fora de seu período de validade"
	case unavailable:
		return "UNKNOWN", results, "Certificado público declarado indisponível ou inconsistente"
	default:
		return "PASS", results, "Períodos dos certificados públicos dos domínios TLS de servidor conferidos em disco"
	}
}
