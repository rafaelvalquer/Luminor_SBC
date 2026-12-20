//go:build linux

package cdrspool

import (
	"slices"
	"strings"
	"testing"
)

func TestRTCPWindowReceipts(t *testing.T) {
	prefix := "w1|node-a|" + strings.Repeat("a", 32) + "|" + strings.Repeat("b", 64) + "|2|" +
		strings.Repeat("c", 64) + "|br2|"
	generation := strings.Repeat("d", 32)
	var rows []rtcpWindowReceipt
	for _, line := range []string{
		"open|" + generation + "|7|0|1000000|1000001|0|4294967295",
		"cut|" + generation + "|7|9|0|1000002|0|0",
		"open|" + generation + "|12|0|1000000|1000003|0|4294967295",
		"close|" + generation + "|12|0|1000000|1000004|0|0",
	} {
		row, err := parseRTCPWindowLine([]byte(prefix+line), "node-a")
		if err != nil {
			t.Fatal(err)
		}
		rows = append(rows, row)
	}
	got, err := coalesceRTCPWindowReceipts(rows)
	if err != nil || len(got) != 2 || got[0].Epoch != 7 || got[0].StartUS != 1000001 || got[0].EndUS != 1000002 ||
		got[1].Epoch != 12 || got[1].StartUS != 1000003 || got[1].EndUS != 1000004 || got[1].Egress != 4294967295 {
		t.Fatalf("unexpected verified intervals %+v: %v", got, err)
	}

	valid := prefix + "open|" + generation + "|7|0|1000000|1000001|0|1"
	for _, invalid := range []string{
		valid + "\r", valid + "\n", valid + "|0", strings.Repeat("x", 768),
		strings.Replace(valid, "node-a", "node-b", 1),
		strings.Replace(valid, "|br2|", "|.br2|", 1),
		strings.Replace(valid, "|7|", "|07|", 1),
		strings.Replace(valid, "|7|", "|9223372036854775808|", 1),
		strings.Replace(valid, "|7|", "|0|", 1),
		strings.Replace(valid, "1000001", "253402300800000000", 1),
		strings.Replace(valid, "1000001", "999999", 1),
		strings.Replace(valid, "|0|1", "|0|4294967296", 1),
		strings.TrimSuffix(valid, "1") + "0",
	} {
		if _, err := parseRTCPWindowLine([]byte(invalid), "node-a"); err == nil {
			t.Fatalf("accepted invalid record %q", invalid)
		}
	}

	for name, change := range map[string]func([]rtcpWindowReceipt) []rtcpWindowReceipt{
		"missing close":     func(r []rtcpWindowReceipt) []rtcpWindowReceipt { return r[:3] },
		"missing reopen":    func(r []rtcpWindowReceipt) []rtcpWindowReceipt { return slices.Delete(r, 2, 3) },
		"missing cut":       func(r []rtcpWindowReceipt) []rtcpWindowReceipt { return slices.Delete(r, 1, 2) },
		"missing initial":   func(r []rtcpWindowReceipt) []rtcpWindowReceipt { return r[1:] },
		"duplicate replay":  func(r []rtcpWindowReceipt) []rtcpWindowReceipt { return append(r, r...) },
		"out of order":      func(r []rtcpWindowReceipt) []rtcpWindowReceipt { r[1], r[2] = r[2], r[1]; return r },
		"mixed branch":      func(r []rtcpWindowReceipt) []rtcpWindowReceipt { r[2].identity.branch = "br3"; return r },
		"mixed node":        func(r []rtcpWindowReceipt) []rtcpWindowReceipt { r[2].identity.node = "node-b"; return r },
		"mixed generation":  func(r []rtcpWindowReceipt) []rtcpWindowReceipt { r[2].identity.generation = ""; return r },
		"wrong creation":    func(r []rtcpWindowReceipt) []rtcpWindowReceipt { r[3].created++; return r },
		"pending reopened":  func(r []rtcpWindowReceipt) []rtcpWindowReceipt { r[2].epoch = r[1].next; return r },
		"stale close":       func(r []rtcpWindowReceipt) []rtcpWindowReceipt { r[3].epoch--; return r },
		"zero width window": func(r []rtcpWindowReceipt) []rtcpWindowReceipt { r[3].time = r[2].time; return r },
		"overlap":           func(r []rtcpWindowReceipt) []rtcpWindowReceipt { r[2].time = r[1].time - 1; return r },
	} {
		t.Run(name, func(t *testing.T) {
			if got, err := coalesceRTCPWindowReceipts(change(slices.Clone(rows))); err == nil || got != nil {
				t.Fatalf("expected rejection without partial intervals, got %+v: %v", got, err)
			}
		})
	}

	for _, count := range []int{maxRTCPAdmissionWindows / 2, maxRTCPAdmissionWindows/2 + 1} {
		sequence := make([]rtcpWindowReceipt, 0, 2*count)
		for i := 0; i < count; i++ {
			open, end := rows[0], rows[1]
			open.epoch, open.time = 7+int64(2*i), 1000001+int64(2*i)
			end.epoch, end.time, end.next = open.epoch, open.time+1, open.epoch+1
			if i+1 == count {
				end.kind, end.created, end.next = "close", open.created, 0
			}
			sequence = append(sequence, open, end)
		}
		got, err := coalesceRTCPWindowReceipts(sequence)
		if count == maxRTCPAdmissionWindows/2 && (err != nil || len(got) != count) {
			t.Fatalf("rejected %d valid intervals: %v", count, err)
		}
		if count > maxRTCPAdmissionWindows/2 && (err == nil || got != nil) {
			t.Fatalf("accepted %d valid intervals beyond the socket limit", count)
		}
	}
}

