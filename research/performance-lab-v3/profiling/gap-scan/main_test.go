package main

import (
	"reflect"
	"testing"
)

func TestCohortCountsOnlySelectedIntervals(t *testing.T) {
	// A gap between windows still contributes to the maximum observed gap.
	control := inputs{StartUS: 100, EndUS: 500, Windows: []timeSlice{
		{StartUS: 100, EndUS: 200},
		{StartUS: 300, EndUS: 350},
		{StartUS: 400, EndUS: 500},
	}}
	w := watch{cohort: cohortObservation{Packets: make([]int, len(control.Windows))}}
	for _, timestamp := range []int64{99, 100, 199, 200, 300, 350, 400, 499, 500} {
		if err := w.observe(timestamp, 0, 0, control); err != nil {
			t.Fatal(err)
		}
	}
	if !reflect.DeepEqual(w.cohort.Packets, []int{2, 1, 2}) || w.cohort.MaxGapUS != 100 {
		t.Fatalf("observação inesperada: %+v", w.cohort)
	}
}

func TestCohortDoesNotChangeLegacyGapAccounting(t *testing.T) {
	control := inputs{StartUS: 100, EndUS: 500}
	w := watch{}
	if err := w.observe(100, 1, 7, control); err != nil {
		t.Fatal(err)
	}
	if err := w.observe(300, 2, 7, control); err != nil {
		t.Fatal(err)
	}
	if w.packets != 2 || w.edge != 100 || w.gap != 200 {
		t.Fatalf("observação histórica inesperada: %+v", w)
	}
}
func TestCadenceBinsDoNotDependOnRecordOrder(t *testing.T) {
	leg := cadenceLeg{startUS: 1000, bins: make([]cadenceBin, 16)}
	leg.observe(1000, false)
	leg.observe(8000, false)
	leg.observe(2000, true)
	leg.observe(16000, false)
	leg.collectGaps()
	want := []egressGap{{2000, 8000, 1}, {9000, 16000, 0}}
	if leg.BackwardRecords != 1 || !reflect.DeepEqual(leg.Gaps, want) {
		t.Fatalf("cadência divergente: %+v", leg)
	}
}
