// Package mediatrace describes immutable measurements from a media attempt.
package mediatrace

import "regexp"

const AttemptKind = "media.finalized"

// Counters represent received traffic on one stream at the media relay.
type Counters struct {
	Packets int64 `json:"packets"`
	Bytes   int64 `json:"bytes"`
	Errors  int64 `json:"errors"`
}

// Direction describes traffic received from one call leg. A nil stream has
// no observed counters. A present stream may have measured zero traffic.
type Direction struct {
	RTP  *Counters `json:"rtp,omitempty"`
	RTCP *Counters `json:"rtcp,omitempty"`
}

// Attempt retains the final measurement attached to one egress attempt.
type Attempt struct {
	Number          uint32    `json:"attempt"`
	ObservedUS      int64     `json:"observed_us"`
	NGSessionSHA256 string    `json:"ng_session_sha256"`
	Branch          string    `json:"ng_branch,omitempty"`
	Ingress         Direction `json:"ingress"`
	Egress          Direction `json:"egress"`
}

var (
	digest = regexp.MustCompile(`^[0-9a-f]{64}$`)
	branch = regexp.MustCompile(`^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$`)
)

func (a Attempt) Valid() bool {
	if a.Number == 0 || a.ObservedUS <= 0 || a.ObservedUS > 253402300799999999 ||
		!digest.MatchString(a.NGSessionSHA256) || (a.Branch != "" && !branch.MatchString(a.Branch)) {
		return false
	}
	observed := false
	for _, stream := range []*Counters{a.Ingress.RTP, a.Ingress.RTCP, a.Egress.RTP, a.Egress.RTCP} {
		if stream == nil {
			continue
		}
		if stream.Packets < 0 || stream.Bytes < 0 || stream.Errors < 0 {
			return false
		}
		observed = true
	}
	return observed
}
