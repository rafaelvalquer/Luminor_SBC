package sipmetrics

import (
	"fmt"
	"strings"
	"testing"
)

func TestParseOpenSIPSMetrics(t *testing.T) {
	var exposition strings.Builder
	for _, metric := range transactionMetrics {
		name := "opensips_" + metric.Group + "_" + metric.Native
		fmt.Fprintf(&exposition, "# TYPE %s %s\n%s 9007199254740993\n", name, metric.Kind, name)
	}
	input := exposition.String()
	sample, err := parse(strings.NewReader(input))
	if err != nil || !sample.Complete() || sample["uas_transactions_total"] != 9007199254740993 {
		t.Fatalf("invalid sample %v, %v", sample, err)
	}
	for _, test := range []struct{ name, body string }{
		{"missing", input[strings.Index(input, "# TYPE opensips_tm_UAC_transactions"):]},
		{"duplicate", input + "opensips_tm_UAS_transactions 1\n"},
		{"other metric", input + "opensips_core_rcv_requests 1\n"},
		{"label", strings.Replace(input, "opensips_tm_UAS_transactions 900", `opensips_tm_UAS_transactions{callid="test"} 900`, 1)},
		{"timestamp", strings.Replace(input, " 9007199254740993\n", " 9007199254740993 1\n", 1)},
		{"bad type", strings.Replace(input, "inuse_transactions gauge", "inuse_transactions counter", 1)},
		{"negative", strings.Replace(input, " 9007", " -9007", 1)},
		{"too long", input + strings.Repeat("\n", maxExposition)},
	} {
		t.Run(test.name, func(t *testing.T) {
			if sample, err := parse(strings.NewReader(test.body)); err == nil || sample != nil {
				t.Fatal("unexpected sample accepted")
			}
		})
	}
}

func TestOptionalMetricGroupsMustBeComplete(t *testing.T) {
	encode := func(metrics []Metric) string {
		var exposition strings.Builder
		for _, metric := range metrics {
			name := "opensips_" + metric.Group + "_" + metric.Native
			fmt.Fprintf(&exposition, "# TYPE %s %s\n%s 0\n", name, metric.Kind, name)
		}
		return exposition.String()
	}
	tm, intake, routing := encode(transactionMetrics[:]), encode(intakeMetrics[:]), encode(routingMetrics[:])
	nativeMedia := mediaObservationMetrics
	for i := range nativeMedia {
		nativeMedia[i].Kind = "gauge"
	}
	media := encode(nativeMedia[:])
	for _, test := range []struct {
		body string
		size int
	}{
		{tm, len(transactionMetrics)},
		{tm + intake, len(transactionMetrics) + len(intakeMetrics)},
		{tm + routing, len(transactionMetrics) + len(routingMetrics)},
		{tm + media, len(transactionMetrics) + len(mediaObservationMetrics)},
		{tm + intake + routing, maxMetrics - len(mediaObservationMetrics)},
		{tm + intake + routing + media, maxMetrics},
	} {
		if sample, err := parse(strings.NewReader(test.body)); err != nil || !sample.Complete() || len(sample) != test.size {
			t.Fatalf("complete SIP sample rejected: %v, %v", sample, err)
		}
	}
	for _, partial := range []string{
		intake + routing,
		media,
		tm + encode(nativeMedia[1:]),
		tm + encode(mediaObservationMetrics[:]),
		tm + encode(intakeMetrics[:len(intakeMetrics)-1]) + routing,
		tm + intake + encode(routingMetrics[1:]),
		tm + routing + "# TYPE opensips_core_rcv_requests counter\n",
		tm + strings.Replace(routing, "routing_setup_bin_1ms counter", "routing_setup_bin_1ms gauge", 1),
	} {
		if sample, err := parse(strings.NewReader(partial)); err == nil || sample != nil {
			t.Fatal("partial SIP statistics groups accepted")
		}
	}
}
