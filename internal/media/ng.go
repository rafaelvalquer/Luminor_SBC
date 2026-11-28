// Package media provides local read-only RTPengine queries.
package media

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"time"
)

const (
	controlAddress = "127.0.0.1:2223"
	ListLimit      = 64
)

type SessionList struct {
	Calls        []string `json:"calls"`
	Limit        int      `json:"limit"`
	LimitReached bool     `json:"limit_reached"`
}

func Ping(ctx context.Context) error {
	_, err := request(ctx, "ping", "pong", 0)
	return err
}

func List(ctx context.Context) (SessionList, error) {
	calls, err := request(ctx, "list", "ok", ListLimit)
	if err != nil {
		return SessionList{}, err
	}
	if calls == nil {
		return SessionList{}, errors.New("RTPengine did not return a session list")
	}
	return SessionList{Calls: calls, Limit: ListLimit, LimitReached: len(calls) >= ListLimit}, nil
}

func request(ctx context.Context, command, expected string, limit int) ([]string, error) {
	var random [12]byte
	if _, err := rand.Read(random[:]); err != nil {
		return nil, err
	}
	cookie := hex.EncodeToString(random[:])
	payload, err := json.Marshal(struct {
		Command string `json:"command"`
		Limit   int    `json:"limit,omitempty"`
	}{command, limit})
	if err != nil {
		return nil, err
	}
	dialer := net.Dialer{Timeout: time.Second}
	connection, err := dialer.DialContext(ctx, "udp4", controlAddress)
	if err != nil {
		return nil, err
	}
	defer connection.Close()
	stop := context.AfterFunc(ctx, func() { _ = connection.Close() })
	defer stop()
	deadline := time.Now().Add(time.Second)
	if contextDeadline, ok := ctx.Deadline(); ok && contextDeadline.Before(deadline) {
		deadline = contextDeadline
	}
	if err := connection.SetDeadline(deadline); err != nil {
		return nil, err
	}
	if _, err := connection.Write(append([]byte(cookie+" "), payload...)); err != nil {
		return nil, err
	}
	packet := make([]byte, 65535)
	size, err := connection.Read(packet)
	if err != nil {
		return nil, err
	}
	receivedCookie, data, ok := bytes.Cut(packet[:size], []byte(" "))
	if !ok || string(receivedCookie) != cookie {
		return nil, errors.New("RTPengine reply cookie did not match")
	}
	var reply struct {
		Result string   `json:"result"`
		Calls  []string `json:"calls"`
	}
	if err := json.Unmarshal(data, &reply); err != nil {
		return nil, fmt.Errorf("decode RTPengine reply: %w", err)
	}
	if reply.Result != expected {
		return nil, fmt.Errorf("RTPengine rejected %s or returned an unexpected result", command)
	}
	return reply.Calls, nil
}
