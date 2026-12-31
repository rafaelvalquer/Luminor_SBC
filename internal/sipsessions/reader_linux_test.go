package sipsessions

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func startInventorySocket(t *testing.T) (*Reader, *net.UnixConn) {
	t.Helper()
	directory, err := os.MkdirTemp("", "sip-inventory-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(directory) })
	path := filepath.Join(directory, "engine.sock")
	socket, err := net.ListenUnixgram("unixgram", &net.UnixAddr{Name: path, Net: "unixgram"})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = socket.Close() })
	if err := socket.SetDeadline(time.Now().Add(3 * time.Second)); err != nil {
		t.Fatal(err)
	}
	return &Reader{socket: path}, socket
}

func respondInventory(socket *net.UnixConn, want Query, response string) error {
	requestBytes := make([]byte, 1024)
	n, replyTo, err := socket.ReadFromUnix(requestBytes)
	if err != nil {
		return err
	}
	var request rpcRequest
	if err := json.Unmarshal(requestBytes[:n], &request); err != nil {
		return err
	}
	if request.Version != rpcVersion || request.ID != rpcRequestID || request.Method != nativeMethod ||
		request.Params.Limit != want.Limit || request.Params.Cursor != want.Cursor ||
		replyTo == nil || !strings.HasPrefix(replyTo.Name, "@luminor-sip-inventory-") {
		return fmt.Errorf("unexpected inventory request or reply address: %+v, %v", request, replyTo)
	}
	_, err = socket.WriteToUnix([]byte(response), replyTo)
	return err
}

func TestInventoryReadPage(t *testing.T) {
	const emptyPage = `{"jsonrpc":"2.0","id":1,"result":{"version":1,"legs":[],"next_cursor":"next"}}`
	const callLeg = `{"call_key":"one","call_id":"ingress@lab","direction":"ingress","from_tag":"from","to_tag":"to","state":"confirmed","from_uri":"sip:101@lab","to_uri":"sip:102@lab","age_seconds":2}`
	const expired = `{"jsonrpc":"2.0","id":1,"error":{"code":409,"message":"Restart from the first page"}}`
	query := Query{Limit: 2, Cursor: "first"}
	for _, tc := range []struct {
		name, reply string
		query       Query
		wantErr     error
		wantLegs    int
	}{
		{name: "sparse page", reply: emptyPage, query: query},
		{name: "page with a confirmed leg", reply: strings.Replace(emptyPage, `"legs":[]`, `"legs":[`+callLeg+`]`, 1), query: query, wantLegs: 1},
		{name: "generation changed", reply: expired, query: query, wantErr: ErrCursorExpired},
		{name: "conflict without cursor", reply: expired, query: Query{Limit: 2}, wantErr: errInventoryRefused},
		{name: "wrong version", reply: strings.Replace(emptyPage, `"2.0"`, `"1.0"`, 1), query: query, wantErr: errInvalidReply},
		{name: "wrong id", reply: strings.Replace(emptyPage, `"id":1`, `"id":2`, 1), query: query, wantErr: errInvalidReply},
		{name: "missing result", reply: `{"jsonrpc":"2.0","id":1}`, query: query, wantErr: errInvalidReply},
		{name: "missing cursor", reply: strings.Replace(emptyPage, `,"next_cursor":"next"`, "", 1), query: query, wantErr: errInvalidReply},
		{name: "cursor did not advance", reply: strings.Replace(emptyPage, `"next"`, `"first"`, 1), query: query, wantErr: errInvalidReply},
		{name: "mixed result and error", reply: strings.Replace(emptyPage, `"result":`, `"error":{"code":409},"result":`, 1), query: query, wantErr: errInvalidReply},
		{name: "truncated datagram", reply: emptyPage + strings.Repeat(" ", nativeReplySize-len(emptyPage)+1), query: query, wantErr: errInvalidReply},
	} {
		t.Run(tc.name, func(t *testing.T) {
			reader, socket := startInventorySocket(t)
			server := make(chan error, 1)
			go func() { server <- respondInventory(socket, tc.query, tc.reply) }()
			page, err := reader.ReadPage(t.Context(), tc.query)
			if serverErr := <-server; serverErr != nil {
				t.Fatal(serverErr)
			}
			if !errors.Is(err, tc.wantErr) {
				t.Fatalf("error = %v, expected %v", err, tc.wantErr)
			}
			if tc.wantErr == nil && (page.Version != 1 || page.Legs == nil || len(page.Legs) != tc.wantLegs || page.NextCursor != "next") {
				t.Fatalf("invalid page: %+v", page)
			}
		})
	}
}

func TestInventoryReadPageDeadline(t *testing.T) {
	reader, socket := startInventorySocket(t)
	finished := make(chan error, 1)
	go func() {
		_, err := reader.ReadPage(t.Context(), Query{Limit: 1})
		finished <- err
	}()
	if _, _, err := socket.ReadFromUnix(make([]byte, 1024)); err != nil {
		t.Fatal(err)
	}
	select {
	case err := <-finished:
		if !errors.Is(err, context.DeadlineExceeded) && !errors.Is(err, os.ErrDeadlineExceeded) {
			t.Fatalf("silent engine returned %v", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("silent engine exceeded the transport deadline")
	}
}

func TestInventoryReadPageBackpressureAndCancellation(t *testing.T) {
	reader, socket := startInventorySocket(t)
	query := Query{Limit: 1}
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	finished := make(chan error, 1)
	go func() {
		_, err := reader.ReadPage(ctx, query)
		finished <- err
	}()
	if _, _, err := socket.ReadFromUnix(make([]byte, 1024)); err != nil {
		t.Fatal(err)
	}
	if _, err := reader.ReadPage(t.Context(), query); !errors.Is(err, errInventoryBusy) {
		t.Fatalf("concurrent request did not get backpressure: %v", err)
	}
	cancel()
	if err := <-finished; !errors.Is(err, context.Canceled) {
		t.Fatalf("cancelled read got %v", err)
	}
	server := make(chan error, 1)
	go func() {
		server <- respondInventory(socket, query, `{"jsonrpc":"2.0","id":1,"result":{"version":1,"legs":[],"next_cursor":""}}`)
	}()
	page, err := reader.ReadPage(t.Context(), query)
	if serverErr := <-server; serverErr != nil {
		t.Fatal(serverErr)
	}
	if err != nil || page.Legs == nil || page.NextCursor != "" {
		t.Fatalf("read after release = %+v, %v", page, err)
	}
}
