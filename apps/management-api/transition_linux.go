package main

import (
	"context"
	"net"
	"net/netip"
	"syscall"

	"golang.org/x/sys/unix"
)

func listenNetworkTransition(ctx context.Context, address string) (net.Listener, error) {
	host, _, err := net.SplitHostPort(address)
	if err != nil {
		return nil, err
	}
	ip, err := netip.ParseAddr(host)
	if err != nil {
		return nil, err
	}
	network, level, option := "tcp4", unix.IPPROTO_IP, unix.IP_FREEBIND
	if ip.Is6() {
		network, level, option = "tcp6", unix.IPPROTO_IPV6, unix.IPV6_FREEBIND
	}
	config := net.ListenConfig{Control: func(_, _ string, connection syscall.RawConn) error {
		var optionErr error
		if err := connection.Control(func(fd uintptr) { optionErr = unix.SetsockoptInt(int(fd), level, option, 1) }); err != nil {
			return err
		}
		return optionErr
	}}
	return config.Listen(ctx, network, address)
}
