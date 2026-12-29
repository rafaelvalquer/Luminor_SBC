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

func TestDeploymentGeneration(t *testing.T) {
	dsn := os.Getenv("LUMINOR_LAB_EMPTY_DEPLOY_DSN")
	if dsn == "" {
		t.Skip("requires an isolated database with migrations and no deployments")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	store := Store{Pool: pool}
	state, err := store.GetDeploymentState(ctx)
	if err != nil || state.Active != nil || state.Latest != nil {
		t.Fatalf("expected empty history: %+v, %v", state, err)
	}
	var actor int64
	if err := pool.QueryRow(ctx, `SELECT id FROM luminor.users WHERE username = 'admin'`).Scan(&actor); err != nil {
		t.Fatal(err)
	}
	var revisions [2]int64
	for i := range revisions {
		if err := pool.QueryRow(ctx, `
			WITH revision AS (
				INSERT INTO luminor.configuration_revisions
					(description, profile, profile_sha256, opensips_config, opensips_sha256)
				VALUES ('Deployment generation fixture', convert_to('{}', 'UTF8'), repeat('0', 64),
					'# lab fixture', repeat('0', 64)) RETURNING id
			)
			INSERT INTO luminor.configuration_validations (revision_id, result)
			SELECT id, 'approved' FROM revision RETURNING revision_id`).Scan(&revisions[i]); err != nil {
			t.Fatal(err)
		}
	}
	request := func(target, generation int64, operation string) Deployment {
		t.Helper()
		item, err := store.RequestDeployment(ctx, target, actor, operation, true, &generation)
		if err != nil {
			t.Fatal(err)
		}
		return item
	}
	complete := func(item Deployment, status string) {
		t.Helper()
		claimed, err := store.ClaimDeployment(ctx)
		if err != nil || claimed.ID != item.ID {
			t.Fatalf("expected claim %d, got %+v, %v", item.ID, claimed, err)
		}
		if err := store.CompleteDeployment(ctx, item.ID, status); err != nil {
			t.Fatal(err)
		}
	}
	first := request(revisions[0], 0, "publish")
	complete(first, "applied")
	second := request(revisions[1], first.ID, "publish")
	complete(second, "applied")
	rollback := request(revisions[0], second.ID, "rollback")
	complete(rollback, "applied")
	if _, err := store.RequestDeployment(ctx, revisions[1], actor, "rollback", true, &first.ID); !errors.Is(err, ErrActiveDeploymentChanged) {
		t.Fatalf("generation from the first application of the same revision was accepted: %v", err)
	}
	state, err = store.GetDeploymentState(ctx)
	if err != nil || state.Latest == nil || state.Latest.ID != rollback.ID ||
		state.Active == nil || state.Active.ID != rollback.ID || state.Active.RevisionID != revisions[0] {
		t.Fatalf("stale request changed history: %+v, %v", state, err)
	}
	var mediaDraft int64
	if err := pool.QueryRow(ctx, `
		WITH revision AS (
			INSERT INTO luminor.configuration_revisions
				(description, profile, profile_sha256, opensips_config, opensips_sha256)
			VALUES ('RC.1 laboratory topology', convert_to('{}', 'UTF8'), repeat('0', 64),
				'# luminor-requires: rc1-g729-lab-v1', repeat('0', 64)) RETURNING id
		)
		INSERT INTO luminor.configuration_validations (revision_id, result)
		SELECT id, 'approved' FROM revision RETURNING revision_id`).Scan(&mediaDraft); err != nil {
		t.Fatal(err)
	}
	for _, operation := range []string{"publish", "rollback"} {
		if _, err := store.RequestDeployment(ctx, mediaDraft, actor, operation, true, &rollback.ID); !errors.Is(err, ErrRC1MediaDraft) {
			t.Fatalf("%s returned %v for approved RC.1 draft", operation, err)
		}
	}
	state, err = store.GetDeploymentState(ctx)
	if err != nil || state.Active == nil || state.Latest == nil || state.Active.ID != rollback.ID || state.Latest.ID != rollback.ID {
		t.Fatalf("refused draft changed the deployment history: %+v, %v", state, err)
	}
	failed := request(revisions[1], rollback.ID, "publish")
	complete(failed, "failed")
	state, err = store.GetDeploymentState(ctx)
	if err != nil || state.Latest == nil || state.Latest.ID != failed.ID || state.Latest.Status != "failed" ||
		state.Active == nil || state.Active.ID != rollback.ID {
		t.Fatalf("expected failed latest and applied active: %+v, %v", state, err)
	}
	results := make(chan error, 2)
	for range 2 {
		go func() {
			_, err := store.RequestDeployment(ctx, revisions[1], actor, "publish", true, &rollback.ID)
			results <- err
		}()
	}
	accepted := 0
	for range 2 {
		switch err := <-results; {
		case err == nil:
			accepted++
		case errors.Is(err, ErrDeploymentUnavailable):
		default:
			t.Fatalf("unexpected concurrent request result: %v", err)
		}
	}
	if accepted != 1 {
		t.Fatalf("expected a single concurrent request to reserve the slot, got %d", accepted)
	}
}
