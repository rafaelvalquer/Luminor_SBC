#!/usr/bin/env bash
# Exercise real PostgreSQL identity, Node Agent and API in the P3 acceptance namespace.
set -euo pipefail
umask 077
bin=$(realpath -- "${1:?use the build directory containing Goose and the Luminor binaries}")
out=$(realpath -m -- "${2:?use a new evidence directory}")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
ns=luminor-p3-acceptance
signaling=luminor-sbc-signaling.service
media=luminor-sbc-media.service
pg=/usr/lib/postgresql/17/bin
active=/etc/luminor/sbc/opensips.cfg
agent_socket="$out/control.sock"
for tool in goose luminor-admin-bootstrap luminor-management-api luminor-node-agent; do test -x "$bin/$tool"; done

if [[ ${3:-} != --inside ]]; then
    for unit in "$signaling" "$media"; do
        [[ $(systemctl show "$unit" -p NetworkNamespacePath --value) == /run/netns/$ns ]]
        [[ $(systemctl show "$unit" -p ActiveState --value) == inactive ]]
    done
    test ! -e "/run/netns/$ns"
    ip netns add "$ns"
    trap 'systemctl stop "$signaling" "$media" 2>/dev/null || true; ip netns del "$ns"' EXIT
    ip -n "$ns" link set lo up
    ip -n "$ns" addr add 172.26.2.110/32 dev lo
    if [[ ${LUMINOR_LAB_APPLY:-} == 1 ]]; then
        ip -n "$ns" addr add 192.168.56.10/32 dev lo
        ip -n "$ns" addr add 192.168.56.30/32 dev lo
    fi
    [[ $(ip -n "$ns" -o link show | wc -l) == 1 ]]
    [[ -z $(ip -n "$ns" route show default) ]]
    ip netns exec "$ns" unshare --mount --propagation private "$BASH" "$0" "$bin" "$out" --inside
    exit 0
fi
[[ $(stat -Lc %i /proc/self/ns/net) == "$(stat -Lc %i "/run/netns/$ns")" ]]
if [[ ${LUMINOR_LAB_COMPILER:-} ]]; then
    [[ $(stat -Lc %i /proc/self/ns/mnt) != "$(stat -Lc %i /proc/1/ns/mnt)" ]]
    mount --bind "$(realpath -- "$LUMINOR_LAB_COMPILER")" /opt/luminor/sbc/lib/opensips/compile-trunks.py
fi
mkdir -m 0711 -- "$out"
install -d -m 0700 -o postgres -g postgres "$out/db"
runuser -u postgres -- "$pg/initdb" -D "$out/db" --auth-host=trust --auth-local=peer > "$out/initdb.log"
runuser -u postgres -- "$pg/pg_ctl" -D "$out/db" -o "-h 127.0.0.1 -k $out/db" -l "$out/db/postgres.log" -w start
api= agent= restore_active= cleanup_socket=
cleanup() {
    for pid in "$api" "$agent"; do
        if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    if [[ $restore_active ]]; then
        systemctl stop "$signaling"
        cp -a -- "$out/original-opensips.cfg" "$active"
        for backup in "$active".before-*; do
            if [[ -f $backup ]]; then mv -- "$backup" "$out/"; fi
        done
        rmdir -- "$cleanup_socket"
    fi
    runuser -u postgres -- "$pg/pg_ctl" -D "$out/db" -m fast -w stop
}
trap cleanup EXIT
export PGHOST=127.0.0.1 PGUSER=postgres PGDATABASE=luminor_identity
createdb "$PGDATABASE"
"$bin/goose" -dir "$repo/database/migrations" postgres 'sslmode=disable' up 2>&1 | tee "$out/goose.log"
"$bin/goose" -dir "$repo/database/migrations" postgres 'sslmode=disable' status > "$out/migrations.txt" 2>&1
export LUMINOR_LAB_ADMIN_PASSWORD=$(openssl rand -hex 24)
printf '%s\n' "$LUMINOR_LAB_ADMIN_PASSWORD" | "$bin/luminor-admin-bootstrap" --username admin | tee "$out/bootstrap.log"
if printf '%s\n' "$LUMINOR_LAB_ADMIN_PASSWORD" | "$bin/luminor-admin-bootstrap" --username other > "$out/repeated.log" 2>&1; then
    echo 'Second administrator bootstrap unexpectedly succeeded' >&2
    exit 1
