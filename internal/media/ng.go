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

type Statistics struct {
	Sessions         uint64       `json:"sessions"`
	TranscodedMedia  uint64       `json:"transcoded_media"`
	PacketsPerSecond uint64       `json:"packets_per_second"`
	BytesPerSecond   uint64       `json:"bytes_per_second"`
	RelayedPackets   uint64       `json:"relayed_packets"`
	RelayErrors      uint64       `json:"relay_errors"`
	RejectedSessions uint64       `json:"rejected_sessions"`
	StandardTotals   *RelayTotals `json:"standard_totals,omitempty"`
}

// RelayTotals are counters tied to the lifetime of an individual relay.
type RelayTotals struct {
	RelayedPackets   uint64 `json:"relayed_packets"`
	RelayErrors      uint64 `json:"relay_errors"`
	RejectedSessions uint64 `json:"rejected_sessions"`
}

type ngReply struct {
	Result     string          `json:"result"`
	Calls      []string        `json:"calls"`
	Statistics json.RawMessage `json:"statistics"`
	Tags       json.RawMessage `json:"tags"`
}

func ReadStatistics(ctx context.Context) (Statistics, error) {
	stats, _, err := ReadStatisticsSample(ctx)
	return stats, err
}

// ReadStatisticsSample exposes the existing bounded response for read-only diagnostics.
// A valid response remains available when its legacy aggregate cannot be decoded.
func ReadStatisticsSample(ctx context.Context) (Statistics, json.RawMessage, error) {
	return readStatisticsAt(ctx, controlAddress)
}

// ReadStatisticsLoopback samples a locally verified RTPengine NG endpoint.
func ReadStatisticsLoopback(ctx context.Context, port uint16) (Statistics, json.RawMessage, error) {
	return readStatisticsAt(ctx, fmt.Sprintf("127.0.0.1:%d", port))
}

func readStatisticsAt(ctx context.Context, address string) (Statistics, json.RawMessage, error) {
	reply, err := requestAt(ctx, address, "statistics", "ok", 0)
	if err != nil {
		return Statistics{}, nil, err
	}
	stats, err := decodeStatistics(reply.Statistics)
	return stats, reply.Statistics, err
}

func decodeStatistics(data json.RawMessage) (Statistics, error) {
	var stats struct {
		Current struct {
			Sessions         *uint64 `json:"sessionstotal"`
			TranscodedMedia  *uint64 `json:"transcodedmedia"`
			PacketsPerSecond *uint64 `json:"packetrate"`
			BytesPerSecond   *uint64 `json:"byterate"`
		} `json:"currentstatistics"`
		Total struct {
			RelayedPackets   *uint64 `json:"relayedpackets"`
			RelayErrors      *uint64 `json:"relayedpacketerrors"`
			RejectedSessions *uint64 `json:"rejectedsessions"`
		} `json:"totalstatistics"`
	}
	if err := json.Unmarshal(data, &stats); err != nil {
		return Statistics{}, fmt.Errorf("decode RTPengine statistics: %w", err)
	}
	current, total := stats.Current, stats.Total
	if current.Sessions == nil || current.TranscodedMedia == nil || current.PacketsPerSecond == nil ||
		current.BytesPerSecond == nil || total.RelayedPackets == nil || total.RelayErrors == nil ||
		total.RejectedSessions == nil {
		return Statistics{}, errors.New("RTPengine returned incomplete statistics")
	}
	return Statistics{
		Sessions:         *current.Sessions,
		TranscodedMedia:  *current.TranscodedMedia,
		PacketsPerSecond: *current.PacketsPerSecond,
		BytesPerSecond:   *current.BytesPerSecond,
		RelayedPackets:   *total.RelayedPackets,
		RelayErrors:      *total.RelayErrors,
		RejectedSessions: *total.RejectedSessions,
	}, nil
}

func Ping(ctx context.Context) error {
	_, err := request(ctx, "ping", "pong", 0)
	return err
}

func PingLoopback(ctx context.Context, port uint16) error {
	_, err := requestAt(ctx, fmt.Sprintf("127.0.0.1:%d", port), "ping", "pong", 0)
	return err
}

func List(ctx context.Context) (SessionList, error) {
	return listAt(ctx, controlAddress)
}

func listAt(ctx context.Context, address string) (SessionList, error) {
	reply, err := requestAt(ctx, address, "list", "ok", ListLimit)
	if err != nil {
		return SessionList{}, err
	}
	if reply.Calls == nil {
		return SessionList{}, errors.New("RTPengine did not return a session list")
	}
	return SessionList{Calls: reply.Calls, Limit: ListLimit, LimitReached: len(reply.Calls) >= ListLimit}, nil
}

func request(ctx context.Context, command, expected string, limit int) (ngReply, error) {
	return requestAt(ctx, controlAddress, command, expected, limit)
}

type ngRequest struct {
	Command string `json:"command"`
	Limit   int    `json:"limit,omitempty"`
	CallID  string `json:"call-id,omitempty"`
}

func requestAt(ctx context.Context, address, command, expected string, limit int) (ngReply, error) {
	return exchange(ctx, address, expected, ngRequest{Command: command, Limit: limit})
}

func exchange(ctx context.Context, address, expected string, input ngRequest) (ngReply, error) {
	var random [12]byte
	if _, err := rand.Read(random[:]); err != nil {
		return ngReply{}, err
	}
	cookie := hex.EncodeToString(random[:])
	payload, err := json.Marshal(input)
	if err != nil {
		return ngReply{}, err
	}
	dialer := net.Dialer{Timeout: time.Second}
	connection, err := dialer.DialContext(ctx, "udp4", address)
	if err != nil {
		return ngReply{}, err
	}
	defer connection.Close()
	stop := context.AfterFunc(ctx, func() { _ = connection.Close() })
	defer stop()
	deadline := time.Now().Add(time.Second)
	if contextDeadline, ok := ctx.Deadline(); ok && contextDeadline.Before(deadline) {
		deadline = contextDeadline
	}
	if err := connection.SetDeadline(deadline); err != nil {
		return ngReply{}, err
	}
	if _, err := connection.Write(append([]byte(cookie+" "), payload...)); err != nil {
		return ngReply{}, err
	}
	packet := make([]byte, 65535)
	size, err := connection.Read(packet)
	if err != nil {
		return ngReply{}, err
	}
	receivedCookie, data, ok := bytes.Cut(packet[:size], []byte(" "))
	if !ok || string(receivedCookie) != cookie {
		return ngReply{}, errors.New("RTPengine reply cookie did not match")
	}
	var reply ngReply
	if err := json.Unmarshal(data, &reply); err != nil {
		return ngReply{}, fmt.Errorf("decode RTPengine reply: %w", err)
	}
	if reply.Result != expected {
		return ngReply{}, fmt.Errorf("RTPengine rejected %s or returned an unexpected result", input.Command)
	}
	return reply, nil
}
