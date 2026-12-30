// Package routingtrace represents observations emitted by the live B2BUA.
package routingtrace

import (
	"regexp"
)

const AttemptKind = "routing.attempted"

// Attempt contains routing policy and the next hop observed when the B2BUA
// emitted an egress INVITE. MediaEngine describes the requested set.
type Attempt struct {
	Number         uint32      `json:"attempt"`
	ObservedUS     int64       `json:"observed_us"`
	Ingress        string      `json:"ingress"`
	Route          string      `json:"route"`
	Group          string      `json:"group,omitempty"`
	Strategy       string      `json:"strategy"`
	Host           string      `json:"next_hop_host"`
	Port           uint16      `json:"next_hop_port,omitempty"`
	Profile        string      `json:"media_profile,omitempty"`
	MediaEngine    string      `json:"requested_media_engine,omitempty"`
	MediaRelayMode string      `json:"media_relay_mode,omitempty"`
	RetryCode      uint16      `json:"retry_sip_code,omitempty"`
	EgressTrunk    string      `json:"egress_trunk,omitempty"`
	ProfileSHA256  string      `json:"profile_sha256,omitempty"`
	Evaluation     *Evaluation `json:"evaluation,omitempty"`
}

var (
	identifier    = regexp.MustCompile(`^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$`)
	host          = regexp.MustCompile(`^[A-Za-z0-9:][A-Za-z0-9_.:-]{0,127}$`)
	profileDigest = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

func (a Attempt) Valid() bool {
	if a.Number == 0 || a.ObservedUS <= 0 || !identifier.MatchString(a.Ingress) ||
		!identifier.MatchString(a.Route) || !host.MatchString(a.Host) ||
		(a.Group != "" && !identifier.MatchString(a.Group)) || (a.Profile != "" && !identifier.MatchString(a.Profile)) ||
		(a.RetryCode != 0 && (a.Number == 1 || a.RetryCode < 300 || a.RetryCode > 699)) {
		return false
	}
	if (a.ProfileSHA256 != "" && !profileDigest.MatchString(a.ProfileSHA256)) ||
		(a.EgressTrunk != "" && (a.ProfileSHA256 == "" || !identifier.MatchString(a.EgressTrunk))) {
		return false
	}
	if a.Evaluation != nil && (a.Number != 1 || a.EgressTrunk == "" || !a.Evaluation.valid(a)) {
		return false
	}
	if a.MediaRelayMode != "" && a.MediaRelayMode != "standard" && a.MediaRelayMode != "w2" {
		return false
	}
	switch a.Strategy {
	case "direct":
		if a.Group != "" {
			return false
		}
	case "least_cost", "weighted", "priority":
		if a.Group == "" {
			return false
		}
	default:
		return false
	}
	return a.MediaEngine == "" || a.MediaEngine == "standard" || a.MediaEngine == "luminor_optimized"
}
