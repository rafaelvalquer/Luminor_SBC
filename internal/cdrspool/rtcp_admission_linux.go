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
)

type rtcpAdmissionRequest struct {
	Version   uint8                 `json:"version"`
	Packet    []byte                `json:"packet"`
	Intervals []rtcpAdmissionWindow `json:"intervals"`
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
// The adapter must supply the complete set of verified closed media windows
// for the packet's capture domain and NG session.
func ServeRTCPAdmission(ctx context.Context, path, node string, captureID uint32, store rtcpObservationStore) error {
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
		serveRTCPPacket(ctx, conn, uid, node, captureID, packet, store)
	}
	return nil
}

func serveRTCPPacket(ctx context.Context, conn *net.UnixConn, uid uint32, node string,
	captureID uint32, packet []byte, store rtcpObservationStore,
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
		reply = admitRTCPPacket(ctx, packet[:n], node, captureID, store)
	}
	// If this write is lost, the adapter can redeliver the original packet.
	_, _ = conn.Write([]byte(reply))
}

func admitRTCPPacket(ctx context.Context, raw []byte, node string, captureID uint32, store rtcpObservationStore) string {
	var request rtcpAdmissionRequest
	err := json.Unmarshal(raw, &request)
	defer clear(request.Packet)
	if err != nil || request.Version != 1 || request.Intervals == nil || len(request.Intervals) > maxRTCPAdmissionWindows ||
		len(request.Packet) > hepframe.MaxDatagram {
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
	observation, err := mediatrace.DecodeRTCPHEP(request.Packet, captureID)
	if err != nil {
		return rtcpRejected
	}
	if observation == nil {
		return rtcpIgnored
	}
	intervals := make([]mediatrace.RTCPAttemptInterval, 0, len(request.Intervals))
	session := hex.EncodeToString(observation.SessionKey[:])
	for _, window := range request.Intervals {
		if window.Session != session {
			return rtcpRejected
		}
		ref := mediatrace.RTCPAttemptRef{Node: node, Attempt: window.Attempt}
		switch window.Leg {
		case "ingress":
			ref.Leg = mediatrace.RTCPIngress
		case "egress":
			ref.Leg = mediatrace.RTCPEgress
		default:
			return rtcpRejected
		}
		if !eviDigest(window.Boot, len(ref.Boot)) || !eviDigest(window.LogicalCall, len(ref.LogicalCall)) {
			return rtcpRejected
		}
		_, _ = hex.Decode(ref.Boot[:], []byte(window.Boot))
		_, _ = hex.Decode(ref.LogicalCall[:], []byte(window.LogicalCall))
		source, sourceErr := netip.ParseAddrPort(window.Source)
		relay, relayErr := netip.ParseAddrPort(window.Relay)
		if sourceErr != nil || relayErr != nil {
			return rtcpRejected
		}
		interval, err := mediatrace.NewRTCPAttemptInterval(ref, captureID, observation.SessionKey, source, relay,
			window.StartUS, window.EndUS)
		if err != nil {
			return rtcpRejected
		}
		intervals = append(intervals, interval)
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
