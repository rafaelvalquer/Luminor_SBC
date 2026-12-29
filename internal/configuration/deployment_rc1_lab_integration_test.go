package configuration

import (
	"context"
	"errors"
	"os"
	"strconv"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

// The dedicated HTTP fixture leaves exactly one appropriate pending request.
func TestRC1LabQueueClaim(t *testing.T) {
	dsn := os.Getenv("LUMINOR_LAB_RC1_QUEUE_DSN")
	if dsn == "" {
		t.Skip("requires the disposable RC.1 HTTP fixture")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	store := Store{Pool: pool}
	switch os.Getenv("LUMINOR_LAB_RC1_QUEUE_PHASE") {
	case "baseline":
		claim, err := store.ClaimDeployment(ctx)
		if err != nil || claim.Operation != "publish" {
			t.Fatalf("failed to claim the ordinary control: %+v %v", claim, err)
		}
		// This gate uses an already qualified baseline as its database fixture.
		if err := store.CompleteDeployment(ctx, claim.ID, "applied"); err != nil {
			t.Fatal(err)
		}
	case "candidate":
		if _, err := store.ClaimDeployment(ctx); !errors.Is(err, ErrNotFound) {
			t.Fatalf("generic executor saw RC.1 work: %v", err)
		}
		var group sync.WaitGroup
		var claims [2]RC1Deployment
		var failures [2]error
		for i := range claims {
			group.Go(func() { claims[i], failures[i] = store.ClaimRC1Deployment(ctx) })
		}
		group.Wait()
		var claimed RC1Deployment
		for i, err := range failures {
			switch {
			case err == nil && claimed.ID == 0:
				claimed = claims[i]
			case errors.Is(err, ErrNotFound):
			default:
				t.Fatalf("unexpected claim result: %+v %v", claims[i], err)
			}
		}
		if claimed.ID == 0 || claimed.Status != "applying" || claimed.Operation != "rc1_publish" ||
			claimed.ExpectedActiveID <= 0 || claimed.PreviousGeneration == claimed.TargetGeneration {
			t.Fatalf("invalid RC.1 claim: %+v", claimed)
		}
		if err := store.CompleteDeployment(ctx, claimed.ID, "applied"); !errors.Is(err, ErrDeploymentState) {
			t.Fatalf("generic completion modified an RC.1 claim: %v", err)
		}
		if err := store.RecordDeploymentRecovery(ctx, claimed.ID); !errors.Is(err, ErrDeploymentState) {
			t.Fatalf("generic recovery modified an RC.1 claim: %v", err)
		}
	case "mark-candidate-applied":
		id, err := strconv.ParseInt(os.Getenv("LUMINOR_LAB_RC1_DEPLOYMENT_ID"), 10, 64)
		if err != nil || id <= 0 {
			t.Fatal("missing claimed candidate ID")
		}
		// Simulates the dedicated executor receipt to exercise rollback authorization.
		if err := store.CompleteRC1Deployment(ctx, id, "applied"); err != nil {
			t.Fatal(err)
		}
	case "rollback":
		claim, err := store.ClaimRC1Deployment(ctx)
		if err != nil || claim.Operation != "rc1_rollback" || claim.Status != "applying" ||
			claim.PreviousGeneration == claim.TargetGeneration {
			t.Fatalf("failed to claim RC.1 rollback: %+v %v", claim, err)
		}
	default:
		t.Fatal("missing fixture phase")
	}
}
