// Package mediatrace describes immutable observations from a media attempt.
package mediatrace

import "regexp"

const AttemptKind = "media.finalized"

const OfferRefusalTranscodingQuota = "transcoding_quota"

// Counters represent received traffic on one stream at the media relay.
type Counters struct {
	Packets int64 `json:"packets"`
	Bytes   int64 `json:"bytes"`
	Errors  int64 `json:"errors"`
}

// RTCPQuality describes reports sent by one leg about the opposite RTP source.
// The relay aggregates accepted samples. A missing RTT is encoded by zero and
// omitted in JSON, while zero jitter and loss are valid measurements.
type RTCPQuality struct {
	ReporterSSRC        uint32 `json:"reporter_ssrc"`
	ReportedSourceSSRC  uint32 `json:"reported_source_ssrc"`
	Samples             uint32 `json:"samples"`
	JitterMS            uint32 `json:"jitter_ms"`
	ReportedLossPercent uint32 `json:"reported_loss_percent"`
	MOSTenths           uint32 `json:"mos_tenths"`
	RoundTripLegUS      uint32 `json:"round_trip_leg_us,omitempty"`
}

// Direction describes traffic received from one call leg. A nil stream has
// no observed counters. A present stream may have measured zero traffic.
type Direction struct {
	RTP                *Counters    `json:"rtp,omitempty"`
	RTCP               *Counters    `json:"rtcp,omitempty"`
	Quality            *RTCPQuality `json:"rtcp_quality,omitempty"`
	ReceivedAudioCodec string       `json:"received_audio_codec,omitempty"`
}

// Attempt retains the final observation attached to one egress attempt.
type Attempt struct {
	Number          uint32    `json:"attempt"`
	ObservedUS      int64     `json:"observed_us"`
	NGSessionSHA256 string    `json:"ng_session_sha256,omitempty"`
	Branch          string    `json:"ng_branch,omitempty"`
	Ingress         Direction `json:"ingress"`
	Egress          Direction `json:"egress"`
	OfferRefusal    string    `json:"offer_refusal,omitempty"`
}

var (
	digest     = regexp.MustCompile(`^[0-9a-f]{64}$`)
	branch     = regexp.MustCompile(`^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$`)
	audioCodec = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.+-]*/[1-9][0-9]*(/[1-9][0-9]*)?$`)
)

func (a Attempt) Valid() bool {
	if a.Number == 0 || a.ObservedUS <= 0 || a.ObservedUS > 253402300799999999 {
		return false
	}
	if a.OfferRefusal != "" {
		return a.OfferRefusal == OfferRefusalTranscodingQuota && a.NGSessionSHA256 == "" &&
			a.Branch == "" && a.Ingress == (Direction{}) && a.Egress == (Direction{})
	}
	if !digest.MatchString(a.NGSessionSHA256) || (a.Branch != "" && !branch.MatchString(a.Branch)) {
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
	ingress, egress := a.Ingress.Quality, a.Egress.Quality
	return observed && validReceivedAudioCodec(a.Ingress) && validReceivedAudioCodec(a.Egress) &&
		validQuality(a.Ingress, a.Egress) && validQuality(a.Egress, a.Ingress) &&
		(ingress == nil || egress == nil ||
			ingress.ReporterSSRC == egress.ReportedSourceSSRC && ingress.ReportedSourceSSRC == egress.ReporterSSRC)
}

func validReceivedAudioCodec(direction Direction) bool {
	codec := direction.ReceivedAudioCodec
	return codec == "" || (direction.RTP != nil && direction.RTP.Packets > 0 &&
		len(codec) <= 32 && audioCodec.MatchString(codec))
}

func validQuality(reporter, peer Direction) bool {
	q := reporter.Quality
	return q == nil || (peer.RTP != nil && peer.RTP.Packets > 0 &&
		reporter.RTCP != nil && reporter.RTCP.Packets > 0 &&
		q.ReporterSSRC != q.ReportedSourceSSRC && q.Samples > 0 &&
		int64(q.Samples) <= reporter.RTCP.Packets && q.ReportedLossPercent <= 100 &&
		q.MOSTenths >= 10 && q.MOSTenths <= 50 && q.RoundTripLegUS <= 10_000_000)
}