fi
grep -F 'already initialized' "$out/repeated.log"
psql -XAt -v ON_ERROR_STOP=1 > "$out/identity.txt" <<'SQL'
SELECT name FROM luminor.roles ORDER BY name;
SELECT count(*) FROM luminor.users WHERE role_name='admin' AND password_hash LIKE '$argon2id$%';
SELECT count(*) FROM luminor.audit_events WHERE event_type='admin.bootstrap';
SQL
diff -u <(printf 'admin\noperator\nviewer\n1\n1\n') "$out/identity.txt"
psql -Xq -v ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE luminor_lab_api LOGIN;
GRANT USAGE ON SCHEMA luminor TO luminor_lab_api;
GRANT SELECT ON luminor.users, luminor.roles, luminor.role_permissions, luminor.sessions, luminor.user_totp TO luminor_lab_api;
GRANT INSERT ON luminor.sessions, luminor.audit_events, luminor.user_totp TO luminor_lab_api;
GRANT INSERT (username, password_hash, role_name) ON luminor.users TO luminor_lab_api;
GRANT UPDATE (revoked_at) ON luminor.sessions TO luminor_lab_api;
GRANT UPDATE ON luminor.user_totp TO luminor_lab_api;
GRANT SELECT, INSERT ON luminor.configuration_revisions, luminor.configuration_validations TO luminor_lab_api;
GRANT SELECT, INSERT ON luminor.configuration_deployments TO luminor_lab_api;
SQL
printf 'postgresql://luminor_lab_api@127.0.0.1/luminor_identity?sslmode=disable\n' > "$out/db-url"
openssl rand -hex 32 > "$out/totp-key"
if [[ ${LUMINOR_LAB_APPLY:-} == 1 ]]; then
    test -x "$bin/luminor-config-deploy"
    test -x "$bin/luminorctl"
    if compgen -G "$active.before-*" > /dev/null; then
        echo 'Existing deployment backups require a dedicated clean lab' >&2
        exit 1
    fi
    cleanup_socket=/run/luminor-sbc-agent
    mkdir -m 0755 -- "$cleanup_socket"
    agent_socket="$cleanup_socket/control.sock"
    cp -a -- "$active" "$out/original-opensips.cfg"
    restore_active=1
    printf 'postgresql://postgres@127.0.0.1/luminor_identity?sslmode=disable\n' > "$out/postgres-dsn"
    export LUMINOR_LAB_EXECUTOR="$bin/luminor-config-deploy" LUMINOR_LAB_CLI="$bin/luminorctl" CREDENTIALS_DIRECTORY="$out"
    export LUMINOR_LAB_CALL_SCRIPT="$repo/lab/sipp/verify-published-call.sh" LUMINOR_LAB_CALL_OUT="$out/call"
fi
systemctl start "$signaling"
"$bin/luminor-node-agent" --socket "$agent_socket" > "$out/agent.log" 2>&1 &
agent=$!
for i in $(seq 1 40); do if [[ -S $agent_socket ]]; then break; fi; kill -0 "$agent"; sleep .1; done
[[ $(stat -c %a "$agent_socket") == 660 ]]
if runuser -u nobody -- curl -fsS --unix-socket "$agent_socket" http://localhost/v1/health; then
    echo 'Unauthorized account reached Node Agent' >&2
    exit 1
fi
"$bin/luminor-management-api" --agent-socket "$agent_socket" --db-url-file "$out/db-url" \
    --totp-key-file "$out/totp-key" > "$out/api.log" 2>&1 &
api=$!
for i in $(seq 1 40); do
    if [[ $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/api/v1/system/health) == 401 ]]; then break; fi
    kill -0 "$api"
    sleep .1
done
LUMINOR_LAB_AGENT_PID=$agent LUMINOR_LAB_PROFILE="$repo/engines/opensips/templates/p1-trunks.example.json" \
    python3 "$repo/lab/check-p4-identity.py" | tee "$out/http-results.txt"
wait "$agent"
agent=
if [[ ! $restore_active && -x $bin/configuration-acceptance.test ]]; then
    LUMINOR_LAB_DEPLOY_DSN='postgresql://postgres@127.0.0.1/luminor_identity?sslmode=disable' \
        "$bin/configuration-acceptance.test" -test.v -test.run '^TestDeploymentTransitions$' | tee "$out/deployment-state.txt"
fi
psql -XAt -v ON_ERROR_STOP=1 -c 'SELECT event_type, count(*) FROM luminor.audit_events GROUP BY 1 ORDER BY 1' |
    tee "$out/audit.txt"
grep -Fx 'auth.totp.enable|1' "$out/audit.txt"
grep -Fx 'user.create|2' "$out/audit.txt"
grep -Fx 'config.validate.artifact_changed|1' "$out/audit.txt"
grep -Fx 'config.validate.unavailable|1' "$out/audit.txt"
if [[ $restore_active ]]; then
    grep -Fx 'config.draft.create|4' "$out/audit.txt"
    grep -Fx 'config.validate.approved|3' "$out/audit.txt"
    grep -Fx 'config.validate.rejected|1' "$out/audit.txt"
    grep -Fx 'config.publish.requested|7' "$out/audit.txt"
    grep -Fx 'config.publish.applied|2' "$out/audit.txt"
    grep -Fx 'config.publish.failed|3' "$out/audit.txt"
    grep -Fx 'config.publish.recovery_required|1' "$out/audit.txt"
    grep -Fx 'config.publish.restored_locally|2' "$out/audit.txt"
    grep -Fx 'config.rollback.applied|1' "$out/audit.txt"
else
    grep -Fx 'config.draft.create|2' "$out/audit.txt"
    grep -Fx 'config.validate.approved|1' "$out/audit.txt"
    grep -Fx 'config.publish.requested|1' "$out/audit.txt"
fi
if [[ -f $out/deployment-state.txt ]]; then
    grep -Fx 'config.publish.applying|1' "$out/audit.txt"
    grep -Fx 'config.publish.failed|1' "$out/audit.txt"
fi
