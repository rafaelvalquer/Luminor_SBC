//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net"
	"net/netip"
	"os"
	"strconv"
	"syscall"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/hepframe"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

const (
	rtcpAccepted            = "RTCP/1 ACCEPTED\n"
	rtcpIgnored             = "RTCP/1 IGNORED\n"
	rtcpRejected            = "RTCP/1 REJECTED\n"
	rtcpRetry               = "RTCP/1 RETRY\n"
	rtcpConflict            = "RTCP/1 CONFLICT\n"
	maxRTCPAdmissionWindows = 32
	rtcpCaptureVersion      = 4
)

type rtcpAdmissionRequest struct {
	Version     uint8                   `json:"version"`
	Packet      []byte                  `json:"packet"`
	Intervals   *[]rtcpAdmissionWindow  `json:"intervals,omitempty"`
	Bindings    *[]rtcpAdmissionBinding `json:"bindings,omitempty"`
	CaptureNode string                  `json:"capture_node,omitempty"`
	CaptureID   uint32                  `json:"capture_id,omitempty"`
}

type rtcpAdmissionBinding struct {
	Session     string `json:"session"`
	Boot        string `json:"boot"`
	LogicalCall string `json:"logical_call"`
	Attempt     uint32 `json:"attempt"`
	NGBranch    string `json:"ng_branch"`
	Generation  string `json:"rtp_generation,omitempty"`
	Epoch       int64  `json:"rtp_epoch,omitempty"`
	CreatedUS   int64  `json:"created_us"`
	Ingress     uint32 `json:"ingress"`
	Egress      uint32 `json:"egress"`
	StartUS     int64  `json:"start_us"`
	EndUS       int64  `json:"end_us"`
}

type rtcpAdmissionWindow struct {
	Session     string `json:"session"`
	Boot        string `json:"boot"`
	LogicalCall string `json:"logical_call"`
	Attempt     uint32 `json:"attempt"`
	Leg         string `json:"leg"`
	Source      string `json:"source"`
	Relay       string `json:"relay"`
	StartUS     int64  `json:"start_us"`
	EndUS       int64  `json:"end_us"`
}

type rtcpObservationStore func(context.Context, mediatrace.RTCPObservation, []mediatrace.RTCPAttemptInterval) error

// ServeRTCPAdmission serves a private local adapter running as the same UID.
// The adapter supplies complete, verified bindings within the capture domain.
// Legacy HEP uses endpoint intervals. Native HEP requires monologue bindings.
func ServeRTCPAdmission(ctx context.Context, path, node string, captureID uint32, store rtcpObservationStore) error {
	return serveRTCPAdmission(ctx, path, node, captureID, store, false)
}

func serveRTCPAdmission(ctx context.Context, path, node string, captureID uint32, store rtcpObservationStore, requireW2 bool) error {
	if !mediatrace.ValidRTCPNode(node) || captureID == 0 || store == nil {
		return ErrInvalid
	}
	if err := checkPrivateSocketDirectory(path); err != nil {
		return err
	}
	listener, err := net.ListenUnix("unixpacket", &net.UnixAddr{Name: path, Net: "unixpacket"})
	if err != nil {
		return err
	}
	defer listener.Close()
	if err := os.Chmod(path, 0600); err != nil {
		return err
	}
	stop := context.AfterFunc(ctx, func() { _ = listener.Close() })
	defer stop()
	packet := make([]byte, maxEventBytes)
	defer clear(packet)
	uid := uint32(os.Geteuid())
	for ctx.Err() == nil {
		conn, err := listener.AcceptUnix()
		if err != nil {
			if ctx.Err() != nil {
				return nil
			}
			return err
		}
		serveRTCPPacket(ctx, conn, uid, node, captureID, packet, store, requireW2)
	}
	return nil
}

