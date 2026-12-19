package main

import (
	"slices"
	"testing"
)

func TestCodecCapabilities(t *testing.T) {
	const data = `
                PCMA: fully supported
               QCELP: supported for decoding only
                Only: supported for encoding only
               audio: codec supported but lacks RTP definition
                 EVS: not supported
                PCMA: not supported
              codec!: fully supported
     unknown wording: supported
`
	all, available := parseCodecCapabilities(data)
	expected := []codecCapability{
		{"PCMA", "encode_decode"},
		{"QCELP", "decode_only"},
		{"Only", "encode_only"},
		{"audio", "no_rtp_definition"},
		{"EVS", "unsupported"},
	}
	if !slices.Equal(all, expected) || !slices.Equal(available, []string{"PCMA"}) {
		t.Fatalf("capabilities=%+v, available=%v", all, available)
	}
}
