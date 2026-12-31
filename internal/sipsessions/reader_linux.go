package sipsessions

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"net"
	"sync"
	"syscall"
	"time"
	"unicode/utf8"
)

const (
	nativeSocket    = "/run/luminor-sip-inventory/engine.sock"
	nativeMethod    = "luminor_sip_sessions_page"
	nativeTimeout   = 500 * time.Millisecond
	nativeReplySize = 65457
	rpcVersion      = "2.0"
	rpcRequestID    = 1
)

var (
	ErrCursorExpired    = errors.New("SIP inventory cursor expired")
	errInvalidReply     = errors.New("invalid SIP inventory response")
	errInventoryBusy    = errors.New("SIP inventory busy")
	errInventoryRefused = errors.New("SIP inventory request refused")
)

type Reader struct {
	socket string
	slot   sync.Mutex
}

func NewReader() *Reader {
	return &Reader{socket: nativeSocket}
}

type rpcParams struct {
	Limit  int    `json:"limit"`
	Cursor string `json:"cursor,omitempty"`
}

type rpcRequest struct {
	Version string    `json:"jsonrpc"`
	ID      int       `json:"id"`
	Method  string    `json:"method"`
	Params  rpcParams `json:"params"`
}

func (r *Reader) ReadPage(ctx context.Context, q Query) (Page, error) {
	if err := q.Validate(); err != nil {
		return Page{}, err
	}
	if err := ctx.Err(); err != nil {
		return Page{}, err
	}
	if !r.slot.TryLock() {
		return Page{}, errInventoryBusy
	}
	defer r.slot.Unlock()

	ctx, cancel := context.WithTimeout(ctx, nativeTimeout)
	defer cancel()
	// The reply returns to a fresh abstract address on the connected Unix socket.
	// The engine does not need to traverse or write to the agent's runtime directory.
	dialer := net.Dialer{LocalAddr: &net.UnixAddr{Name: "@luminor-sip-inventory-" + rand.Text(), Net: "unixgram"}}
	conn, err := dialer.DialContext(ctx, "unixgram", r.socket)
	if err != nil {
		return Page{}, err
	}
	defer conn.Close()
	stop := context.AfterFunc(ctx, func() { _ = conn.Close() })
	defer stop()
	deadline, _ := ctx.Deadline()
	if err := conn.SetDeadline(deadline); err != nil {
		return Page{}, err
	}
	request, err := json.Marshal(rpcRequest{
		Version: rpcVersion,
		ID:      rpcRequestID,
		Method:  nativeMethod,
		Params:  rpcParams{Limit: q.Limit, Cursor: q.Cursor},
	})
	if err != nil {
		return Page{}, err
	}
	if _, err := conn.Write(request); err != nil {
		return Page{}, err
	}

	reply := make([]byte, nativeReplySize)
	n, _, flags, _, err := conn.(*net.UnixConn).ReadMsgUnix(reply, nil)
	if ctx.Err() != nil {
		return Page{}, ctx.Err()
	}
	if err != nil {
		return Page{}, err
	}
	if flags&(syscall.MSG_TRUNC|syscall.MSG_CTRUNC) != 0 {
		return Page{}, errInvalidReply
	}
	return decodeReply(q, reply[:n])
}

func decodeReply(q Query, reply []byte) (Page, error) {
	var response struct {
		Version string          `json:"jsonrpc"`
		ID      int             `json:"id"`
		Result  json.RawMessage `json:"result"`
		Error   *struct {
			Code int `json:"code"`
		} `json:"error"`
	}
	if !utf8.Valid(reply) || json.Unmarshal(reply, &response) != nil || response.Version != rpcVersion || response.ID != rpcRequestID {
		return Page{}, errInvalidReply
	}
	if response.Error != nil {
		if response.Result != nil {
			return Page{}, errInvalidReply
		}
		if response.Error.Code == 409 && q.Cursor != "" {
			return Page{}, ErrCursorExpired
		}
		return Page{}, errInventoryRefused
	}
	var page Page
	if json.Unmarshal(response.Result, &page) != nil || !page.ValidFor(q) {
		return Page{}, errInvalidReply
	}
	return page, nil
}
