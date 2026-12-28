#!/bin/sh
# Execute in a disposable PostgreSQL/Chromium container with --network none.
set -eu
umask 077
bin=${1:?provide the baseline Go binaries}
web=${2:?provide the Console 2.0 static build}
migrations=${3:?provide the baseline database migrations}

test -z "$(ip -o link show | grep -v ' lo: ')"
test -z "$(ip -4 route show default)$(ip -6 route show default)"
test -r /opt/luminor/sbc/lib/opensips/compile-trunks.py
if command -v gosu >/dev/null; then run_as=gosu; else run_as=su-exec; fi
work=$(mktemp -d)
api= agent= pg=
cleanup() {
    status=$?
    for pid in "$api" "$agent"; do
        if [ -n "$pid" ]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    if [ -n "$pg" ]; then "$run_as" postgres pg_ctl -D "$work/db" -m fast -w stop >/dev/null || status=1; fi
    rm -rf -- "$work"
    exit "$status"
}
trap cleanup EXIT

chmod 0711 "$work"
install -d -m 0700 -o postgres -g postgres "$work/db"
"$run_as" postgres initdb -D "$work/db" --auth-host=trust --auth-local=peer > "$work/init.log"
"$run_as" postgres pg_ctl -D "$work/db" -o "-h 127.0.0.1 -k $work/db" -l "$work/db/postgres.log" -w start >/dev/null
pg=1
export PGHOST=127.0.0.1 PGUSER=postgres PGDATABASE=luminor_console_v2
createdb "$PGDATABASE"
for migration in "$migrations"/*.sql; do
    awk '/^-- \+goose Down/ { exit } { print }' "$migration" | psql -Xq -v ON_ERROR_STOP=1 -f -
done
psql -Xq -v ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE luminor_console_api LOGIN;
GRANT USAGE ON SCHEMA luminor TO luminor_console_api;
GRANT SELECT ON luminor.users, luminor.roles, luminor.role_permissions, luminor.sessions, luminor.user_totp TO luminor_console_api;
GRANT SELECT ON luminor.configuration_revisions, luminor.configuration_deployments, luminor.configuration_validations TO luminor_console_api;
GRANT INSERT ON luminor.sessions, luminor.audit_events, luminor.user_totp, luminor.configuration_revisions TO luminor_console_api;
GRANT INSERT (username, password_hash, role_name) ON luminor.users TO luminor_console_api;
GRANT UPDATE (revoked_at) ON luminor.sessions TO luminor_console_api;
GRANT UPDATE ON luminor.user_totp TO luminor_console_api;
SQL

password=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
printf '%s\n' "$password" | "$bin/luminor-admin-bootstrap" --username admin
printf 'postgresql://luminor_console_api@127.0.0.1/luminor_console_v2?sslmode=disable\n' > "$work/db-url"
od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > "$work/totp-key"

LUMINOR_SBC_HEALTH_STATE_DIR="$work/health" "$bin/luminor-node-agent" --socket "$work/agent.sock" > "$work/agent.log" 2>&1 &
agent=$!
for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if [ -S "$work/agent.sock" ]; then break; fi
    kill -0 "$agent"
    sleep .1
done
test -S "$work/agent.sock"

"$bin/luminor-management-api" --agent-socket "$work/agent.sock" --db-url-file "$work/db-url" \
    --totp-key-file "$work/totp-key" --web-root "$web" > "$work/api.log" 2>&1 &
api=$!
for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if wget -qO /dev/null http://127.0.0.1:8080/; then break; fi
    kill -0 "$api"
    sleep .1
done
printf '%s\n' "$password" | node "$(dirname -- "$0")/verify-api.cjs"
