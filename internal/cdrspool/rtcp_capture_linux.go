//go:build linux

package cdrspool

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net"
	"net/netip"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/hepframe"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

const (
	rtcpCaptureKind = "media.rtcp_hep"
	rtcpCaptureBoot = "hep-v3"
	rtcpCaptureSkew = 5 * time.Second
)

var errRTCPDeliveryDeferred = errors.New("RTCP delivery deferred")

type RTCPCaptureConfig struct {
	Node, StateDir, AdmissionSocket string
	Listen                          netip.AddrPort
	Source                          netip.Addr
	CaptureID                       uint32
	Limits                          Limits
	MaxAge                          time.Duration
}

type rtcpCaptureIngress struct {
	durable, wrongSource, invalid, expired, full, ioErrors uint64
}

type rtcpCaptureDelivery struct {
	accepted, ignored, rejected, conflicts, expired, retry, transportErrors uint64
}

// RunRTCPCapture admits HEP v3 from a local RTPengine capture domain and
// retains it in a dedicated queue until W2 admission can decide its outcome.
// The loopback source check assumes an isolated, trusted producer domain.
func RunRTCPCapture(ctx context.Context, config RTCPCaptureConfig) error {
	addr := config.Listen.Addr()
	if !mediatrace.ValidRTCPNode(config.Node) || config.CaptureID == 0 ||
		!addr.IsLoopback() || addr.Is4In6() || addr.Zone() != "" || config.Listen.Port() == 0 ||
		!config.Source.IsLoopback() || config.Source.Is4In6() || config.Source.Zone() != "" || addr.Is4() != config.Source.Is4() ||
		!filepath.IsAbs(config.StateDir) || config.StateDir != filepath.Clean(config.StateDir) ||
		config.MaxAge < time.Second || config.MaxAge > 24*time.Hour ||
		config.Limits.Events < 1 || config.Limits.Events > 1024 ||
		config.Limits.Bytes < 1 || config.Limits.Bytes > 16<<20 {
		return ErrInvalid
	}
	if err := checkPrivateSocketDirectory(config.AdmissionSocket); err != nil {
		return err
	}
	if err := validateDirectories(filepath.Dir(config.AdmissionSocket), config.StateDir); err != nil {
		return err
	}
	spool, err := Open(config.StateDir, config.Limits)
	if err != nil {
		return err
	}
	network := "udp4"
	if addr.Is6() {
		network = "udp6"
	}
	conn, err := net.ListenUDP(network, net.UDPAddrFromAddrPort(config.Listen))
	if err != nil {
		return errors.Join(err, spool.Close())
	}
	defer conn.Close()

	run, cancel := context.WithCancel(ctx)
	stop := context.AfterFunc(run, func() { _ = conn.Close() })
	defer stop()
	deliveryDone := make(chan rtcpCaptureDelivery, 1)
	go func() { deliveryDone <- replayRTCPCapture(run, config, spool) }()
	slog.Info("RTCP capture ready", "listen", config.Listen, "capture_id", config.CaptureID)
	ingress, runErr := receiveRTCPCapture(run, config, conn, spool)
	cancel()
	delivery := <-deliveryDone
	stats, usageErr := spool.Usage()
	slog.Info("RTCP capture stopped",
		"durable_submissions", ingress.durable, "wrong_source", ingress.wrongSource, "invalid", ingress.invalid,
		"expired_ingress", ingress.expired, "queue_full", ingress.full, "spool_errors", ingress.ioErrors,
		"accepted", delivery.accepted, "ignored", delivery.ignored, "rejected", delivery.rejected,
		"conflicts", delivery.conflicts, "expired_queue", delivery.expired, "retry", delivery.retry,
		"transport_errors", delivery.transportErrors, "pending", stats.PendingEvents)
	return errors.Join(runErr, usageErr, spool.Close())
}

func receiveRTCPCapture(ctx context.Context, config RTCPCaptureConfig, conn *net.UDPConn, spool *Spool) (rtcpCaptureIngress, error) {
	var stats rtcpCaptureIngress
	buffer := make([]byte, hepframe.MaxDatagram+1)
	defer clear(buffer)
	for ctx.Err() == nil {
		n, _, flags, remote, err := conn.ReadMsgUDPAddrPort(buffer, nil)
		if err != nil {
			if ctx.Err() != nil {
				return stats, nil
			}
			return stats, err
		}
		switch {
		case remote.Addr() != config.Source:
			stats.wrongSource++
		case n > hepframe.MaxDatagram || flags&(syscall.MSG_TRUNC|syscall.MSG_CTRUNC) != 0:
			stats.invalid++
		default:
			packet := buffer[:n]
			observation, err := mediatrace.DecodeRTCPHEP(packet, config.CaptureID)
			if err != nil || observation == nil || observation.Path == nil || observation.Path.Epoch <= 0 {
				stats.invalid++
				break
			}
			now := time.Now()
			when := time.UnixMicro(observation.ObservedUS)
			if when.After(now.Add(rtcpCaptureSkew)) {
				stats.invalid++
				break
			}
			if !when.Add(config.MaxAge).After(now) {
				stats.expired++
				break
			}
			event, err := rtcpCaptureEvent(config.Node, packet)
			if err == nil {
				err = spool.Put(event)
			}
			switch {
			case err == nil:
				stats.durable++
			case errors.Is(err, ErrFull):
				stats.full++
			default:
				stats.ioErrors++
			}
		}
		clear(buffer[:n])
	}
	return stats, nil
}

