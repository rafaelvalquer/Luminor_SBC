package media

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestDecodeSessionAudioCodecs(t *testing.T) {
	data := json.RawMessage(`{
		"z-marker-tag": {"medias":[
			{"index":1,"type":"audio","codec":"G729/8000","streams":[{"endpoint":{"address":"192.0.2.7"}}]},
			{"index":2,"type":"video","codec":"H264/90000"}
		]},
		"a-marker-tag": {"medias":[
			{"index":1,"type":"audio","codec":"PCMA/8000"},
			{"index":2,"type":"audio","codec":"insecure\u001b"},
			{"index":3,"type":"audio"}
		]}
	}`)
	got, err := decodeSessionAudioCodecs(data)
	if err != nil || len(got) != 4 {
		t.Fatalf("unexpected projection: %v / %v", got, err)
	}
	if got[0].Leg != 1 || got[0].MediaIndex != 1 || got[0].Codec == nil || *got[0].Codec != "PCMA/8000" ||
		got[1].Codec != nil || got[2].Codec != nil ||
		got[3].Leg != 2 || got[3].MediaIndex != 1 || got[3].Codec == nil || *got[3].Codec != "G729/8000" {
		t.Fatalf("unexpected media rows: %+v", got)
	}
	wire, err := json.Marshal(got)
	if err != nil || strings.Contains(string(wire), "marker") || strings.Contains(string(wire), "192.0.2.7") {
		t.Fatalf("unexpected JSON fields: %s / %v", wire, err)
	}
}

func TestSessionAudioCodecBoundary(t *testing.T) {
	for _, invalid := range []string{"", "line\nbreak", "with space", "x\xff", strings.Repeat("a", 257)} {
		if ValidCallID(invalid) {
			t.Fatalf("accepted invalid ID %q", invalid)
		}
	}
	if !ValidCallID("call-42@192.0.2.7") {
		t.Fatal("valid Call-ID rejected")
	}
	if _, err := decodeSessionAudioCodecs(json.RawMessage(`{}`)); err == nil {
		t.Fatal("sample without legs accepted")
	}
	if got, err := decodeSessionAudioCodecs(json.RawMessage(`{"leg":{"medias":[]}}`)); err != nil || got == nil || len(got) != 0 {
		t.Fatalf("valid session without audio must give empty evidence: %v / %v", got, err)
	}
}
