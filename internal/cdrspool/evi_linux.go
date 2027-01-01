//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"time"
	"unicode/utf8"
)

const (
	maxEVIDatagram = 4096
	eviEgressLeg   = "egress"
	eviBatchLimit  = 8
)

type eviReceiver struct {
	conn *net.UnixConn
	path string
	uid  uint32
}

func listenEVI(ctx context.Context, path string, uid, gid uint32) (*eviReceiver, error) {
	if !filepath.IsAbs(path) || filepath.Clean(path) != path || uid == 0 || gid == 0 || uid == ^uint32(0) || gid == ^uint32(0) {
		return nil, ErrInvalid
	}
	parent := filepath.Dir(path)
	info, err := os.Lstat(parent)
	if err != nil {
		return nil, err
	}
	if (info.Mode() != os.ModeDir|0700 && info.Mode() != os.ModeDir|0750) ||
		info.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) {
		return nil, errors.New("EVI directory must belong to the spool UID and disallow group writes")
	}
	if info.Mode().Perm() == 0750 && info.Sys().(*syscall.Stat_t).Gid != gid {
		return nil, errors.New("EVI directory group differs from the configured writer group")
	}

	listener := net.ListenConfig{
		Control: func(_, _ string, fd syscall.RawConn) error {
			var optionErr error
			err := fd.Control(func(value uintptr) {
				optionErr = syscall.SetsockoptInt(int(value), syscall.SOL_SOCKET, syscall.SO_PASSCRED, 1)
			})
			return errors.Join(err, optionErr)
		},
	}
	packet, err := listener.ListenPacket(ctx, "unixgram", path)
	if err != nil {
		return nil, err
	}
	receiver := &eviReceiver{conn: packet.(*net.UnixConn), path: path, uid: uid}
	fail := func(err error) (*eviReceiver, error) {
		return nil, errors.Join(err, receiver.close())
	}
	if err := os.Chown(path, -1, int(gid)); err != nil {
		return fail(err)
	}
	if err := os.Chmod(path, 0660); err != nil {
		return fail(err)
	}
	if info.Mode().Perm() == 0700 {
		if err := os.Chown(parent, -1, int(gid)); err != nil {
			return fail(err)
		}
		if err := os.Chmod(parent, 0750); err != nil {
			return fail(err)
		}
	}
	return receiver, nil
}

func (receiver *eviReceiver) close() error {
	return errors.Join(receiver.conn.Close(), os.Remove(receiver.path))
}

// serve receives one-way EVI notifications and queues them through the same
// durable spool as acknowledged admission. No reply is sent to the engine.
func (receiver *eviReceiver) serve(node string, spool *Spool, batch bool) error {
	var raw syscall.RawConn
	limit := 1
	if batch {
		var err error
		raw, err = receiver.conn.SyscallConn()
		if err != nil {
			return err
		}
		limit = eviBatchLimit
		slog.Info("CDR EVI reception batches enabled", "max_datagrams", limit)
	}
	return serveEVIDatagrams(node, spool, receiver.uid, limit, func(payload, ancillary []byte, wait bool) (int, int, int, error) {
		if wait {
			n, oob, flags, _, err := receiver.conn.ReadMsgUnix(payload, ancillary)
			return n, oob, flags, err
		}
		return readAvailableEVI(raw, payload, ancillary)
	})
}

func serveEVIDatagrams(node string, spool *Spool, uid uint32, limit int, read func([]byte, []byte, bool) (int, int, int, error)) error {
	var payload [maxEVIDatagram]byte
	var records [eviBatchLimit]Event
	ancillary := make([]byte, syscall.CmsgSpace(syscall.SizeofUcred))
	var rejected, persistErrors uint64
	for {
		events := records[:0]
		var readErr error
		for i := 0; i < limit; i++ {
			n, oob, flags, err := read(payload[:], ancillary, i == 0)
			readErr = err
			if readErr != nil {
				if oob > 0 {
					eviSender(ancillary[:oob], uid)
				}
				if i != 0 && (errors.Is(readErr, syscall.EAGAIN) || errors.Is(readErr, syscall.EINTR)) {
					readErr = nil
				}
				break
			}
			trusted := eviSender(ancillary[:oob], uid)
			if trusted && flags&(syscall.MSG_TRUNC|syscall.MSG_CTRUNC) == 0 {
				event, err := parseEVINotification(payload[:n], node)
				if err == nil {
					events = append(events, event)
					continue
				}
			}
			rejected++
			logEVIFailure("EVI datagram rejected", rejected)
		}
		persistErrors += persistEVIWave(spool, events, persistErrors)
		clear(events)
		if readErr != nil {
			return readErr
		}
	}
}

