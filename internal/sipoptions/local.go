// Package sipoptions makes bounded observations of the local OpenSIPS listener.
package sipoptions

import (
	"context"
	"crypto/rand"
	"errors"
	"fmt"
	"net"
	"regexp"
	"strings"
	"time"
)

const Address = "127.0.0.1:15060"

var probeID = regexp.MustCompile("^[a-z][a-z0-9_-]{0,31}$")

// Ready verifies the existing loopback readiness exchange.
func Ready(ctx context.Context) error {
	_, err := request(ctx, Address)
	return err
}

// ReadTrunkProbes asks the existing loopback listener for its probe observations.
// The address is fixed and the query cannot originate an outbound SIP request.
func ReadTrunkProbes(ctx context.Context) (map[string]string, error) {
	return request(ctx, "luminor-trunk-probes@"+Address)
}

func request(ctx context.Context, requestURI string) (map[string]string, error) {
	ctx, cancel := context.WithTimeout(ctx, 500*time.Millisecond)
	defer cancel()
	conn, err := (&net.Dialer{}).DialContext(ctx, "udp4", Address)
	if err != nil {
		return nil, err
	}
	defer conn.Close()
	deadline, _ := ctx.Deadline()
	if err := conn.SetDeadline(deadline); err != nil {
		return nil, err
	}
	token := rand.Text()
	callID := token + "@127.0.0.1"
	request := fmt.Sprintf("OPTIONS sip:%s SIP/2.0\r\nVia: SIP/2.0/UDP %s;branch=z9hG4bK%s;rport\r\n"+
		"Max-Forwards: 1\r\nFrom: <sip:probe@127.0.0.1>;tag=%s\r\nTo: <sip:%s>\r\n"+
		"Call-ID: %s\r\nCSeq: 1 OPTIONS\r\nContent-Length: 0\r\n\r\n",
		requestURI, conn.LocalAddr(), token, token, requestURI, callID)
	if _, err := conn.Write([]byte(request)); err != nil {
		return nil, err
	}
	var buf [4096]byte
	n, err := conn.Read(buf[:])
	if err != nil {
		return nil, err
	}
	return parseResponse(buf[:n], callID)
}

func parseResponse(packet []byte, callID string) (map[string]string, error) {
	headers, _, complete := strings.Cut(string(packet), "\r\n\r\n")
	lines := strings.Split(headers, "\r\n")
	if !complete || !strings.HasPrefix(lines[0], "SIP/2.0 200 ") {
		return nil, errors.New("unexpected SIP response")
	}
	states := make(map[string]string)
	matched := false
	for _, line := range lines[1:] {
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
		case strings.EqualFold(name, "X-Luminor-Trunk-Probe"):
			fields := strings.Fields(value)
			if len(fields) != 2 || !probeID.MatchString(fields[0]) || len(states) >= 32 {
				return nil, errors.New("invalid SIP probe observation")
			}
			if _, duplicate := states[fields[0]]; duplicate {
				return nil, errors.New("duplicate SIP probe observation")
			}
			switch fields[1] {
			case "up", "down", "pending":
				states[fields[0]] = fields[1]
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
