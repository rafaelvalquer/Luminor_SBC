package main

import (
	"context"
	"errors"
	"regexp"
	"strconv"
	"strings"
	"time"
)

type limitRange struct {
	Count int   `json:"count"`
	Min   int64 `json:"min"`
	Max   int64 `json:"max"`
}

func (r *limitRange) add(value int64) {
	if r.Count == 0 || value < r.Min {
		r.Min = value
	}
	if value > r.Max {
		r.Max = value
	}
	r.Count++
}

type securityDeclarations struct {
	IngressSourceRules    int                   `json:"ingress_source_rules"`
	UnmatchedSourceDenied bool                  `json:"unmatched_source_denied"`
	DigestSHA256Rules     int                   `json:"digest_sha256_rules"`
	CallRateLimits        map[string]limitRange `json:"call_rate_limits_caps"`
	SessionQuotas         limitRange            `json:"session_quotas"`
	SessionPolicies       int                   `json:"session_policies"`
}

type activeSecurityPolicy struct {
	IntegrityStatus    string                `json:"integrity_status"`
	Generation         any                   `json:"generation"`
	Declarations       *securityDeclarations `json:"declarations,omitempty"`
	DeclarationsStatus string                `json:"declarations_status,omitempty"`
	TLSStatus          string                `json:"tls_certificate_status,omitempty"`
	TLSCertificates    any                   `json:"tls_certificates,omitempty"`
}

func observeActiveSecurityPolicy(ctx context.Context, tokenFile string) (*activeSecurityPolicy, error) {
	probe, cancel := context.WithTimeout(ctx, 600*time.Millisecond)
	defer cancel()
	var inspection configInspection
	status, generation, reason := probeActiveConfig(probe, tokenFile, &inspection)
	result := &activeSecurityPolicy{IntegrityStatus: status, Generation: generation}
	if status != "PASS" {
		if status == "SKIPPED" {
			return result, nil
		}
		return result, errors.New(reason)
	}
	result.Declarations = compiledSecurityDeclarations(string(inspection.artifact))
	result.TLSStatus, result.TLSCertificates, _ = assessConfiguredCertificates(probe, inspection.artifact, time.Now())
	if result.Declarations == nil {
		result.DeclarationsStatus = "UNKNOWN"
		return result, errors.New("Artefato conferido sem formato de política de ingresso reconhecido")
	}
	result.DeclarationsStatus = "PASS"
	if result.TLSStatus == "FAIL" || result.TLSStatus == "UNKNOWN" {
		return result, errors.New("Certificados TLS da revisão aplicada com alerta ou verificação indisponível")
	}
	return result, nil
}

var (
	ingressSource   = regexp.MustCompile(`^if \(\$si == "[^"]+" && \$socket_in\(proto\) == "(UDP|TCP|TLS)"( && \$sp == [0-9]+)?\) \{$`)
	digestRule      = regexp.MustCompile(`^proxy_challenge\("[^"]+", "auth", "SHA-256"\);$`)
	capsRule        = regexp.MustCompile(`!rl_check\("luminor_(ingress_[A-Za-z0-9_-]+|direction_[A-Za-z0-9_-]+|global_ingress)", ([0-9]+), "SBT"\)\) \{$`)
	routeGroupLimit = regexp.MustCompile(`^\$var\(route_group_max_caps\) = ([1-9][0-9]*);$`)
	routeGroupPipe  = regexp.MustCompile(`^\$var\(route_group_pipe\) = "luminor_route_group_([A-Za-z0-9_-]+)";$`)
	quotaPairs      = regexp.MustCompile(`^if \(!b2b_reserve_session\(([0-9]+, [0-9]+(?:, [0-9]+, [0-9]+)*)\)\) \{$`)
	quotaVector     = regexp.MustCompile(`^if \(!b2b_reserve_session_vector\("([0-9]+:[0-9]+(?:,[0-9]+:[0-9]+)*)"\)\) \{$`)
)

// Project the compiler's canonical directives without returning any configured identifiers or paths.
func compiledSecurityDeclarations(artifact string) *securityDeclarations {
	report := &securityDeclarations{CallRateLimits: make(map[string]limitRange)}
	groupCheck := false
	groups := make(map[string]int64)
	var pendingGroupLimit int64
	_, ingress, found := strings.Cut(artifact, "# BEGIN ingress policy\n")
	ingress, _, complete := strings.Cut(ingress, "# END ingress policy")
	if found && complete {
		for line := range strings.SplitSeq(ingress, "\n") {
			if ingressSource.MatchString(strings.TrimSpace(line)) {
				report.IngressSourceRules++
			}
		}
		sourceCheck := strings.NewReplacer(" ", "", "\t", "").Replace(ingress)
		report.UnmatchedSourceDenied = strings.Contains(sourceCheck, "if($var(ingress_trunk)==\"\"){\nsend_reply(403,\"Forbidden\");\nexit;\n}")
	}
	if !report.UnmatchedSourceDenied || report.IngressSourceRules == 0 {
		return nil
	}
	for line := range strings.SplitSeq(artifact, "\n") {
		line = strings.TrimSpace(line)
		if pendingGroupLimit != 0 {
			if match := routeGroupPipe.FindStringSubmatch(line); match != nil {
				if existing := groups[match[1]]; existing != 0 && existing != pendingGroupLimit {
					return nil
				}
				groups[match[1]] = pendingGroupLimit
			}
			pendingGroupLimit = 0
		}
		switch {
		case digestRule.MatchString(line):
			report.DigestSHA256Rules++
		case strings.Contains(line, "!rl_check("):
			if strings.Contains(line, `rl_check($var(route_group_pipe), $var(route_group_max_caps), "SBT")`) {
				groupCheck = true
			}
			if match := capsRule.FindStringSubmatch(line); match != nil {
				scope, _, _ := strings.Cut(match[1], "_")
				addCallRate(report.CallRateLimits, scope, match[2])
			}
		case strings.HasPrefix(line, "$var(route_group_max_caps) ="):
			if match := routeGroupLimit.FindStringSubmatch(line); match != nil {
				if value, err := strconv.ParseInt(match[1], 10, 32); err == nil {
					pendingGroupLimit = value
				}
			}
		case strings.HasPrefix(line, "if (!b2b_reserve_session"):
			match := quotaPairs.FindStringSubmatch(line)
			if match == nil {
				match = quotaVector.FindStringSubmatch(line)
			}
			if match != nil {
				report.SessionPolicies++
				limits := strings.FieldsFunc(match[1], func(r rune) bool { return r == ',' || r == ':' || r == ' ' })
				for i := 1; i < len(limits); i += 2 {
					if value, err := strconv.ParseInt(limits[i], 10, 32); err == nil && value > 0 {
						report.SessionQuotas.add(value)
					}
				}
			}
		}
	}
	if groupCheck && len(groups) != 0 {
		var groupLimits limitRange
		for _, limit := range groups {
			groupLimits.add(limit)
		}
		report.CallRateLimits["route_group"] = groupLimits
	}
	return report
}

func addCallRate(rates map[string]limitRange, scope, value string) {
	if n, err := strconv.ParseInt(value, 10, 32); err == nil && n > 0 {
		r := rates[scope]
		r.add(n)
		rates[scope] = r
	}
}