func readAvailableEVI(raw syscall.RawConn, payload, ancillary []byte) (n, oob, flags int, err error) {
	var receiveErr error
	err = raw.Read(func(fd uintptr) bool {
		n, oob, flags, _, receiveErr = syscall.Recvmsg(int(fd), payload, ancillary, syscall.MSG_DONTWAIT|syscall.MSG_CMSG_CLOEXEC)
		// Even EAGAIN or EINTR completes this nonblocking read. The next
		// wave starts with a regular blocking ReadMsgUnix.
		return true
	})
	if err == nil {
		err = receiveErr
	}
	return
}

// A rejected record must not discard other datagrams already removed
// from the socket. Retry the unconfirmed suffix using individual writes.
func persistEVIWave(spool *Spool, events []Event, previousFailures uint64) uint64 {
	if len(events) > 1 {
		confirmed, _ := spool.putBatch(events)
		events = events[confirmed:]
	}
	var failed uint64
	for _, event := range events {
		if err := spool.Put(event); err != nil {
			failed++
			logEVIFailure("EVI record could not be persisted", previousFailures+failed)
		}
	}
	return failed
}

// Keep logs bounded even if an EVI publisher keeps sending invalid events.
func logEVIFailure(message string, count uint64) {
	if count&(count-1) == 0 {
		slog.Warn(message, "total", count)
	}
}

func eviSender(ancillary []byte, uid uint32) bool {
	messages, err := syscall.ParseSocketControlMessage(ancillary)
	if err != nil {
		return false
	}
	var trusted bool
	for i := range messages {
		message := &messages[i]
		if message.Header.Level == syscall.SOL_SOCKET && message.Header.Type == syscall.SCM_RIGHTS {
			// Do not retain descriptors attached to an invalid datagram.
			rights, _ := syscall.ParseUnixRights(message)
			for _, fd := range rights {
				_ = syscall.Close(fd)
			}
			continue
		}
		credentials, err := syscall.ParseUnixCredentials(message)
		trusted = err == nil && credentials.Pid > 0 && credentials.Uid == uid
	}
	return len(messages) == 1 && trusted
}