func TestRTCPWindowSequenceRejectsMissingPrefixAndRecords(t *testing.T) {
	prefix := "w2|node-a|" + strings.Repeat("a", 32) + "|" + strings.Repeat("b", 64) + "|2|" +
		strings.Repeat("c", 64) + "|br2|"
	generation := strings.Repeat("d", 32)
	lines := []string{
		"open|" + generation + "|7|0|1000000|1000001|0|1|1",
		"cut|" + generation + "|7|9|0|1000002|0|0|2",
		"open|" + generation + "|12|0|1000000|1000003|0|1|3",
		"close|" + generation + "|12|0|1000000|1000004|0|0|4",
	}
	var rows []rtcpWindowReceipt
	for _, line := range lines {
		row, err := parseRTCPWindowLine([]byte(prefix+line), "node-a")
		if err != nil {
			t.Fatal(err)
		}
		rows = append(rows, row)
	}
	if bindings, err := coalesceRTCPWindowReceipts(rows); err != nil || len(bindings) != 2 {
		t.Fatalf("expected two sequenced windows, got %d: %v", len(bindings), err)
	}
	for name, corrupted := range map[string][]rtcpWindowReceipt{
		"entire initial pair missing": rows[2:],
		"both middle records missing": {rows[0], rows[3]},
		"missing close":               rows[:3],
		"unexpected replay":           append(slices.Clone(rows[:2]), rows[1:]...),
		"out of order":                {rows[0], rows[2], rows[1], rows[3]},
	} {
		t.Run(name, func(t *testing.T) {
			if got, err := coalesceRTCPWindowReceipts(corrupted); err == nil || got != nil {
				t.Fatalf("returned a binding from an incomplete stream: %+v: %v", got, err)
			}
		})
	}
	legacy := slices.Clone(rows)
	for i := range legacy {
		legacy[i].sequence = 0
	}
	if got, err := coalesceRTCPWindowReceipts(legacy[2:]); err != nil || len(got) != 1 {
		t.Fatalf("legacy control should accept the indistinguishable suffix: %+v: %v", got, err)
	}
	legacy[2] = rows[2]
	if got, err := coalesceRTCPWindowReceipts(legacy); err == nil || got != nil {
		t.Fatal("mixed W1 and W2 evidence in a single attempt")
	}
	raw := prefix + strings.TrimSuffix(lines[0], "1")
	for _, invalid := range []string{"", "0", "01", "+1", "4294967296"} {
		if _, err := parseRTCPWindowLine([]byte(raw+invalid), "node-a"); err == nil {
			t.Fatalf("accepted invalid serial %q", invalid)
		}
	}
	if row, err := parseRTCPWindowLine([]byte(raw+"4294967295"), "node-a"); err != nil || row.sequence != ^uint32(0) {
		t.Fatalf("maximal serial parser: %+v %v", row, err)
	}
}
