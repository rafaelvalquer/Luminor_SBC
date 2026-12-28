package network

import (
	"encoding/binary"
	"net"
	"reflect"
	"testing"

	"golang.org/x/sys/unix"
)

func netlinkAttribute(kind uint16, data []byte) []byte {
	size := unix.SizeofRtAttr + len(data)
	result := make([]byte, (size+3)&^3)
	binary.NativeEndian.PutUint16(result[:2], uint16(size))
	binary.NativeEndian.PutUint16(result[2:4], kind)
	copy(result[unix.SizeofRtAttr:], data)
	return result
}

func linkReply(index uint32, name string, attrs ...[]byte) []byte {
	result := make([]byte, unix.NLMSG_HDRLEN+unix.SizeofIfInfomsg)
	binary.NativeEndian.PutUint16(result[4:6], unix.RTM_NEWLINK)
	binary.NativeEndian.PutUint32(result[unix.NLMSG_HDRLEN+4:], index)
	result = append(result, netlinkAttribute(unix.IFLA_IFNAME, append([]byte(name), 0))...)
	for _, attr := range attrs {
		result = append(result, attr...)
	}
	binary.NativeEndian.PutUint32(result[:4], uint32(len(result)))
	return result
}

func vlanDetails(kind string, id uint16, protocol []byte) []byte {
	info := netlinkAttribute(unix.IFLA_INFO_KIND, append([]byte(kind), 0))
	data := netlinkAttribute(unix.IFLA_VLAN_ID, binary.NativeEndian.AppendUint16(nil, id))
	if protocol != nil {
		data = append(data, netlinkAttribute(unix.IFLA_VLAN_PROTOCOL, protocol)...)
	}
	info = append(info, netlinkAttribute(unix.IFLA_INFO_DATA, data)...)
	return netlinkAttribute(unix.IFLA_LINKINFO|0x8000, info)
}

func TestParseVLANLinksUsesLocalLinkIdentity(t *testing.T) {
	links := []net.Interface{
		{Index: 2, Name: "ens5"},
		{Index: 3, Name: "telefonia"},
		{Index: 4, Name: "prioridade"},
		{Index: 5, Name: "ens5.41"},
		{Index: 6, Name: "nome-novo"},
		{Index: 7, Name: "outro-protocolo"},
		{Index: 8, Name: "truncada"},
		{Index: 9, Name: "reservada"},
	}
	parent := netlinkAttribute(unix.IFLA_LINK, binary.NativeEndian.AppendUint32(nil, 2))
	external := netlinkAttribute(unix.IFLA_LINK_NETNSID, binary.NativeEndian.AppendUint32(nil, 0))
	qProtocol := []byte{0x81, 0}
	var rib []byte
	for _, message := range [][]byte{
		linkReply(2, "ens5"),
		linkReply(3, "telefonia", vlanDetails("vlan", 40, qProtocol), parent),
		linkReply(4, "prioridade", vlanDetails("vlan", 0, nil), parent, external),
		linkReply(5, "ens5.41", vlanDetails("dummy", 41, nil), parent),
		linkReply(6, "nome-antigo", vlanDetails("vlan", 42, nil), parent),
		linkReply(7, "outro-protocolo", vlanDetails("vlan", 43, []byte{0x88, 0xa8}), parent),
		linkReply(8, "truncada", netlinkAttribute(unix.IFLA_LINKINFO, []byte{10, 0, 1, 0})),
		linkReply(9, "reservada", vlanDetails("vlan", 4095, nil)),
	} {
		rib = append(rib, message...)
	}
	want := map[int]*VLAN{3: {ID: 40, Parent: "ens5"}, 4: {ID: 0}}
	if got := parseVLANLinks(rib, links); !reflect.DeepEqual(got, want) {
		t.Fatalf("VLAN metadata = %v, want %v", got, want)
	}
	if got := parseVLANLinks(rib[:len(rib)-1], links); got != nil {
		t.Fatalf("truncated netlink dump yielded VLAN metadata: %v", got)
	}
}
