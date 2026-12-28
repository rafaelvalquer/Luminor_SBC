//go:build !linux

package network

import "net"

func observeVLANs(_ []net.Interface) map[int]*VLAN {
	return nil
}
