package mediatrace

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/netip"
	"strconv"

	"github.com/rafaelvalquer/Luminor_SBC/internal/hepframe"
)

var ErrRTCPDatagram = errors.New("invalid RTPengine RTCP observation")

// RTCPObservation contains the numeric parts of a report received by the relay
// before any SSRC translation. It has no raw addresses, identifiers or SDES.
type RTCPObservation struct {
	ObservedUS            int64
	CaptureID             uint32
	SessionKey, SourceKey [32]byte
	DestinationKey        [32]byte
	ReporterSSRC          uint32
	Path                  *RTCPMonologuePath
	Sender                *RTCPSender
	Reports               []RTCPReport
}

// RTCPMonologuePath identifies one ordered parser pass within an NG incarnation.
// The monologue IDs are zero-based and local to that incarnation.
type RTCPMonologuePath struct {
	Generation  [16]byte
	Epoch       int64
	CreatedUS   int64
	Source      uint32
	Destination uint32
}

// RTCPObservationFacts is the numeric payload shared by the spool and API.
type RTCPObservationFacts struct {
	Sender  *RTCPSender  `json:"sender,omitempty"`
	Reports []RTCPReport `json:"reports"`
}

type RTCPSender struct {
	NTPSeconds   uint32 `json:"ntp_seconds"`
	NTPFraction  uint32 `json:"ntp_fraction"`
	RTPTimestamp uint32 `json:"rtp_timestamp"`
	Packets      uint32 `json:"packets"`
	Octets       uint32 `json:"octets"`
}

type RTCPReport struct {
	SourceSSRC             uint32 `json:"source_ssrc"`
	HighestSequence        uint32 `json:"highest_sequence"`
	JitterTicks            uint32 `json:"jitter_ticks"`
	LastSenderReport       uint32 `json:"last_sender_report"`
	DelaySinceSenderReport uint32 `json:"delay_since_sender_report"`
	CumulativeLoss         int32  `json:"cumulative_loss"`
	FractionLost           uint8  `json:"fraction_lost"`
}

// DecodeRTCPHEP accepts the pinned RTPengine HEP RTCP JSON dialect. A nil
// observation and nil error denotes SDES-only input. CaptureID identifies the
// configured producer, while authentication and attempt attribution are external.
func DecodeRTCPHEP(packet []byte, captureID uint32) (*RTCPObservation, error) {
	chunks, err := hepframe.Decode(packet)
	if err != nil || captureID == 0 || !bytes.Equal(chunks[2], []byte{17}) ||
		!bytes.Equal(chunks[11], []byte{5}) || len(chunks[12]) != 4 ||
		binary.BigEndian.Uint32(chunks[12]) != captureID || len(chunks[1]) != 1 ||
		len(chunks[7]) != 2 || len(chunks[8]) != 2 || len(chunks[9]) != 4 || len(chunks[10]) != 4 ||
		len(chunks[17]) == 0 || len(chunks[17]) > 512 {
		return nil, ErrRTCPDatagram
	}

	var source, destination []byte
	switch chunks[1][0] {
	case 2:
		source, destination = chunks[3], chunks[4]
		if len(source) != 4 || len(destination) != 4 || chunks[5] != nil || chunks[6] != nil {
			return nil, ErrRTCPDatagram
		}
	case 10:
		source, destination = chunks[5], chunks[6]
		if len(source) != 16 || len(destination) != 16 || chunks[3] != nil || chunks[4] != nil {
			return nil, ErrRTCPDatagram
		}
	default:
		return nil, ErrRTCPDatagram
	}
	srcIP, _ := netip.AddrFromSlice(source)
	dstIP, _ := netip.AddrFromSlice(destination)
	src := canonicalRTCPEndpoint(netip.AddrPortFrom(srcIP, binary.BigEndian.Uint16(chunks[7])))
	dst := canonicalRTCPEndpoint(netip.AddrPortFrom(dstIP, binary.BigEndian.Uint16(chunks[8])))
	seconds, micros := binary.BigEndian.Uint32(chunks[9]), binary.BigEndian.Uint32(chunks[10])
	if !validRTCPEndpoint(src) || !validRTCPEndpoint(dst) || seconds == 0 || micros >= 1_000_000 {
		return nil, ErrRTCPDatagram
	}

	fields, err := rtcpObject(chunks[15])
	if err != nil {
		return nil, err
	}
	var path *RTCPMonologuePath
	if raw := fields["luminor_path"]; raw != nil {
		path, err = decodeRTCPMonologuePath(raw)
		if err != nil {
			return nil, err
		}
	}
	kind, err := rtcpNumber(fields["type"], 8)
	if err != nil {
		if fields["type"] == nil && fields["ssrc"] == nil && fields["report_count"] == nil &&
			fields["report_blocks"] == nil && fields["sender_information"] == nil && fields["sdes_information"] != nil {
			return nil, nil
		}
		return nil, err
	}
	if kind != 200 && kind != 201 {
		return nil, ErrRTCPDatagram
	}
	reporter, err := rtcpNumber(fields["ssrc"], 32)
	if err != nil {
		return nil, err
	}
	count, err := rtcpNumber(fields["report_count"], 5)
	if err != nil {
		return nil, err
	}
	blocks := json.NewDecoder(bytes.NewReader(fields["report_blocks"]))
	first, err := blocks.Token()
	if err != nil || first != json.Delim('[') {
		return nil, ErrRTCPDatagram
	}

	session := sha256.Sum256(chunks[17])
	observation := &RTCPObservation{
		ObservedUS: int64(seconds)*1_000_000 + int64(micros), CaptureID: captureID, Path: path,
		SessionKey: session, ReporterSSRC: reporter,
		SourceKey:      rtcpEndpointKey(session, src),
		DestinationKey: rtcpEndpointKey(session, dst),
	}
	if kind == 200 {
		sender, err := rtcpNumbers(fields["sender_information"],
			"ntp_timestamp_sec", "ntp_timestamp_usec", "rtp_timestamp", "packets", "octets")
		if err != nil {
			return nil, err
		}
		observation.Sender = &RTCPSender{
			NTPSeconds: sender[0], NTPFraction: sender[1], RTPTimestamp: sender[2], Packets: sender[3], Octets: sender[4],
		}
	} else if fields["sender_information"] != nil {
		return nil, ErrRTCPDatagram
	}
	observation.Reports = make([]RTCPReport, 0, count)
	for blocks.More() {
		if len(observation.Reports) == int(count) {
			return nil, ErrRTCPDatagram
		}
		var block json.RawMessage
		if err := blocks.Decode(&block); err != nil {
			return nil, ErrRTCPDatagram
		}
		values, err := rtcpNumbers(block, "source_ssrc", "highest_seq_no", "ia_jitter", "lsr", "dlsr",
			"packets_lost", "fraction_lost")
		if err != nil || values[5] > 0xffffff || values[6] > 255 {
			return nil, ErrRTCPDatagram
		}
		observation.Reports = append(observation.Reports, RTCPReport{
			SourceSSRC: values[0], HighestSequence: values[1], JitterTicks: values[2], LastSenderReport: values[3],
			DelaySinceSenderReport: values[4], CumulativeLoss: int32(values[5]<<8) >> 8, FractionLost: uint8(values[6]),
		})
	}
	end, err := blocks.Token()
	if err != nil || end != json.Delim(']') || len(observation.Reports) != int(count) {
		return nil, ErrRTCPDatagram
	}
	return observation, nil
}