func serveRTCPPacket(ctx context.Context, conn *net.UnixConn, uid uint32, node string,
	captureID uint32, packet []byte, store rtcpObservationStore, requireW2 bool,
) {
	defer conn.Close()
	if err := requireLocalProducer(conn, uid); err != nil {
		return
	}
	deadline := time.Now().Add(admissionIOTimeout)
	ctx, cancel := context.WithDeadline(ctx, deadline)
	defer cancel()
	stop := context.AfterFunc(ctx, func() { _ = conn.Close() })
	defer stop()
	if err := conn.SetDeadline(deadline); err != nil {
		return
	}
	n, _, flags, _, err := conn.ReadMsgUnix(packet, nil)
	if err != nil {
		return
	}
	defer clear(packet[:n])
	reply := rtcpRejected
	if flags&(syscall.MSG_TRUNC|syscall.MSG_CTRUNC) == 0 {
		reply = admitRTCPPacket(ctx, packet[:n], node, captureID, store, requireW2)
	}
	// If this write is lost, the adapter can redeliver the original packet.
	_, _ = conn.Write([]byte(reply))
}

func rtcpCaptureReplyPrefix(node string, captureID uint32) string {
	return "RTCP/W2 " + node + " " + strconv.FormatUint(uint64(captureID), 10) + " "
}

func admitRTCPPacket(ctx context.Context, raw []byte, node string, captureID uint32, store rtcpObservationStore, requireW2 bool) (reply string) {
	var request rtcpAdmissionRequest
	err := json.Unmarshal(raw, &request)
	defer clear(request.Packet)
	if err != nil || len(request.Packet) > hepframe.MaxDatagram {
		return rtcpRejected
	}
	confirmed := request.Version == rtcpCaptureVersion
	if requireW2 != (request.Version == 3 || confirmed) ||
		(!confirmed && (request.CaptureNode != "" || request.CaptureID != 0)) ||
		(confirmed && (request.CaptureNode != node || request.CaptureID != captureID)) {
		return rtcpRejected
	}
	switch request.Version {
	case 1:
		if request.Intervals == nil || request.Bindings != nil || len(*request.Intervals) > maxRTCPAdmissionWindows {
			return rtcpRejected
		}
	case 2:
		if request.Intervals != nil || request.Bindings == nil || len(*request.Bindings) > maxRTCPAdmissionWindows/2 {
			return rtcpRejected
		}
	case 3, rtcpCaptureVersion:
		if request.Intervals != nil || request.Bindings != nil {
			return rtcpRejected
		}
	default:
		return rtcpRejected
	}
	canonical, err := json.Marshal(request)
	if err != nil {
		return rtcpRejected
	}
	defer clear(canonical)
	if !bytes.Equal(canonical, raw) {
		return rtcpRejected
	}
	if confirmed {
		defer func() { reply = rtcpCaptureReplyPrefix(node, captureID) + reply }()
	}
	observation, err := mediatrace.DecodeRTCPHEP(request.Packet, captureID)
	if err != nil {
		return rtcpRejected
	}
	if observation == nil {
		return rtcpIgnored
	}
	if (request.Version != 1) != (observation.Path != nil) || (requireW2 && observation.Path.Epoch <= 0) {
		return rtcpRejected
	}
	var intervals []mediatrace.RTCPAttemptInterval
	if request.Intervals != nil {
		intervals, err = rtcpEndpointIntervals(*request.Intervals, *observation, node)
	} else if request.Bindings != nil {
		intervals, err = rtcpMonologueIntervals(*request.Bindings, *observation, node)
	}
	if err != nil {
		return rtcpRejected
	}
	err = store(ctx, *observation, intervals)
	switch {
	case err == nil:
		return rtcpAccepted
	case errors.Is(err, mediatrace.ErrRTCPUnmatched), errors.Is(err, mediatrace.ErrRTCPAmbiguous), errors.Is(err, ErrInvalid):
		return rtcpRejected
	case errors.Is(err, ErrConflict):
		return rtcpConflict
	default:
		return rtcpRetry
	}
}

