package main

import (
	"context"
	"errors"
	"os/exec"
	"regexp"
	"strings"
)

var postgresDatabaseName = regexp.MustCompile(`^[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}$`)

func probePostgreSQL(ctx context.Context, database string) (string, any, string) {
	if !postgresDatabaseName.MatchString(database) {
		return "UNKNOWN", nil, "Nome do banco fora do formato aceito"
	}
	// Keep host, port and connection options fixed. localCommand supplies a clean environment.
	conninfo := "passfile=/dev/null options='-c default_transaction_read_only=on -c statement_timeout=400' dbname=" + database
	output, err := localCommand(ctx, 64, "/usr/bin/psql", "--no-psqlrc", "--no-password",
		"--host=/var/run/postgresql", "--port=5432", "--no-align", "--tuples-only",
		"--set=ON_ERROR_STOP=1", "--dbname="+conninfo, "--command=SELECT 1")
	if ctx.Err() != nil {
		return "UNKNOWN", nil, "Tempo da consulta local ao PostgreSQL excedido"
	}
	if err != nil {
		var exitErr *exec.ExitError
		if errors.As(err, &exitErr) {
			return "FAIL", nil, "A identidade local não concluiu a consulta ao PostgreSQL"
		}
		return "UNKNOWN", nil, "Cliente PostgreSQL indisponível ou resposta inconclusiva"
	}
	if strings.TrimSpace(string(output)) != "1" {
		return "UNKNOWN", nil, "Resposta inesperada do cliente PostgreSQL"
	}
	return "PASS", "query_completed", "Consulta SQL somente leitura concluída pelo socket local"
}
