// Package sipoptions makes bounded observations of the local OpenSIPS listener.
package sipoptions

import (
	"context"
	"crypto/rand"
	"errors"
	"fmt"
	"net"
	"net/netip"
	"regexp"
	"strings"
	"time"
)

const Address = "127.0.0.1:15060"

var probeID = regexp.MustCompile("^[a-z][a-z0-9_-]{0,31}$")

// Ready verifies the existing loopback readiness exchange.
func Ready(ctx context.Context) error {
	packet, callID, err := exchange(ctx, Address)
	if err != nil {
		return err
	}
	_, err = parseResponse(packet, callID)
	return err
}

// ReadTrunkProbes asks the existing loopback listener for its probe observations.
// The address is fixed and the query cannot originate an outbound SIP request.
func ReadTrunkProbes(ctx context.Context) (map[string]string, error) {
	packet, callID, err := exchange(ctx, "luminor-trunk-probes@"+Address)
	if err != nil {
		return nil, err
	}
	return parseResponse(packet, callID)
}

type ProxyProbeKey struct {
	Trunk    string
	Endpoint netip.AddrPort
}

// ReadEgressProxyProbes obtains observations only from the local readiness socket.
func ReadEgressProxyProbes(ctx context.Context) (map[ProxyProbeKey]string, error) {
	packet, callID, err := exchange(ctx, "luminor-nap-proxy-probes@"+Address)
	if err != nil {
		return nil, err
	}
	return parseProxyResponse(packet, callID)
}

func exchange(ctx context.Context, requestURI string) ([]byte, string, error) {
	ctx, cancel := context.WithTimeout(ctx, 500*time.Millisecond)
	defer cancel()
	conn, err := (&net.Dialer{}).DialContext(ctx, "udp4", Address)
	if err != nil {
		return nil, "", err
	}
	defer conn.Close()
	deadline, _ := ctx.Deadline()
	if err := conn.SetDeadline(deadline); err != nil {
		return nil, "", err
	}
	token := rand.Text()
	callID := token + "@127.0.0.1"
	request := fmt.Sprintf("OPTIONS sip:%s SIP/2.0\r\nVia: SIP/2.0/UDP %s;branch=z9hG4bK%s;rport\r\n"+
		"Max-Forwards: 1\r\nFrom: <sip:probe@127.0.0.1>;tag=%s\r\nTo: <sip:%s>\r\n"+
		"Call-ID: %s\r\nCSeq: 1 OPTIONS\r\nContent-Length: 0\r\n\r\n",
		requestURI, conn.LocalAddr(), token, token, requestURI, callID)
	if _, err := conn.Write([]byte(request)); err != nil {
		return nil, "", err
	}
	var buf [4097]byte
	n, err := conn.Read(buf[:])
	if err != nil {
		return nil, "", err
	}
	if n == len(buf) {
		return nil, "", errors.New("SIP readiness response exceeded its size limit")
	}
	return buf[:n], callID, nil
}

func responseLines(packet []byte) ([]string, error) {
	headers, _, complete := strings.Cut(string(packet), "\r\n\r\n")
	lines := strings.Split(headers, "\r\n")
	if !complete || !strings.HasPrefix(lines[0], "SIP/2.0 200 ") {
		return nil, errors.New("unexpected SIP response")
	}
	return lines[1:], nil
}

func observe[K comparable](packet []byte, callID, observation string, decode func(string) (K, string, error)) (map[K]string, error) {
	lines, err := responseLines(packet)
	if err != nil {
		return nil, err
	}
	states := make(map[K]string)
	matched := false
	for _, line := range lines {
		name, value, ok := strings.Cut(line, ":")
		if !ok {
			continue
		}
		switch {
		case strings.EqualFold(name, "Call-ID"), strings.EqualFold(name, "i"):
			if matched || strings.TrimSpace(value) != callID {
				return nil, errors.New("unexpected SIP Call-ID")
			}
			matched = true
		case strings.EqualFold(name, observation):
			key, state, err := decode(value)
			if err != nil || len(states) >= 32 {
				return nil, errors.New("invalid SIP probe observation")
			}
			if _, duplicate := states[key]; duplicate {
				return nil, errors.New("duplicate SIP probe observation")
			}
			switch state {
			case "up", "down", "pending":
				states[key] = state
			default:
				return nil, errors.New("invalid SIP probe state")
			}
		}
	}
	if !matched {
		return nil, errors.New("missing SIP Call-ID")
	}
	return states, nil
}

func parseResponse(packet []byte, callID string) (map[string]string, error) {
	return observe(packet, callID, "X-Luminor-Trunk-Probe", func(value string) (string, string, error) {
		fields := strings.Fields(value)
		if len(fields) != 2 || !probeID.MatchString(fields[0]) {
			return "", "", errors.New("invalid SIP trunk probe observation")
		}
		return fields[0], fields[1], nil
	})
}

func parseProxyResponse(packet []byte, callID string) (map[ProxyProbeKey]string, error) {
	return observe(packet, callID, "X-Luminor-Nap-Proxy", func(value string) (ProxyProbeKey, string, error) {
		fields := strings.Fields(value)
		if len(fields) != 3 || !probeID.MatchString(fields[0]) {
			return ProxyProbeKey{}, "", errors.New("invalid SIP proxy observation")
		}
		endpoint, err := netip.ParseAddrPort(fields[1])
		if err != nil || !endpoint.Addr().Is4() || endpoint.Port() < 1024 {
			return ProxyProbeKey{}, "", errors.New("invalid SIP proxy endpoint")
		}
		return ProxyProbeKey{Trunk: fields[0], Endpoint: endpoint}, fields[2], nil
	})
}
