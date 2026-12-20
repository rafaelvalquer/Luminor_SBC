package mediatrace

import (
	"errors"
	"net/netip"
)

var (
	ErrRTCPInterval  = errors.New("invalid RTCP attempt interval")
	ErrRTCPUnmatched = errors.New("RTCP observation has no verified attempt")
	ErrRTCPAmbiguous = errors.New("RTCP observation matches multiple verified attempts")
)

// RTCPLeg identifies which endpoint submitted a report before relay translation.
type RTCPLeg uint8

const (
	RTCPIngress RTCPLeg = iota + 1
	RTCPEgress
)

// ValidRTCPNode matches the node identifier used by native media facts.
func ValidRTCPNode(node string) bool {
	return branch.MatchString(node) && node[0] != '_'
}

type RTCPAttemptRef struct {
	Node        string
	Boot        [16]byte
	LogicalCall [32]byte
	Attempt     uint32
	Leg         RTCPLeg
}

// RTCPAttemptInterval is evidence of one ordered endpoint path during a
// verified media epoch. It stores digests instead of the raw endpoints.
type RTCPAttemptInterval struct {
	ref                    RTCPAttemptRef
	captureID              uint32
	session, source, relay [32]byte
	startUS, endUS         int64
}

// NewRTCPAttemptInterval converts an already verified path to a lookup entry.
// A source change requires a fresh interval supplied by the authority that
// observed the change. A terminal snapshot alone does not prove path history.
func NewRTCPAttemptInterval(ref RTCPAttemptRef, captureID uint32, session [32]byte,
	source, relay netip.AddrPort, startUS, endUS int64,
) (RTCPAttemptInterval, error) {
	source, relay = canonicalRTCPEndpoint(source), canonicalRTCPEndpoint(relay)
	if !ValidRTCPNode(ref.Node) ||
		ref.Attempt == 0 || (ref.Leg != RTCPIngress && ref.Leg != RTCPEgress) ||
		captureID == 0 || session == ([32]byte{}) || source == relay ||
		!validRTCPEndpoint(source) || !validRTCPEndpoint(relay) ||
		startUS <= 0 || endUS <= startUS || endUS > 253402300799999999 {
		return RTCPAttemptInterval{}, ErrRTCPInterval
	}
	return RTCPAttemptInterval{
		ref: ref, captureID: captureID, session: session,
		source: rtcpEndpointKey(session, source), relay: rtcpEndpointKey(session, relay),
		startUS: startUS, endUS: endUS,
	}, nil
}

// ResolveRTCPAttempt attributes the observation within a bounded candidate
// set supplied by the collector. An end timestamp belongs to the next epoch
// if one starts there. Duplicate evidence for the same binding is idempotent.
func ResolveRTCPAttempt(event RTCPObservation, candidates []RTCPAttemptInterval) (RTCPAttemptRef, error) {
	var match RTCPAttemptRef
	for _, interval := range candidates {
		if interval.captureID != event.CaptureID || interval.session != event.SessionKey ||
			interval.source != event.SourceKey || interval.relay != event.DestinationKey ||
			event.ObservedUS < interval.startUS || event.ObservedUS >= interval.endUS {
			continue
		}
		if match.Attempt != 0 && match != interval.ref {
			return RTCPAttemptRef{}, ErrRTCPAmbiguous
		}
		match = interval.ref
	}
	if match.Attempt == 0 {
		return RTCPAttemptRef{}, ErrRTCPUnmatched
	}
	return match, nil
}

func canonicalRTCPEndpoint(endpoint netip.AddrPort) netip.AddrPort {
	return netip.AddrPortFrom(endpoint.Addr().Unmap(), endpoint.Port())
}

func validRTCPEndpoint(endpoint netip.AddrPort) bool {
	return endpoint.IsValid() && endpoint.Port() != 0 && !endpoint.Addr().IsUnspecified() && endpoint.Addr().Zone() == ""
}