// Decode only the JSON-RPC envelope and fields used by the projection. The
// optional diagnostics originate from the private prototype and are discarded.
func parseEVINotification(raw []byte, node string) (Event, error) {
	if len(raw) > maxEVIDatagram || !utf8.Valid(raw) {
		return Event{}, ErrInvalid
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	fields, err := eviObject(decoder, 3)
	if err != nil || len(fields) != 3 || decoder.Decode(new(json.RawMessage)) != io.EOF {
		return Event{}, ErrInvalid
	}
	var version, method string
	if json.Unmarshal(fields["jsonrpc"], &version) != nil || version != "2.0" ||
		json.Unmarshal(fields["method"], &method) != nil || method != "E_LUMINOR_P7_CDR" {
		return Event{}, ErrInvalid
	}
	parameters, err := eviObject(json.NewDecoder(bytes.NewReader(fields["params"])), 13)
	if err != nil {
		return Event{}, ErrInvalid
	}
	var value struct {
		Node, Generation, Call, Kind string
		Leg                          string
		Attempt                      uint32
		Sequence                     uint64
		Seconds, Microseconds        int64
		Status                       int16
		Origin                       string
		Worker                       int
		ReceiveSocket                string
	}
	destination := map[string]any{
		"node": &value.Node, "generation": &value.Generation, "call": &value.Call, "kind": &value.Kind,
		"sequence": &value.Sequence, "seconds": &value.Seconds, "microseconds": &value.Microseconds,
		"status": &value.Status, "origin": &value.Origin, "worker": &value.Worker,
		"receive_socket": &value.ReceiveSocket, "leg": &value.Leg, "attempt": &value.Attempt,
	}
	for name, raw := range parameters {
		target, ok := destination[name]
		if !ok || bytes.Equal(raw, []byte("null")) || json.Unmarshal(raw, target) != nil {
			return Event{}, ErrInvalid
		}
	}
	for _, name := range []string{"node", "generation", "call", "kind", "sequence", "seconds", "microseconds", "status"} {
		if _, ok := parameters[name]; !ok {
			return Event{}, ErrInvalid
		}
	}
	if value.Node != node || !eviDigest(value.Generation, 16) || !eviDigest(value.Call, 32) ||
		value.Seconds < 1 || value.Seconds > 253402300799 || value.Microseconds < 0 || value.Microseconds >= 1_000_000 {
		return Event{}, ErrInvalid
	}
	_, hasLeg := parameters["leg"]
	_, hasAttempt := parameters["attempt"]
	if hasLeg != hasAttempt || !validEVIOutcome(value.Kind, value.Sequence, value.Status, value.Leg, value.Attempt) {
		return Event{}, ErrInvalid
	}

	payload, err := json.Marshal(struct {
		ObservedAt  time.Time `json:"observed_at"`
		SIPResponse int16     `json:"sip_response,omitempty"`
	}{time.Unix(value.Seconds, value.Microseconds*1000).UTC(), value.Status})
	if err != nil {
		return Event{}, err
	}
	event := Event{
		Identity: Identity{Node: node, Boot: value.Generation, Call: value.Call, Sequence: value.Sequence},
		Leg:      value.Leg, Attempt: value.Attempt, Kind: value.Kind, CDR: payload,
	}
	// Reserve the diagnostic value on the logical start. Legacy readers
	// already ignore it, and the flatstore row keeps its original shape.
	if pair, ok := strings.CutPrefix(value.ReceiveSocket, "numbers-v1:"); ok {
		origin, destination, valid := strings.Cut(pair, ":")
		if valid && origin != "" && destination != "" {
			if origin != "-" {
				event.OriginNumber = origin
			}
			if destination != "-" {
				event.DestinationNumber = destination
			}
			if !validObservedNumbers(event) {
				event.OriginNumber, event.DestinationNumber = "", ""
			}
		}
	}
	return event, nil
}

// Session events retain sequences 1â€“3. Each numbered egress attempt has
// its own start/end pair so retries and their final responses survive replay.
func validEVIOutcome(kind string, sequence uint64, status int16, leg string, attempt uint32) bool {
	final := status >= 200 && status <= 699
	if leg == "" && attempt == 0 {
		switch kind {
		case cdrStarted:
			return sequence == 1 && status == 0
		case cdrAnswered:
			return sequence == 2 && status >= 200 && status <= 299
		case cdrEnded:
			return sequence == 3 && final
		}
		return false
	}
	if leg != eviEgressLeg || attempt == 0 {
		return false
	}
	start := 2*uint64(attempt) + 2
	switch kind {
	case cdrStarted:
		return sequence == start && status == 0
	case cdrEnded:
		return sequence == start+1 && final
	}
	return false
}

func eviDigest(value string, size int) bool {
	decoded, err := hex.DecodeString(value)
	return err == nil && len(decoded) == size && hex.EncodeToString(decoded) == value
}

func eviObject(decoder *json.Decoder, maxFields int) (map[string]json.RawMessage, error) {
	if token, err := decoder.Token(); err != nil || token != json.Delim('{') {
		return nil, ErrInvalid
	}
	fields := make(map[string]json.RawMessage)
	for decoder.More() {
		token, err := decoder.Token()
		name, ok := token.(string)
		if err != nil || !ok || len(fields) == maxFields {
			return nil, ErrInvalid
		}
		if _, duplicate := fields[name]; duplicate {
			return nil, ErrInvalid
		}
		var raw json.RawMessage
		if err := decoder.Decode(&raw); err != nil {
			return nil, ErrInvalid
		}
		fields[name] = raw
	}
	if token, err := decoder.Token(); err != nil || token != json.Delim('}') {
		return nil, ErrInvalid
	}
	return fields, nil
}
