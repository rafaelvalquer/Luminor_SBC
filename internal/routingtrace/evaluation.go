package routingtrace

// Evaluation records decisions taken by the engine before the first egress attempt.
// Empty slices mean the engine observed no facts of that kind.
type Evaluation struct {
	Excluded []CandidateExclusion `json:"excluded_candidates"`
	Passed   []AdmissionCheck     `json:"passed_admission_checks"`
}

type CandidateExclusion struct {
	Trunk  string `json:"trunk"`
	Reason string `json:"reason"`
}

type AdmissionCheck struct {
	Policy string `json:"policy"`
	Scope  string `json:"scope"`
}

func (e Evaluation) valid(attempt Attempt) bool {
	if e.Excluded == nil || e.Passed == nil || len(e.Excluded) >= 32 ||
		(attempt.Group == "" && len(e.Excluded) != 0) || len(e.Passed) > 9 {
		return false
	}
	excluded := make(map[string]bool, len(e.Excluded))
	for _, candidate := range e.Excluded {
		if !identifier.MatchString(candidate.Trunk) || candidate.Trunk == attempt.EgressTrunk || excluded[candidate.Trunk] {
			return false
		}
		switch candidate.Reason {
		case "probe_ineligible":
		case "number_policy":
			if attempt.Strategy == "weighted" {
				return false
			}
		default:
			return false
		}
		excluded[candidate.Trunk] = true
	}
	passed := make(map[AdmissionCheck]bool, len(e.Passed))
	for _, check := range e.Passed {
		if !check.valid() || passed[check] || (attempt.Group == "" && check.Scope == "route_group") {
			return false
		}
		if check.Scope == "standard_engine" || check.Scope == "luminor_optimized_engine" {
			if check.Scope != attempt.MediaEngine+"_engine" {
				return false
			}
		}
		passed[check] = true
	}
	return true
}

func (check AdmissionCheck) valid() bool {
	switch check.Policy {
	case "rate":
		switch check.Scope {
		case "trunk", "route_group", "direction", "global":
			return true
		}
	case "session":
		switch check.Scope {
		case "trunk", "ip_group", "route_group", "direction", "standard_engine", "luminor_optimized_engine":
			return true
		}
	}
	return false
}
