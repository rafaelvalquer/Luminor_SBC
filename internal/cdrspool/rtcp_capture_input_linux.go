//go:build linux

package cdrspool

import (
	"context"
	"errors"
	"net"
	"os"
	"syscall"
)

type rtcpCaptureRead func([]byte) (length, flags int, trusted bool, err error)

type rtcpCaptureInput struct {
	address   string
	read      rtcpCaptureRead
	interrupt func() error
	close     func() error
}

func validRTCPCaptureSource(config RTCPCaptureConfig) bool {
	if config.UnixListen != "" {
		return !config.Listen.IsValid() && !config.Source.IsValid() &&
			config.PublisherUID != 0 && config.PublisherUID != ^uint32(0) &&
			config.PublisherGID != 0 && config.PublisherGID != ^uint32(0)
	}
	addr := config.Listen.Addr()
	return config.PublisherUID == 0 && config.PublisherGID == 0 &&
		addr.IsLoopback() && !addr.Is4In6() && addr.Zone() == "" && config.Listen.Port() != 0 &&
		config.Source.IsLoopback() && !config.Source.Is4In6() && config.Source.Zone() == "" && addr.Is4() == config.Source.Is4()
}

func openRTCPCaptureInput(ctx context.Context, config RTCPCaptureConfig) (rtcpCaptureInput, error) {
	if config.UnixListen != "" {
		receiver, err := listenEVI(ctx, config.UnixListen, config.PublisherUID, config.PublisherGID)
		if err != nil {
			return rtcpCaptureInput{}, err
		}
		return rtcpCaptureInput{
			address:   config.UnixListen,
			read:      rtcpUnixRead(receiver.conn, receiver.uid),
			interrupt: receiver.conn.Close,
			close: func() error {
				return errors.Join(closeRTCPInput(receiver.conn), os.Remove(receiver.path))
			},
		}, nil
	}
	network := "udp4"
	if config.Listen.Addr().Is6() {
		network = "udp6"
	}
	conn, err := net.ListenUDP(network, net.UDPAddrFromAddrPort(config.Listen))
	if err != nil {
		return rtcpCaptureInput{}, err
	}
	return rtcpCaptureInput{
		address:   config.Listen.String(),
		read:      rtcpUDPRead(conn, config),
		interrupt: conn.Close,
		close:     func() error { return closeRTCPInput(conn) },
	}, nil
}

func closeRTCPInput(conn net.PacketConn) error {
	err := conn.Close()
	if errors.Is(err, net.ErrClosed) {
		return nil
	}
	return err
}

func rtcpUDPRead(conn *net.UDPConn, config RTCPCaptureConfig) rtcpCaptureRead {
	return func(payload []byte) (int, int, bool, error) {
		n, _, flags, remote, err := conn.ReadMsgUDPAddrPort(payload, nil)
		return n, flags, remote.Addr() == config.Source, err
	}
}

func rtcpUnixRead(conn *net.UnixConn, uid uint32) rtcpCaptureRead {
	// Reserve space to close every descriptor Linux can attach to a
	// datagram, even when the control message is rejected.
	const maxUnixRights = 253
	ancillary := make([]byte, syscall.CmsgSpace(syscall.SizeofUcred)+syscall.CmsgSpace(maxUnixRights*4))
	return func(payload []byte) (int, int, bool, error) {
		n, oob, flags, _, err := conn.ReadMsgUnix(payload, ancillary)
		trusted := eviSender(ancillary[:oob], uid)
		clear(ancillary[:oob])
		return n, flags, trusted, err
	}
}
