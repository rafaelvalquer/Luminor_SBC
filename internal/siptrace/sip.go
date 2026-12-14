package siptrace

import (
	"bytes"
	"strconv"
)

type parsedSIP struct {
	method         string
	status         *int16
	callID, branch []byte
	fromTag, toTag []byte
	cseq           int64
	initial        bool
}

func decodeSIP(payload []byte) (parsedSIP, bool) {
	var result parsedSIP
	headers, _, ok := bytes.Cut(payload, []byte("\r\n\r\n"))
	if !ok {
		return result, false
	}
	start, rest, ok := bytes.Cut(headers, []byte("\r\n"))
	if !ok || len(start) > 4096 {
		return result, false
	}
	first, tail, ok := bytes.Cut(start, []byte{' '})
	second, third, hasThird := bytes.Cut(tail, []byte{' '})
	if !ok || len(second) == 0 {
		return result, false
	}
	response := bytes.Equal(first, []byte("SIP/2.0"))
	if response {
		status, err := strconv.ParseInt(string(second), 10, 16)
		if len(second) != 3 || err != nil || status < 100 || status > 699 {
			return result, false
		}
		code := int16(status)
		result.status = &code
	} else if !hasThird || !bytes.Equal(third, []byte("SIP/2.0")) || !validMethod(first) {
		return result, false
	}
	var cseq, to, from []byte
	var watched bool
	for len(rest) > 0 {
		var line []byte
		line, rest, _ = bytes.Cut(rest, []byte("\r\n"))
		if len(line) == 0 || len(line) > 8192 || bytes.ContainsAny(line, "\r\n\x00") {
			return result, false
		}
		if line[0] == ' ' || line[0] == '\t' {
			if watched {
				return result, false
			}
			continue
		}
		name, value, found := bytes.Cut(line, []byte{':'})
		name = bytes.TrimSpace(name)
		value = bytes.TrimSpace(value)
		if !found || len(name) == 0 {
			return result, false
		}
		watched = true
		switch {
		case bytes.EqualFold(name, []byte("Call-ID")) || bytes.EqualFold(name, []byte("i")):
			if result.callID != nil || len(value) == 0 || len(value) > 512 || !visibleASCII(value) {
				return result, false
			}
			result.callID = value
		case bytes.EqualFold(name, []byte("Via")) || bytes.EqualFold(name, []byte("v")):
			if result.branch == nil {
				via, _, _ := bytes.Cut(value, []byte{','})
				branch, found := parameter(via, "branch")
				if !found || len(branch) == 0 || len(branch) > 256 || !visibleASCII(branch) {
					return result, false
				}
				result.branch = branch
			}
		case bytes.EqualFold(name, []byte("CSeq")):
			if cseq != nil || len(value) == 0 {
				return result, false
			}
			cseq = value
		case bytes.EqualFold(name, []byte("To")) || bytes.EqualFold(name, []byte("t")):
			if to != nil || len(value) == 0 {
				return result, false
			}
			to = value
		case bytes.EqualFold(name, []byte("From")) || bytes.EqualFold(name, []byte("f")):
			if from != nil || len(value) == 0 {
				return result, false
			}
			from = value
		default:
			watched = false
		}
	}
	if result.callID == nil || result.branch == nil || cseq == nil || to == nil || from == nil {
		return result, false
	}
	fields := bytes.Fields(cseq)
	if len(fields) != 2 || !validMethod(fields[1]) || (!response && !bytes.Equal(first, fields[1])) {
		return result, false
	}
	for _, b := range fields[0] {
		if b < '0' || b > '9' {
			return result, false
		}
	}
	sequence, err := strconv.ParseInt(string(fields[0]), 10, 32)
	if err != nil {
		return result, false
	}
	toTag, tagged := parameter(to, "tag")
	fromTag, _ := parameter(from, "tag")
	if validTag(toTag) && validTag(fromTag) {
		result.toTag, result.fromTag = toTag, fromTag
	}
	result.cseq, result.method = sequence, knownMethod(fields[1])
	result.initial = !response && result.method == "INVITE" && !tagged
	return result, true
}

func knownMethod(method []byte) string {
	switch string(method) {
	case "INVITE", "ACK", "BYE", "CANCEL", "OPTIONS", "REGISTER", "PRACK", "SUBSCRIBE", "NOTIFY", "PUBLISH", "INFO", "REFER", "MESSAGE", "UPDATE":
		return string(method)
	default:
		return "OTHER"
	}
}

func validTag(value []byte) bool {
	return len(value) > 0 && len(value) <= 256 && visibleASCII(value)
}

// Ignore delimiter spellings inside display names, quoted values and URIs.
func parameter(value []byte, name string) ([]byte, bool) {
	start := -1
	var quoted, escaped, address bool
	for i, b := range value {
		switch {
		case escaped:
			escaped = false
		case b == '\\' && quoted:
			escaped = true
		case b == '"':
			quoted = !quoted
		case quoted:
		case b == '<':
			address = true
		case b == '>':
			address = false
		case b == ';' && !address:
			if start >= 0 {
				if parameter, ok := matchParameter(value[start:i], name); ok {
					return parameter, true
				}
			}
			start = i + 1
		}
	}
	if start >= 0 {
		return matchParameter(value[start:], name)
	}
	return nil, false
}

func matchParameter(raw []byte, name string) ([]byte, bool) {
	key, value, _ := bytes.Cut(raw, []byte{'='})
	return bytes.TrimSpace(value), bytes.EqualFold(bytes.TrimSpace(key), []byte(name))
}

func validMethod(method []byte) bool {
	if len(method) == 0 || len(method) > 32 || method[0] < 'A' || method[0] > 'Z' {
		return false
	}
	for _, b := range method[1:] {
		if (b < 'A' || b > 'Z') && (b < '0' || b > '9') && !bytes.ContainsRune([]byte("._!%*+`'~-"), rune(b)) {
			return false
		}
	}
	return true
}

func visibleASCII(value []byte) bool {
	for _, b := range value {
		if b <= ' ' || b > '~' {
			return false
		}
	}
	return true
}