func rtcpEndpointIntervals(windows []rtcpAdmissionWindow, event mediatrace.RTCPObservation, node string) ([]mediatrace.RTCPAttemptInterval, error) {
	intervals := make([]mediatrace.RTCPAttemptInterval, 0, len(windows))
	session := hex.EncodeToString(event.SessionKey[:])
	for _, window := range windows {
		if window.Session != session {
			return nil, ErrInvalid
		}
		ref := mediatrace.RTCPAttemptRef{Node: node, Attempt: window.Attempt}
		switch window.Leg {
		case "ingress":
			ref.Leg = mediatrace.RTCPIngress
		case "egress":
			ref.Leg = mediatrace.RTCPEgress
		default:
			return nil, ErrInvalid
		}
		if !decodeRTCPCallRef(&ref, window.Boot, window.LogicalCall) {
			return nil, ErrInvalid
		}
		source, sourceErr := netip.ParseAddrPort(window.Source)
		relay, relayErr := netip.ParseAddrPort(window.Relay)
		if sourceErr != nil || relayErr != nil {
			return nil, ErrInvalid
		}
		interval, err := mediatrace.NewRTCPAttemptInterval(ref, event.CaptureID, event.SessionKey, source, relay,
			window.StartUS, window.EndUS)
		if err != nil {
			return nil, ErrInvalid
		}
		intervals = append(intervals, interval)
	}
	return intervals, nil
}

func decodeRTCPCallRef(ref *mediatrace.RTCPAttemptRef, boot, logicalCall string) bool {
	if !eviDigest(boot, len(ref.Boot)) || !eviDigest(logicalCall, len(ref.LogicalCall)) {
		return false
	}
	_, _ = hex.Decode(ref.Boot[:], []byte(boot))
	_, _ = hex.Decode(ref.LogicalCall[:], []byte(logicalCall))
	return true
}

func rtcpMonologueIntervals(bindings []rtcpAdmissionBinding, event mediatrace.RTCPObservation, node string) ([]mediatrace.RTCPAttemptInterval, error) {
	intervals := make([]mediatrace.RTCPAttemptInterval, 0, len(bindings)*2)
	session := hex.EncodeToString(event.SessionKey[:])
	for index, binding := range bindings {
		if binding.Session != session || conflictingRTCPPair(binding, bindings[:index]) {
			return nil, ErrInvalid
		}
		ref := mediatrace.RTCPAttemptRef{Node: node, Attempt: binding.Attempt, NGBranch: binding.NGBranch}
		if !decodeRTCPCallRef(&ref, binding.Boot, binding.LogicalCall) {
			return nil, ErrInvalid
		}
		path := mediatrace.RTCPMonologuePath{CreatedUS: binding.CreatedUS, Epoch: binding.Epoch, Source: binding.Ingress, Destination: binding.Egress}
		if binding.Epoch < 0 || (binding.Epoch != 0 && binding.Generation == "") {
			return nil, ErrInvalid
		}
		if binding.Generation != "" {
			if !eviDigest(binding.Generation, len(path.Generation)) {
				return nil, ErrInvalid
			}
			_, _ = hex.Decode(path.Generation[:], []byte(binding.Generation))
			if path.Generation == ([16]byte{}) {
				return nil, ErrInvalid
			}
		}
		for _, leg := range [...]mediatrace.RTCPLeg{mediatrace.RTCPIngress, mediatrace.RTCPEgress} {
			ref.Leg = leg
			interval, err := mediatrace.NewRTCPMonologueInterval(ref, event.CaptureID, event.SessionKey,
				path, binding.StartUS, binding.EndUS)
			if err != nil {
				return nil, err
			}
			intervals = append(intervals, interval)
			path.Source, path.Destination = path.Destination, path.Source
		}
	}
	return intervals, nil
}

// An attempt has at most one attested commercial pair at any instant.
func conflictingRTCPPair(binding rtcpAdmissionBinding, previous []rtcpAdmissionBinding) bool {
	for _, other := range previous {
		if binding.Boot == other.Boot && binding.LogicalCall == other.LogicalCall && binding.Attempt == other.Attempt &&
			binding.StartUS < other.EndUS && other.StartUS < binding.EndUS &&
			(binding.CreatedUS != other.CreatedUS || binding.NGBranch != other.NGBranch || binding.Generation != other.Generation ||
				binding.Epoch != other.Epoch ||
				binding.Ingress != other.Ingress || binding.Egress != other.Egress) {
			return true
		}
	}
	return false
}
