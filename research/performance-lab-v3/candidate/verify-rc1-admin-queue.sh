#!/usr/bin/env bash
# Run in the disposable Debian rootfs under an isolated mount/net namespace.
set -euo pipefail
umask 077
export PATH=/usr/lib/postgresql/17/bin:/usr/sbin:/usr/bin:/bin
export PGHOST=/tmp/rc1-queue-pg/socket PGUSER=postgres PGDATABASE=rc1_queue
[[ $(ip -o link show | wc -l) == 1 && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
[[ -f /.luminor-profile-f-root && ! -e /tmp/rc1-queue-pg ]]
work=/tmp/rc1-queue-pg
cdr_unit=luminor-rc1-lab-cdr.service
cdr_fixture=0
target=${LUMINOR_LAB_RC1_TARGET:-vm}
if [[ ${LUMINOR_LAB_RC1_SYSTEMD:-0} == 1 && -x /opt/luminor-rc1/bin/cdr-spool ]]; then
    case "$target" in
        vm) [[ $(cat /proc/1/comm) == systemd && " $(cat /proc/cmdline) " == *' luminor.rc1_fixture=1 '* ]] ;;
        native) python3 -IB /usr/lib/luminor-rc1-lab/repo/research/performance-lab-v3/multi-instance/rc1_native_admission.py ;;
        *) exit 2 ;;
    esac
    mountpoint -q /proof
    (cd /opt/luminor-rc1 && sha256sum --check --strict cdr-spool.sha256)
    cdr_fixture=1
fi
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
if ((cdr_fixture)); then
    ! getent passwd 65530 >/dev/null
    ! getent group 65530 >/dev/null
    groupadd --gid 65530 luminor-rc1-cdr
    useradd --uid 65530 --gid 65530 --no-create-home --shell /usr/sbin/nologin luminor-rc1-cdr
    printf 'rc1_queue_accounts luminor-rc1-cdr luminor_rc1_lab_cdr\n' >> "$work/db/pg_ident.conf"
fi
runuser -u postgres -- pg_ctl -D "$work/db" -o "-h '' -k $PGHOST" -l "$work/db/server.log" -w start >/dev/null
api= agent=
cleanup() {
    for pid in "$api" "$agent"; do
        if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    if ((cdr_fixture)); then systemctl stop "$cdr_unit" || true; fi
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
if ((cdr_fixture)); then
    psql -Xq -v ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE luminor_rc1_lab_cdr LOGIN;
GRANT CONNECT ON DATABASE rc1_queue TO luminor_rc1_lab_cdr;
GRANT USAGE ON SCHEMA luminor TO luminor_rc1_lab_cdr;
GRANT SELECT, INSERT ON luminor.cdr_event, luminor.commercial_session, luminor.cdr_milestone TO luminor_rc1_lab_cdr;
GRANT UPDATE (observed_us, sip_response, producer_sequence) ON luminor.cdr_milestone TO luminor_rc1_lab_cdr;
SQL
    printf 'host=%s dbname=%s user=luminor_rc1_lab_cdr sslmode=disable\n' "$PGHOST" "$PGDATABASE" > "$work/cdr-postgres-dsn"
    [[ $(runuser -u luminor-rc1-cdr -- psql -XqAt -h "$PGHOST" -d "$PGDATABASE" -U luminor_rc1_lab_cdr \
        -v ON_ERROR_STOP=1 -c 'SELECT current_user') == luminor_rc1_lab_cdr ]]
    [[ ! -e /proof/cdr/calls.log && ! -L /proof/cdr/calls.log ]]
    install -d -m 0750 -o 65532 -g 65532 /proof/cdr
    install -m 0640 -o 65532 -g 65532 /dev/null /proof/cdr/calls.log
    if [[ $target == native ]]; then
        cdr_path="/usr/lib/systemd/system/$cdr_unit"
    else
        cdr_path="/run/systemd/system/$cdr_unit"
        install -m 0644 "/repo/research/performance-lab-v3/candidate/systemd/$cdr_unit" "$cdr_path"
    fi
    systemctl daemon-reload
    systemd-analyze verify "$cdr_path"
    if ! systemctl start "$cdr_unit"; then
        systemctl show "$cdr_unit" -p Result -p ExecMainCode -p ExecMainStatus >&2
        systemctl status --no-pager "$cdr_unit" >&2 || true
        exit 1
    fi
    cdr_ready() {
        local evi=/run/luminor-rc1-cdr-evi/events.sock
        [[ -S $evi && -S /run/luminor-rc1-cdr-admission/spool.sock &&
           $(stat -c '%u:%g:%a' "$evi") == 65530:65532:660 ]]
    }
    for attempt in {1..30}; do
        cdr_ready && break
        systemctl is-active --quiet "$cdr_unit"
        sleep .1
    done
    cdr_ready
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
