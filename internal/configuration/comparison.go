package configuration

import "strings"

type Comparison struct {
	Base             Revision `json:"base"`
	Target           Revision `json:"target"`
	FirstChangedLine int      `json:"first_changed_line,omitempty"`
	Removed          []string `json:"removed"`
	Added            []string `json:"added"`
	RestartRequired  bool     `json:"restart_required"`
}

func Compare(base, target Draft) Comparison {
	result := Comparison{Base: base.Revision, Target: target.Revision, Removed: []string{}, Added: []string{}}
	if base.OpenSIPS == target.OpenSIPS {
		return result
	}
	before := strings.Split(base.OpenSIPS, "\n")
	after := strings.Split(target.OpenSIPS, "\n")
	start := 0
	for start < len(before) && start < len(after) && before[start] == after[start] {
		start++
	}
	endBefore, endAfter := len(before), len(after)
	for endBefore > start && endAfter > start && before[endBefore-1] == after[endAfter-1] {
		endBefore--
		endAfter--
	}
	result.FirstChangedLine = start + 1
	result.Removed = append(result.Removed, before[start:endBefore]...)
	result.Added = append(result.Added, after[start:endAfter]...)
	// The current compiler emits a complete startup configuration.
	result.RestartRequired = true
	return result
}
