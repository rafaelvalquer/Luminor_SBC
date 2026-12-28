package main

import (
	"testing"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

func TestAssessDeploymentQueue(t *testing.T) {
	stamp := time.Now().UTC()
	active := configuration.Deployment{ID: 1, RevisionID: 1, Status: "applied"}
	for _, tc := range []struct {
		status, operation, want string
		finished                *time.Time
		occupied                bool
	}{
		{"pending", "publish", "WARN", nil, true},
		{"applying", "publish", "WARN", nil, true},
		{"recovery_required", "rollback", "FAIL", nil, true},
		{"failed", "publish", "WARN", &stamp, false},
		{"applied", "rollback", "PASS", &stamp, false},
		{"pending", "publish", "UNKNOWN", &stamp, false},
		{"failed", "publish", "UNKNOWN", nil, false},
		{"applied", "invalid operation", "UNKNOWN", &stamp, false},
	} {
		t.Run(tc.status+"/"+tc.want, func(t *testing.T) {
			latest := &configuration.Deployment{
				ID: 2, RevisionID: 2, Status: tc.status, Operation: tc.operation,
				RequestedAt: stamp, FinishedAt: tc.finished,
			}
			observed, data, _ := assessDeploymentQueue(&configuration.DeploymentState{Active: &active, Latest: latest})
			if observed != tc.want {
				t.Fatalf("status=%s want=%s", observed, tc.want)
			}
			if tc.want == "UNKNOWN" {
				if data != nil {
					t.Fatalf("unexpected evidence: %+v", data)
				}
				return
			}
			queue := data.(deploymentQueue)
			if queue.SlotOccupied != tc.occupied || queue.ActiveDeploymentID != active.ID || queue.Latest.ID != latest.ID {
				t.Fatalf("unexpected queue: %+v", queue)
			}
		})
	}
}

func TestAssessFirstDeploymentFailure(t *testing.T) {
	stamp := time.Now().UTC()
	state := configuration.DeploymentState{Latest: &configuration.Deployment{
		ID: 1, RevisionID: 1, Status: "failed", Operation: "publish", RequestedAt: stamp, FinishedAt: &stamp,
	}}
	status, _, _ := assessDeploymentQueue(&state)
	if status != "FAIL" {
		t.Fatalf("status=%s, want FAIL", status)
	}
}
