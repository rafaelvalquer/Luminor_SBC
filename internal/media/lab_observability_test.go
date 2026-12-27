package media

import (
	"math"
	"testing"
)

func TestAggregateStatisticsPreservesSetCounters(t *testing.T) {
	a := Statistics{Sessions: 2, TranscodedMedia: 1, PacketsPerSecond: 13, BytesPerSecond: 780, RelayedPackets: 91, RelayErrors: 2, RejectedSessions: 3}
	b := Statistics{Sessions: 1, TranscodedMedia: 2, PacketsPerSecond: 9, BytesPerSecond: 540, RelayedPackets: 80, RelayErrors: 1, RejectedSessions: 1}
	sets := []labSet{{43, 22230}, {44, 22231}}
	got, err := aggregateStatistics(sets, []Statistics{a, b})
	if err != nil {
		t.Fatal(err)
	}
	want := Statistics{Sessions: 3, TranscodedMedia: 3, PacketsPerSecond: 22, BytesPerSecond: 1320, RelayedPackets: 171, RelayErrors: 3, RejectedSessions: 4}
	if got.Statistics != want || len(got.Instances) != 2 || got.Instances[0] != (InstanceStatistics{43, a}) ||
		got.Instances[1] != (InstanceStatistics{44, b}) {
		t.Fatalf("unexpected aggregate: %+v", got)
	}
	b.RelayedPackets = math.MaxUint64
	if got, err := aggregateStatistics(sets, []Statistics{a, b}); err == nil || got.Instances != nil {
		t.Fatalf("overflow returned statistics: %+v, %v", got, err)
	}
}
