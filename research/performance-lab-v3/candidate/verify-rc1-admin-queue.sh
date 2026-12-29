#!/usr/bin/env bash
# Run in the disposable Debian rootfs under an isolated mount/net namespace.
set -euo pipefail
umask 077
export PATH=/usr/lib/postgresql/17/bin:/usr/sbin:/usr/bin:/bin
export PGHOST=/tmp/rc1-queue-pg/socket PGUSER=postgres PGDATABASE=rc1_queue
[[ $(ip -o link show | wc -l) == 1 && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
[[ -f /.luminor-profile-f-root && ! -e /tmp/rc1-queue-pg ]]
work=/tmp/rc1-queue-pg
install -d -m 0711 "$work"
install -d -m 0755 -o postgres -g postgres "$PGHOST"
install -d -m 0700 -o postgres -g postgres "$work/db"
runuser -u postgres -- initdb -D "$work/db" --auth-local=peer --auth-host=reject --no-locale >/dev/null
printf 'local all all peer map=rc1_queue_accounts\n' > "$work/db/pg_hba.conf"
cat > "$work/db/pg_ident.conf" <<'AUTH'
rc1_queue_accounts postgres postgres
rc1_queue_accounts root postgres
rc1_queue_accounts root luminor_rc1_lab_api
rc1_queue_accounts root luminor_rc1_lab_worker
AUTH
runuser -u postgres -- pg_ctl -D "$work/db" -o "-h '' -k $PGHOST" -l "$work/db/server.log" -w start >/dev/null
api= agent=
cleanup() {
    for pid in "$api" "$agent"; do
        if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    runuser -u postgres -- pg_ctl -D "$work/db" -m fast -w stop >/dev/null
}
trap cleanup EXIT
createdb "$PGDATABASE"
for migration in /repo/database/migrations/*.sql; do
    if grep -q '^-- +goose NO TRANSACTION' "$migration"; then set --; else set -- --single-transaction; fi
    awk '/^-- \+goose Down/ {exit} {print}' "$migration" | psql -Xq -v ON_ERROR_STOP=1 "$@" -f -
done
openssl rand -hex 24 > "$work/admin-password"
/evidence/admin-bootstrap --username admin < "$work/admin-password" >/dev/null
openssl rand -hex 32 > "$work/totp-key"
psql -Xq -v ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE luminor_rc1_lab_api LOGIN;
CREATE ROLE luminor_rc1_lab_worker LOGIN;
GRANT USAGE ON SCHEMA luminor TO luminor_rc1_lab_api;
GRANT SELECT ON luminor.users, luminor.roles, luminor.role_permissions, luminor.sessions, luminor.user_totp TO luminor_rc1_lab_api;
GRANT INSERT ON luminor.sessions, luminor.audit_events TO luminor_rc1_lab_api;
GRANT INSERT (username, password_hash, role_name) ON luminor.users TO luminor_rc1_lab_api;
GRANT UPDATE (revoked_at) ON luminor.sessions TO luminor_rc1_lab_api;
GRANT SELECT, INSERT ON luminor.configuration_revisions, luminor.configuration_validations,
    luminor.configuration_deployments, luminor.configuration_rc1_deployments TO luminor_rc1_lab_api;
GRANT SELECT ON luminor.configuration_rc1_generations, luminor.configuration_rc1_baselines TO luminor_rc1_lab_api;
GRANT USAGE ON SCHEMA luminor TO luminor_rc1_lab_worker;
GRANT SELECT ON luminor.configuration_revisions, luminor.configuration_validations,
    luminor.configuration_deployments, luminor.configuration_rc1_generations,
    luminor.configuration_rc1_baselines, luminor.configuration_rc1_deployments,
    luminor.users, luminor.role_permissions TO luminor_rc1_lab_worker;
GRANT UPDATE (status, finished_at) ON luminor.configuration_deployments TO luminor_rc1_lab_worker;
GRANT INSERT ON luminor.audit_events TO luminor_rc1_lab_worker;
SQL
printf 'host=%s dbname=%s user=luminor_rc1_lab_api sslmode=disable\n' "$PGHOST" "$PGDATABASE" > "$work/db-url"
export LUMINOR_LAB_RC1_QUEUE_DSN="host=$PGHOST dbname=$PGDATABASE user=postgres sslmode=disable"
if [[ ${LUMINOR_LAB_RC1_SYSTEMD:-0} == 1 ]]; then
    printf 'host=%s dbname=%s user=luminor_rc1_lab_worker sslmode=disable\n' "$PGHOST" "$PGDATABASE" > "$work/postgres-dsn"
fi
(cd /runtime/modules && sha256sum tm.so b2b_logic.so rtp_relay.so rtpengine.so) > "$work/module-sha256.txt"
env LD_LIBRARY_PATH=/runtime/lib:/runtime/modules LUMINOR_PATCHED_MODULE_DIR=/usr/lib/luminor/sbc/opensips/modules \
    LUMINOR_MODULES_MANIFEST="$work/module-sha256.txt" \
    /evidence/node-agent --socket "$work/agent.sock" > /evidence/agent.log 2>&1 &
agent=$!
for attempt in {1..30}; do [[ ! -S $work/agent.sock ]] || break; kill -0 "$agent"; sleep .1; done
[[ -S $work/agent.sock ]]
/evidence/management-api --rc1-lab-deploy --db-url-file "$work/db-url" --totp-key-file "$work/totp-key" \
    --agent-socket "$work/agent.sock" > /evidence/api.log 2>&1 &
api=$!
python3 -B /repo/research/performance-lab-v3/candidate/verify-rc1-admin-queue.py
