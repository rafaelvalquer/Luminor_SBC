package main

import (
	"context"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func TestOverviewTrunksFromAppliedByteaRevision(t *testing.T) {
	dsn := os.Getenv("LUMINOR_LAB_CALL_INTELLIGENCE_DSN")
	if dsn == "" {
		t.Skip("requires a disposable PostgreSQL database")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	var revision, validation, deployment int64
	if err := pool.QueryRow(ctx, `
		INSERT INTO luminor.configuration_revisions
			(description, profile, profile_sha256, opensips_config, opensips_sha256)
		VALUES ('overview proof', $1, repeat('a',64), 'fixture', repeat('b',64)) RETURNING id`,
		[]byte(`{"trunks":[{"id":"wg_lab","direction":"inbound"},{"id":"local_lab","direction":"outbound"}]}`)).Scan(&revision); err != nil {
		t.Fatal(err)
	}
	defer func() {
		_, _ = pool.Exec(context.Background(), "DELETE FROM luminor.configuration_revisions WHERE id=$1", revision)
	}()
	if err := pool.QueryRow(ctx, `
		INSERT INTO luminor.configuration_validations (revision_id,result) VALUES ($1,'approved') RETURNING id`, revision).
		Scan(&validation); err != nil {
		t.Fatal(err)
	}
	defer func() {
		_, _ = pool.Exec(context.Background(), "DELETE FROM luminor.configuration_validations WHERE id=$1", validation)
	}()
	if err := pool.QueryRow(ctx, `
		INSERT INTO luminor.configuration_deployments (revision_id,validation_id,operation,status,restart_authorized,finished_at)
		VALUES ($1,$2,'publish','applied',true,now()) RETURNING id`, revision, validation).Scan(&deployment); err != nil {
		t.Fatal(err)
	}
	defer func() {
		_, _ = pool.Exec(context.Background(), "DELETE FROM luminor.configuration_deployments WHERE id=$1", deployment)
	}()

	trunks := readOverviewTrunks(ctx, auth.Store{Pool: pool}, time.Now())
	if len(trunks) != 2 || trunks[0].Name != "wg_lab" || trunks[1].Name != "local_lab" || trunks[1].ASR != nil {
		t.Fatalf("unexpected applied trunks: %#v", trunks)
	}
}
