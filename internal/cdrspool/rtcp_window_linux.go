//go:build linux

package cdrspool

import (
	"regexp"
	"strconv"
	"strings"

	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

const (
	rtcpWindowLineSize = 768 // LUMINOR_MEDIA_LINE_SIZE in OpenSIPS, including LF and NUL.
	rtcpWindowMaxUS    = 253402300799999999
)

var rtcpWindowBranch = regexp.MustCompile(`^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$`)

type rtcpWindowIdentity struct {
	node, boot, call, session, branch, generation string
	attempt                                       uint32
}

type rtcpWindowReceipt struct {
	identity                   rtcpWindowIdentity
	kind                       string
	epoch, next, created, time int64
	ingress, egress, sequence  uint32
}

// parseRTCPWindowLine accepts an LF-delimited W1 or W2 record after the caller removes
// LF and authenticates its journal source. It rejects noncanonical numbers.
func parseRTCPWindowLine(line []byte, node string) (rtcpWindowReceipt, error) {
	if len(line) > rtcpWindowLineSize-2 {
		return rtcpWindowReceipt{}, ErrInvalid
	}
	f := strings.Split(string(line), "|")
	sequenced := len(f) == 16 && f[0] == "w2"
	if (!sequenced && (len(f) != 15 || f[0] != "w1")) || f[1] != node || !mediatrace.ValidRTCPNode(node) ||
		!eviDigest(f[2], 16) || !eviDigest(f[3], 32) || !eviDigest(f[5], 32) ||
		!eviDigest(f[8], 16) || f[8] == strings.Repeat("0", 32) || f[5] == strings.Repeat("0", 64) ||
		(f[6] != "-" && !rtcpWindowBranch.MatchString(f[6])) {
		return rtcpWindowReceipt{}, ErrInvalid
	}
	var values [7]uint64
	for i, field := range [...]int{4, 9, 10, 11, 12, 13, 14} {
		bits := 63
		if i == 0 || i >= 5 {
			bits = 32
		}
		number, err := strconv.ParseUint(f[field], 10, bits)
		if err != nil || strconv.FormatUint(number, 10) != f[field] {
			return rtcpWindowReceipt{}, ErrInvalid
		}
		values[i] = number
	}
	branch := f[6]
	if branch == "-" {
		branch = ""
	}
	row := rtcpWindowReceipt{
		identity: rtcpWindowIdentity{node: node, boot: f[2], call: f[3], session: f[5], branch: branch, generation: f[8], attempt: uint32(values[0])},
		kind:     f[7], epoch: int64(values[1]), next: int64(values[2]), created: int64(values[3]),
		time: int64(values[4]), ingress: uint32(values[5]), egress: uint32(values[6]),
	}
	if sequenced {
		sequence, err := strconv.ParseUint(f[15], 10, 32)
		if err != nil || sequence == 0 || strconv.FormatUint(sequence, 10) != f[15] {
			return rtcpWindowReceipt{}, ErrInvalid
		}
		row.sequence = uint32(sequence)
	}
	if row.identity.attempt == 0 || row.epoch == 0 || row.time < 1_000_000 || row.time > rtcpWindowMaxUS {
		return rtcpWindowReceipt{}, ErrInvalid
	}
	validCreated := row.created >= 1_000_000 && row.created <= row.time
	switch row.kind {
	case "open":
		if row.next == 0 && validCreated && row.ingress != row.egress {
			return row, nil
		}
	case "cut":
		if row.next > row.epoch && row.created == 0 && row.ingress == 0 && row.egress == 0 {
			return row, nil
		}
	case "close":
		if row.next == 0 && validCreated && row.ingress == 0 && row.egress == 0 {
			return row, nil
		}
	}
	return rtcpWindowReceipt{}, ErrInvalid
}

// coalesceRTCPWindowReceipts requires one complete attempt in journal order
// from a trusted journal. W2 attests continuity from the first receipt the
// producer enumerated. W1 is useful for replay of independently audited captures.
func coalesceRTCPWindowReceipts(rows []rtcpWindowReceipt) ([]rtcpAdmissionBinding, error) {
	if len(rows) < 2 || len(rows)%2 != 0 || len(rows) > maxRTCPAdmissionWindows {
		return nil, ErrInvalid
	}
	first := rows[0]
	for i, row := range rows {
		var expected uint32
		if first.sequence != 0 {
			expected = uint32(i + 1)
		}
		if row.sequence != expected {
			return nil, ErrInvalid
		}
	}
	bindings := make([]rtcpAdmissionBinding, 0, len(rows)/2)
	var lastEnd, lastPending int64
	for i := 0; i < len(rows); i += 2 {
		open, end := rows[i], rows[i+1]
		last := i+2 == len(rows)
		if open.kind != "open" || (!last && end.kind != "cut") || (last && end.kind != "close") ||
			open.identity != first.identity || end.identity != first.identity || open.created != first.created ||
			open.time <= lastEnd || open.epoch <= lastPending || end.epoch != open.epoch || end.time <= open.time ||
			(last && end.created != first.created) {
			return nil, ErrInvalid
		}
		id := open.identity
		bindings = append(bindings, rtcpAdmissionBinding{
			Session: id.session, Boot: id.boot, LogicalCall: id.call, Attempt: id.attempt, NGBranch: id.branch,
			Generation: id.generation, Epoch: open.epoch, CreatedUS: open.created, Ingress: open.ingress,
			Egress: open.egress, StartUS: open.time, EndUS: end.time,
		})
		lastEnd, lastPending = end.time, end.next
	}
	return bindings, nil
}
