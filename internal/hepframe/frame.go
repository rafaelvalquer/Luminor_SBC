package hepframe

import (
	"bytes"
	"encoding/binary"
	"errors"
)

const MaxDatagram = 32 << 10

var ErrInvalid = errors.New("invalid HEP3 datagram")

// Decode returns views of the standard chunks in a bounded HEP3 datagram.
// Callers must consume these views before reusing the input buffer.
func Decode(packet []byte) ([18][]byte, error) {
	return DecodeWithOverhead(packet, 0)
}

// DecodeWithOverhead permits room for a small, caller-validated metadata extension.
// The caller must verify that bytes beyond MaxDatagram belong to that extension.
func DecodeWithOverhead(packet []byte, overhead uint16) ([18][]byte, error) {
	var chunks [18][]byte
	if len(packet) < 6 || len(packet) > MaxDatagram+int(overhead) || !bytes.Equal(packet[:4], []byte("HEP3")) ||
		int(binary.BigEndian.Uint16(packet[4:6])) != len(packet) {
		return chunks, ErrInvalid
	}
	for offset := 6; offset < len(packet); {
		if len(packet)-offset < 6 {
			return chunks, ErrInvalid
		}
		vendor := binary.BigEndian.Uint16(packet[offset:])
		kind := binary.BigEndian.Uint16(packet[offset+2:])
		size := int(binary.BigEndian.Uint16(packet[offset+4:]))
		if size < 6 || size > len(packet)-offset {
			return chunks, ErrInvalid
		}
		if vendor == 0 && kind > 0 && int(kind) < len(chunks) {
			if chunks[kind] != nil || kind == 16 {
				return chunks, ErrInvalid
			}
			chunks[kind] = packet[offset+6 : offset+size]
		}
		offset += size
	}
	return chunks, nil
}
