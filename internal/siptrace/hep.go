package siptrace

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"net/netip"
	"regexp"
	"strings"

	"github.com/rafaelvalquer/Luminor_SBC/internal/hepframe"
)

const maxListenerEndpoints = 64

// :b2: followed by up to 64 comma-separated transport/IPv4/port tuples.
const listenerContextOverhead = len(":b2:") + maxListenerEndpoints*(len("u255.255.255.255/65535")+1) - 1
const maxDatagram = hepframe.MaxDatagram + listenerContextOverhead
const maxLadderCorrelation = 162 + listenerContextOverhead
const protocolTCP = 6
const protocolUDP = 17
const protocolOpenSIPSTLS = 22

var (
	errDatagram = errors.New("invalid SIP trace datagram")
	nodePattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$`)
	bootPattern = regexp.MustCompile(`^[a-f0-9]{32}$`)
	callPattern = regexp.MustCompile(`^[a-f0-9]{64}$`)
)

type listenerContext struct {
	address netip.Addr
	mask    byte
}

func parseListenerContext(value string) (listenerContext, bool) {
	version, endpoints, ok := strings.Cut(value, ":")
	address, mask, separated := strings.Cut(endpoints, ":")
	ip, err := netip.ParseAddr(address)
	if !ok || !separated || version != "b1" || err != nil || !ip.Is4() || ip.IsUnspecified() || ip.IsMulticast() ||
		len(mask) != 1 || mask[0] < '1' || mask[0] > '7' {
		return listenerContext{}, false
	}
	return listenerContext{address: ip, mask: mask[0] - '0'}, true
}

func (c listenerContext) matches(endpoint netip.AddrPort, protocol byte) bool {
	if endpoint.Addr() != c.address {
		return false
	}
	switch protocol {
	case protocolUDP:
		return endpoint.Port() == 5060 && c.mask&1 != 0
	case protocolTCP:
		// Historical stream events may report TLS as TCP.
		return c.mask&(2|4) != 0
	case protocolOpenSIPSTLS:
		return c.mask&4 != 0
	default:
		return false
	}
}

func classifyListenerContext(value string, src, dst netip.AddrPort, protocol byte) (bool, bool, bool) {
	list, b2 := strings.CutPrefix(value, "b2:")
	if !b2 {
		context, valid := parseListenerContext(value)
		return context.matches(src, protocol), context.matches(dst, protocol), valid
	}
	type listener struct {
		addr netip.AddrPort
		kind byte
	}
	if strings.Count(list, ",") >= maxListenerEndpoints {
		return false, false, false
	}
	seen := make(map[listener]struct{})
	var localSrc, localDst bool
	for field := range strings.SplitSeq(list, ",") {
		if len(field) < 2 || !strings.ContainsRune("uts", rune(field[0])) {
			return false, false, false
		}
		ip, port, found := strings.Cut(field[1:], "/")
		if !found {
			return false, false, false
		}
		endpoint, err := netip.ParseAddrPort(ip + ":" + port)
		if err != nil || !endpoint.Addr().Is4() || endpoint.Addr().IsUnspecified() ||
			endpoint.Addr().IsMulticast() || endpoint.Port() < 1024 || endpoint.String() != ip+":"+port {
			return false, false, false
		}
		item := listener{endpoint, field[0]}
		if _, duplicate := seen[item]; duplicate {
			return false, false, false
		}
		seen[item] = struct{}{}
		switch {
		case protocol == protocolUDP && item.kind == 'u':
			localSrc = localSrc || src == endpoint
			localDst = localDst || dst == endpoint
		case protocol == protocolTCP && (item.kind == 't' || item.kind == 's'),
			protocol == protocolOpenSIPSTLS && item.kind == 's':
			// Stream events may use an ephemeral local port. Historical TLS
			// traces can also report TCP instead of protocolOpenSIPSTLS.
			localSrc = localSrc || src.Addr() == endpoint.Addr()
			localDst = localDst || dst.Addr() == endpoint.Addr()
		}
	}
	return localSrc, localDst, true
}

// Event holds only the metadata which can enter the collector queue or database.
type Event struct {
	ID, Node, Boot, Direction, Method string
	ObservedUS, CSeq                  int64
	Status                            *int16
	Initial                           bool
	TransactionKey                    [32]byte
	DialogKey                         *[32]byte
	Diagnostic                        *DiagnosticMetadata
}

// DiagnosticMetadata is the only additional data an active diagnostic window may retain.
type DiagnosticMetadata struct {
	Transport string
	SIPBytes  int32
}

type diagnosticWindow struct{ startUS, endUS int64 }

func decodeHEP(packet []byte, listeners map[netip.AddrPort]bool) (Event, error) {
	return decodeHEPWindow(packet, listeners, diagnosticWindow{})
}

func decodeHEPWindow(packet []byte, listeners map[netip.AddrPort]bool, window diagnosticWindow) (Event, error) {
	var event Event
	chunks, err := hepframe.DecodeWithOverhead(packet, uint16(listenerContextOverhead))
	if err != nil {
		return event, errDatagram
	}
	if len(chunks[1]) != 1 || len(chunks[2]) != 1 || len(chunks[7]) != 2 || len(chunks[8]) != 2 ||
		len(chunks[9]) != 4 || len(chunks[10]) != 4 || len(chunks[11]) != 1 || chunks[11][0] != 1 {
		return event, errDatagram
	}
	protocol := chunks[2][0]
	var transport string
	switch protocol {
	case protocolUDP:
		transport = "udp"
	case protocolTCP:
		transport = "tcp"
	case protocolOpenSIPSTLS:
		transport = "tls"
	default:
		return event, errDatagram
	}
	var srcData, dstData []byte
	switch chunks[1][0] {
	case 2:
		srcData, dstData = chunks[3], chunks[4]
		if len(srcData) != 4 || len(dstData) != 4 || chunks[5] != nil || chunks[6] != nil {
			return event, errDatagram
		}
	case 10:
		srcData, dstData = chunks[5], chunks[6]
		if len(srcData) != 16 || len(dstData) != 16 || chunks[3] != nil || chunks[4] != nil {
			return event, errDatagram
		}
	default:
		return event, errDatagram
	}
	srcIP, _ := netip.AddrFromSlice(srcData)
	dstIP, _ := netip.AddrFromSlice(dstData)
	src := netip.AddrPortFrom(srcIP.Unmap(), binary.BigEndian.Uint16(chunks[7]))
	dst := netip.AddrPortFrom(dstIP.Unmap(), binary.BigEndian.Uint16(chunks[8]))
	if src.Port() == 0 || dst.Port() == 0 || src.Addr().IsUnspecified() || dst.Addr().IsUnspecified() {
		return event, errDatagram
	}
	micros := binary.BigEndian.Uint32(chunks[10])
	seconds := binary.BigEndian.Uint32(chunks[9])
	if micros >= 1_000_000 || seconds == 0 || len(chunks[17]) > maxLadderCorrelation {
		return event, errDatagram
	}
	node, bootAndID, ok := strings.Cut(string(chunks[17]), ":")
	boot, idAndContext, separated := strings.Cut(bootAndID, ":")
	id, hint, hasContext := strings.Cut(idAndContext, ":")
	if !ok || !separated || !nodePattern.MatchString(node) || !bootPattern.MatchString(boot) || !callPattern.MatchString(id) {
		return event, errDatagram
	}
	canonicalIdentity := chunks[17][:len(node)+len(boot)+len(id)+2]
	if len(packet)-(len(chunks[17])-len(canonicalIdentity)) > hepframe.MaxDatagram {
		return event, errDatagram
	}
	localSrc, localDst := listeners[src], listeners[dst]
	if hasContext {
		var valid bool
		localSrc, localDst, valid = classifyListenerContext(hint, src, dst, protocol)
		if !valid {
			return event, errDatagram
		}
	}
	msg, ok := decodeSIP(chunks[15])
	if !ok {
		return event, errDatagram
	}
	direction := "unknown"
	var remote netip.AddrPort
	switch {
	case localDst && !localSrc:
		direction, remote = "in", src
	case localSrc && !localDst:
		direction, remote = "out", dst
	}
	// Hashing happens before queuing; addresses, Call-ID and Via are never stored or logged.
	peer := sha256.New()
	peer.Write(canonicalIdentity)
	peer.Write([]byte{0, protocol})
	peer.Write([]byte(remote.String()))
	peer.Write([]byte{0})
	peer.Write(msg.callID)
	var peerKey [32]byte
	peer.Sum(peerKey[:0])
	transaction := sha256.New()
	transaction.Write(peerKey[:])
	transaction.Write(msg.branch)
	var cseq [8]byte
	binary.BigEndian.PutUint64(cseq[:], uint64(msg.cseq))
	transaction.Write(cseq[:])
	var transactionKey [32]byte
	transaction.Sum(transactionKey[:0])
	var dialogKey *[32]byte
	if msg.fromTag != nil && msg.toTag != nil {
		// Dialog direction can reverse on BYE and re-INVITE.
		a, b := msg.fromTag, msg.toTag
		if bytes.Compare(a, b) > 0 {
			a, b = b, a
		}
		dialog := sha256.New()
		dialog.Write(peerKey[:])
		dialog.Write(a)
		dialog.Write([]byte{0})
		dialog.Write(b)
		dialogKey = new([32]byte)
		dialog.Sum(dialogKey[:0])
	}
	observedUS := int64(seconds)*1_000_000 + int64(micros)
	var diagnostic *DiagnosticMetadata
	if observedUS >= window.startUS && observedUS < window.endUS {
		diagnostic = &DiagnosticMetadata{Transport: transport, SIPBytes: int32(len(chunks[15]))}
	}
	return Event{
		ID: id, Node: node, Boot: boot, Direction: direction, Method: msg.method,
		ObservedUS: observedUS, CSeq: msg.cseq, Status: msg.status,
		Initial: msg.initial, TransactionKey: transactionKey,
		DialogKey: dialogKey, Diagnostic: diagnostic,
	}, nil
}
