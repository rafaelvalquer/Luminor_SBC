package routingtrace

const AdmissionKind = "routing.admission_denied"

// Admission is a local refusal made before any egress attempt was created.
type Admission struct {
	ObservedUS int64  `json:"observed_us"`
	Ingress    string `json:"ingress"`
	Route      string `json:"route,omitempty"`
	Group      string `json:"group,omitempty"`
	Policy     string `json:"policy"`
	Scope      string `json:"scope"`
	Cause      string `json:"cause"`
	SIPCode    uint16 `json:"sip_code"`
}

func (a Admission) Valid() bool {
	if a.ObservedUS <= 0 || a.ObservedUS > 253402300799999999 || !identifier.MatchString(a.Ingress) {
		return false
	}
	if a.Policy == "routing" {
		switch a.Cause {
		case "no_matching_route":
			return a.Route == "" && a.Group == "" && a.Scope == "destination" && a.SIPCode == 404
		case "no_healthy_trunk":
			return identifier.MatchString(a.Route) && identifier.MatchString(a.Group) &&
				a.Scope == "route_group" && a.SIPCode == 503
		}
		return false
	}
	if a.SIPCode != 503 || !identifier.MatchString(a.Route) ||
		(a.Group != "" && !identifier.MatchString(a.Group)) || (a.Scope == "route_group" && a.Group == "") {
		return false
	}
	switch a.Policy {
	case "rate":
		return a.Cause == "check_denied" &&
			(a.Scope == "trunk" || a.Scope == "route_group" || a.Scope == "direction" || a.Scope == "global")
	case "session":
		switch a.Scope {
		case "trunk", "ip_group", "route_group", "direction", "standard_engine", "luminor_optimized_engine":
			return a.Cause == "reservation_denied" || a.Cause == "quota_exhausted"
		}
	}
	return false
}
