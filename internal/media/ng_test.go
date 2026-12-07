package media

import (
	"strings"
	"testing"
)

const statisticsSample = `{
	"currentstatistics": {"sessionstotal": 0, "transcodedmedia": 2, "packetrate": 3, "byterate": 4},
	"totalstatistics": {"relayedpackets": 9007199254740993, "relayedpacketerrors": 6, "rejectedsessions": 7},
	"controlstatistics": {"test-only-sentinel": 12}
}`

func TestDecodeStatistics(t *testing.T) {
	got, err := decodeStatistics([]byte(statisticsSample))
	want := Statistics{
		Sessions: 0, TranscodedMedia: 2, PacketsPerSecond: 3, BytesPerSecond: 4,
		RelayedPackets: 9007199254740993, RelayErrors: 6, RejectedSessions: 7,
	}
	if err != nil || got != want {
		t.Fatalf("decodeStatistics() = %+v, %v; want %+v", got, err, want)
	}
}

func TestDecodeStatisticsRejectsUnusableSamples(t *testing.T) {
	for name, data := range map[string]string{
		"missing section": `{"currentstatistics": {}}`,
		"missing counter": strings.Replace(statisticsSample, `, "rejectedsessions": 7`, "", 1),
		"null counter":    strings.Replace(statisticsSample, `"sessionstotal": 0`, `"sessionstotal": null`, 1),
		"string counter":  strings.Replace(statisticsSample, `"sessionstotal": 0`, `"sessionstotal": "0"`, 1),
		"negative count":  strings.Replace(statisticsSample, `"sessionstotal": 0`, `"sessionstotal": -1`, 1),
		"fractional rate": strings.Replace(statisticsSample, `"packetrate": 3`, `"packetrate": 3.5`, 1),
		"overflow":        strings.Replace(statisticsSample, `"sessionstotal": 0`, `"sessionstotal": 18446744073709551616`, 1),
	} {
		t.Run(name, func(t *testing.T) {
			if got, err := decodeStatistics([]byte(data)); err == nil || got != (Statistics{}) {
				t.Fatalf("accepted invalid sample: %+v, %v", got, err)
			}
		})
	}
}