func decodeRTCPMonologuePath(raw json.RawMessage) (*RTCPMonologuePath, error) {
	fields, err := rtcpObject(raw)
	if err != nil {
		return nil, err
	}
	version, err := rtcpNumber(fields["version"], 8)
	if err != nil {
		return nil, err
	}
	var path RTCPMonologuePath
	switch version {
	case 1:
		if len(fields) != 5 {
			return nil, ErrRTCPDatagram
		}
	case 2, 3:
		expectedFields := 6
		if version == 3 {
			expectedFields = 7
			path.Epoch, err = strconv.ParseInt(string(fields["epoch"]), 10, 64)
			if err != nil || path.Epoch <= 0 {
				return nil, ErrRTCPDatagram
			}
		}
		var generation string
		if len(fields) != expectedFields || json.Unmarshal(fields["generation"], &generation) != nil || len(generation) != 32 {
			return nil, ErrRTCPDatagram
		}
		if _, err := hex.Decode(path.Generation[:], []byte(generation)); err != nil ||
			path.Generation == ([16]byte{}) || hex.EncodeToString(path.Generation[:]) != generation {
			return nil, ErrRTCPDatagram
		}
	default:
		return nil, ErrRTCPDatagram
	}
	names := [...]string{"created_sec", "created_usec", "source_monologue", "destination_monologue"}
	var values [len(names)]uint32
	for i, name := range names {
		values[i], err = rtcpNumber(fields[name], 32)
		if err != nil {
			return nil, err
		}
	}
	if values[0] == 0 || values[1] >= 1_000_000 {
		return nil, ErrRTCPDatagram
	}
	path.CreatedUS = int64(values[0])*1_000_000 + int64(values[1])
	path.Source, path.Destination = values[2], values[3]
	return &path, nil
}

func rtcpEndpointKey(session [32]byte, endpoint netip.AddrPort) [32]byte {
	return sha256.Sum256(append(session[:len(session):len(session)], endpoint.String()...))
}

func rtcpNumber(raw json.RawMessage, bits int) (uint32, error) {
	value, err := strconv.ParseUint(string(raw), 10, bits)
	if err != nil {
		return 0, ErrRTCPDatagram
	}
	return uint32(value), nil
}

func rtcpNumbers(raw json.RawMessage, names ...string) ([]uint32, error) {
	fields, err := rtcpObject(raw)
	if err != nil {
		return nil, err
	}
	numbers := make([]uint32, len(names))
	for index, name := range names {
		numbers[index], err = rtcpNumber(fields[name], 32)
		if err != nil {
			return nil, err
		}
	}
	return numbers, nil
}

func rtcpObject(raw []byte) (map[string]json.RawMessage, error) {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	token, err := decoder.Token()
	if err != nil || token != json.Delim('{') {
		return nil, ErrRTCPDatagram
	}
	fields := make(map[string]json.RawMessage)
	for decoder.More() {
		key, err := decoder.Token()
		if err != nil || len(fields) == 24 {
			return nil, ErrRTCPDatagram
		}
		name := key.(string) // An object key from encoding/json is always a string.
		if _, duplicate := fields[name]; duplicate {
			return nil, ErrRTCPDatagram
		}
		var value json.RawMessage
		if err := decoder.Decode(&value); err != nil {
			return nil, ErrRTCPDatagram
		}
		fields[name] = value
	}
	end, err := decoder.Token()
	if err != nil || end != json.Delim('}') {
		return nil, ErrRTCPDatagram
	}
	if _, err := decoder.Token(); err != io.EOF {
		return nil, ErrRTCPDatagram
	}
	return fields, nil
}