func rtcpCaptureEvent(node string, packet []byte) (Event, error) {
	hash := sha256.Sum256(packet)
	payload, err := json.Marshal(packet)
	return Event{
		Identity: Identity{Node: node, Boot: rtcpCaptureBoot, Call: hex.EncodeToString(hash[:]), Sequence: 1},
		Kind:     rtcpCaptureKind, CDR: payload,
	}, err
}

func replayRTCPCapture(ctx context.Context, config RTCPCaptureConfig, spool *Spool) rtcpCaptureDelivery {
	var stats rtcpCaptureDelivery
	timer := time.NewTicker(replayInterval)
	defer timer.Stop()
	previouslyUnavailable := false
	var hadReplayError bool
	for ctx.Err() == nil {
		var unavailable, contacted bool
		err := spool.replayEvents(ctx, func(ctx context.Context, event Event) error {
			return deliverRTCPCapture(ctx, config, event, &stats, &unavailable, &contacted)
		}, errRTCPDeliveryDeferred)
		if ctx.Err() != nil {
			break
		}
		if unavailable {
			if !previouslyUnavailable {
				slog.Warn("RTCP admission unavailable; packets remain queued")
			}
			previouslyUnavailable = true
		} else if contacted && previouslyUnavailable {
			slog.Info("RTCP admission transport recovered")
			previouslyUnavailable = false
		}
		if err != nil && !hadReplayError {
			slog.Warn("RTCP queue replay paused; packets remain queued")
		}
		hadReplayError = err != nil
		select {
		case <-ctx.Done():
		case <-timer.C:
		}
	}
	return stats
}

func deliverRTCPCapture(ctx context.Context, config RTCPCaptureConfig, event Event, stats *rtcpCaptureDelivery, unavailable, contacted *bool) error {
	var packet []byte
	if event.Kind != rtcpCaptureKind || event.Leg != "" || event.Attempt != 0 ||
		json.Unmarshal(event.CDR, &packet) != nil {
		return ErrInvalid
	}
	defer clear(packet)
	canonical, err := rtcpCaptureEvent(config.Node, packet)
	if err != nil || canonical.Identity != event.Identity {
		return ErrInvalid
	}
	observation, err := mediatrace.DecodeRTCPHEP(packet, config.CaptureID)
	if err != nil || observation == nil || observation.Path == nil || observation.Path.Epoch <= 0 {
		return ErrInvalid
	}
	if !time.UnixMicro(observation.ObservedUS).Add(config.MaxAge).After(time.Now()) {
		stats.expired++
		return nil
	}
	// Even with the socket down, scan the bounded queue once per pass so
	// expiry can reclaim capacity. Only one transport failure is attempted.
	if *unavailable {
		return errRTCPDeliveryDeferred
	}
	reply, err := exchangeRTCPCapture(ctx, config, packet)
	if err != nil {
		*unavailable = true
		stats.transportErrors++
		return errRTCPDeliveryDeferred
	}
	*contacted = true
	switch reply {
	case rtcpAccepted:
		stats.accepted++
	case rtcpIgnored:
		stats.ignored++
	case rtcpRejected:
		stats.rejected++
	case rtcpConflict:
		stats.conflicts++
	case rtcpRetry:
		stats.retry++
		return errRTCPDeliveryDeferred
	}
	return nil
}

func exchangeRTCPCapture(ctx context.Context, config RTCPCaptureConfig, packet []byte) (string, error) {
	run, cancel := context.WithTimeout(ctx, admissionIOTimeout)
	defer cancel()
	var dialer net.Dialer
	socket, err := dialer.DialContext(run, "unixpacket", config.AdmissionSocket)
	if err != nil {
		return "", err
	}
	defer socket.Close()
	stop := context.AfterFunc(run, func() { _ = socket.Close() })
	defer stop()
	conn := socket.(*net.UnixConn)
	if err := requireLocalProducer(conn, uint32(syscall.Geteuid())); err != nil {
		return "", err
	}
	deadline, _ := run.Deadline()
	if err := conn.SetDeadline(deadline); err != nil {
		return "", err
	}
	frame, err := json.Marshal(rtcpAdmissionRequest{
		Version: rtcpCaptureVersion, Packet: packet, CaptureNode: config.Node, CaptureID: config.CaptureID,
	})
	if err != nil {
		return "", err
	}
	defer clear(frame)
	if n, err := conn.Write(frame); err != nil {
		return "", err
	} else if n != len(frame) {
		return "", io.ErrShortWrite
	}
	var reply [128]byte
	n, _, flags, _, err := conn.ReadMsgUnix(reply[:], nil)
	if err != nil {
		return "", err
	}
	value, confirmed := strings.CutPrefix(string(reply[:n]), rtcpCaptureReplyPrefix(config.Node, config.CaptureID))
	if confirmed && flags&(syscall.MSG_TRUNC|syscall.MSG_CTRUNC) == 0 {
		switch value {
		case rtcpAccepted, rtcpIgnored, rtcpRejected, rtcpConflict, rtcpRetry:
			return value, nil
		}
	}
	return "", ErrInvalid
}
