package configuration

import (
	"context"
	"errors"
	"os"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

// The isolated acceptance runner seeds one pending deployment before running this test.
func TestDeploymentTransitions(t *testing.T) {
	dsn := os.Getenv("LUMINOR_LAB_DEPLOY_DSN")
	if dsn == "" {
		t.Skip("requires the isolated acceptance database")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	store := Store{Pool: pool}
	var workers sync.WaitGroup
	var claims [2]Deployment
	var claimErrors [2]error
	for i := range claims {
		workers.Add(1)
		go func() {
			defer workers.Done()
			claims[i], claimErrors[i] = store.ClaimDeployment(ctx)
		}()
	}
	workers.Wait()
	var claimed Deployment
	for i, err := range claimErrors {
		switch {
		case err == nil && claimed.ID == 0:
			claimed = claims[i]
		case errors.Is(err, ErrNotFound):
		default:
			t.Fatalf("unexpected claim %d: %v", i, err)
		}
	}
	pool.Close()
	resumed, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer resumed.Close()
	store = Store{Pool: resumed}
	state, err := store.GetDeployment(ctx, claimed.ID)
	if err != nil || state.Status != "applying" || state.FinishedAt != nil || state.RequestedAt.IsZero() {
		t.Fatalf("expected persistent applying state after disconnect: %+v, %v", state, err)
	}
	if _, err := store.ClaimDeployment(ctx); !errors.Is(err, ErrNotFound) {
		t.Fatalf("expected no second claim, got %v", err)
	}
	if err := store.CompleteDeployment(ctx, claimed.ID, "failed"); err != nil {
		t.Fatal(err)
	}
	if err := store.CompleteDeployment(ctx, claimed.ID, "applied"); !errors.Is(err, ErrDeploymentState) {
		t.Fatalf("expected repeated completion to fail, got %v", err)
	}
	state, err = store.GetDeployment(ctx, claimed.ID)
	if err != nil || state.Status != "failed" || state.FinishedAt == nil || state.FinishedAt.Before(state.RequestedAt) {
		t.Fatalf("expected timestamped failed state: %+v, %v", state, err)
	}
}
