package network

import (
	"encoding/binary"
	"net"
	"strings"
	"syscall"

	"golang.org/x/sys/unix"
)

func observeVLANs(links []net.Interface) map[int]*VLAN {
	rib, err := syscall.NetlinkRIB(unix.RTM_GETLINK, unix.AF_UNSPEC)
	if err != nil {
		return nil
	}
	return parseVLANLinks(rib, links)
}

func parseVLANLinks(rib []byte, links []net.Interface) map[int]*VLAN {
	messages, err := syscall.ParseNetlinkMessage(rib)
	if err != nil {
		return nil
	}
	names := make(map[int]string, len(links))
	for _, link := range links {
		names[link.Index] = link.Name
	}
	result := make(map[int]*VLAN)
	for _, message := range messages {
		if message.Header.Type != unix.RTM_NEWLINK || len(message.Data) < unix.SizeofIfInfomsg {
			continue
		}
		index := int(int32(binary.NativeEndian.Uint32(message.Data[4:8])))
		attrs := linkAttributes(message.Data[unix.SizeofIfInfomsg:])
		name := names[index]
		if name == "" || strings.TrimSuffix(string(attrs[unix.IFLA_IFNAME]), "\x00") != name {
			continue
		}
		info := linkAttributes(attrs[unix.IFLA_LINKINFO])
		if string(info[unix.IFLA_INFO_KIND]) != "vlan\x00" {
			continue
		}
		data := linkAttributes(info[unix.IFLA_INFO_DATA])
		if protocol, present := data[unix.IFLA_VLAN_PROTOCOL]; present &&
			(len(protocol) != 2 || binary.BigEndian.Uint16(protocol) != unix.ETH_P_8021Q) {
			continue
		}
		id := data[unix.IFLA_VLAN_ID]
		if len(id) != 2 || binary.NativeEndian.Uint16(id) >= 4095 {
			continue
		}
		vlan := &VLAN{ID: binary.NativeEndian.Uint16(id)}
		_, externalParent := attrs[unix.IFLA_LINK_NETNSID]
		if parent := attrs[unix.IFLA_LINK]; !externalParent && len(parent) == 4 {
			parentIndex := int(int32(binary.NativeEndian.Uint32(parent)))
			if parentIndex != index {
				vlan.Parent = names[parentIndex]
			}
		}
		result[index] = vlan
	}
	return result
}

func linkAttributes(data []byte) map[uint16][]byte {
	const typeMask = 0x3fff // Exclude the two netlink attribute flags.
	attrs := make(map[uint16][]byte)
	for len(data) != 0 {
		if len(data) < unix.SizeofRtAttr {
			return nil
		}
		size := int(binary.NativeEndian.Uint16(data[:2]))
		aligned := (size + 3) &^ 3
		if size < unix.SizeofRtAttr || aligned > len(data) {
			return nil
		}
		key := binary.NativeEndian.Uint16(data[2:4]) & typeMask
		attrs[key] = data[unix.SizeofRtAttr:size]
		data = data[aligned:]
	}
	return attrs
}
