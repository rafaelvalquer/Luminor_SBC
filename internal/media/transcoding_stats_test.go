package media

import (
	"encoding/json"
	"testing"
)

func TestDecodeTranscodingChains(t *testing.T) {
	valid := json.RawMessage(`[
		{"chain":"PCMA/8000 -> G729/8000","num":0,"packets":200,"bytes":32000,"samples":32000},
		{"chain":"G729/8000 -> PCMA/8000","num":1,"packets":30,"bytes":600,"samples":4800}
	]`)
	rows := DecodeTranscodingChains(valid)
	if len(rows) != 2 || rows[0] != (TranscodingChain{"G729/8000", "PCMA/8000", 1, 30, 600, 4800}) ||
		rows[1] != (TranscodingChain{"PCMA/8000", "G729/8000", 0, 200, 32000, 32000}) {
		t.Fatalf("unexpected projection: %+v", rows)
	}
	if empty := DecodeTranscodingChains(json.RawMessage(`[]`)); empty == nil || len(empty) != 0 {
		t.Fatalf("expected an observed empty sample: %+v", empty)
	}
	for _, wire := range []string{
		`null`,
		`[{"chain":"G729/8000 -> PCMA/8000","num":0,"packets":0,"bytes":0}]`,
		`[{"chain":"G729/8000 -> pcma\u001b","num":0,"packets":0,"bytes":0,"samples":0}]`,
		`[{"chain":"G729/8000 -> PCMA/8000","num":-1,"packets":0,"bytes":0,"samples":0}]`,
	} {
		if got := DecodeTranscodingChains(json.RawMessage(wire)); got != nil {
			t.Fatalf("accepted invalid sample %q: %+v", wire, got)
		}
	}
}
