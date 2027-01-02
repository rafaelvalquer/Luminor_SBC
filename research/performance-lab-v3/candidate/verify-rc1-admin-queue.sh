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
pg_unit=luminor-rc1-lab-postgres.service
capture_unit=luminor-rc1-lab-capture.service
wire_unit=luminor-rc1-wire.service
wire_canary=${LUMINOR_LAB_RC1_WIRE_CANARY:-0}
load_c1640=${LUMINOR_LAB_RC1_LOAD_C1640:-0}
pg_cpu=${LUMINOR_LAB_RC1_POSTGRES_CPU:-}
capture_cpu=${LUMINOR_LAB_RC1_CAPTURE_CPU:-}
if [[ -n $pg_cpu || -n $capture_cpu ]]; then
    [[ $target == native && $pg_cpu == 4 && $capture_cpu == 14 && ${LUMINOR_LAB_RC1_SYSTEMD:-0} == 1 &&
       -x /opt/luminor-rc1/bin/cdr-spool ]]
fi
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
auxiliary_cpu_proof() {
    local unit=$1 expected_cpu=$2 phase=$3 log=$4 cgroup pid invocation member live_cpu
    invocation=$(systemctl show -p InvocationID --value "$unit")
    pid=$(systemctl show -p MainPID --value "$unit")
    cgroup=$(systemctl show -p ControlGroup --value "$unit")
    [[ -n $invocation && $pid =~ ^[1-9][0-9]*$ && $cgroup == "/luminoraux.slice/$unit" ]]
    live_cpu=$(<"/sys/fs/cgroup$cgroup/cpuset.cpus.effective")
    [[ $live_cpu == "$expected_cpu" ]]
    grep -qx "$pid" "/sys/fs/cgroup$cgroup/cgroup.procs"
    {
        printf '%s\t%s\t%s\t%s\t%s\n' "$phase" "$invocation" "$pid" "$cgroup" "$live_cpu"
        while read -r member; do
            if [[ -r /proc/$member/status ]]; then
                live_cpu=$(awk '$1 == "Cpus_allowed_list:" {print $2}' "/proc/$member/status")
                [[ $live_cpu == "$expected_cpu" ]]
                printf '%s\tworker\t%s\t%s\n' "$phase" "$member" "$live_cpu"
            fi
        done < "/sys/fs/cgroup$cgroup/cgroup.procs"
        systemctl show "$unit" -p CPUUsageNSec -p MemoryCurrent -p TasksCurrent
    } >> "$log"
}
api= agent=
cleanup() {
    local status=$?
    trap - EXIT
    if [[ $wire_canary == 1 && $(systemctl show -p LoadState --value "$wire_unit") != not-found ]]; then
        if [[ $load_c1640 == 1 && $status != 0 ]]; then
            touch /proof/wire-stop
            for attempt in {1..120}; do
                [[ $(systemctl show -p SubState --value "$wire_unit") == running ]] || break
                sleep .25
            done
        fi
        systemctl stop "$wire_unit" || status=1
    fi
    for pid in "$api" "$agent"; do
        if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    if ((cdr_fixture)); then systemctl stop "$cdr_unit" || true; fi
    if [[ -n $capture_cpu && $(systemctl show -p LoadState --value "$capture_unit") != not-found ]]; then
        systemctl stop "$capture_unit" || status=1
    fi
    if [[ -n $pg_cpu ]]; then
        if systemctl stop "$pg_unit" &&
            [[ $(systemctl show -p ActiveState --value "$pg_unit") == inactive &&
               ! -S $PGHOST/.s.PGSQL.5432 ]]; then
            printf 'postgres_socket_released\n' >> /proof/postgres-cpu.tsv
        else
            status=1
        fi
    else
        runuser -u postgres -- pg_ctl -D "$work/db" -m fast -w stop >/dev/null || status=1
    fi
    exit "$status"
}
trap cleanup EXIT
if [[ -n $pg_cpu ]]; then
    systemd-run --quiet --unit="$pg_unit" --slice=luminoraux.slice --property=Type=exec \
        --property=User=postgres --property=AllowedCPUs="$pg_cpu" --property=CPUAffinity="$pg_cpu" \
        --property=KillSignal=SIGINT --property=TimeoutStopSec=20s -- \
        /usr/lib/postgresql/17/bin/postgres -D "$work/db" -h '' -k "$PGHOST"
    for attempt in {1..60}; do
        pg_isready -q -t 1 && break
        systemctl is-active --quiet "$pg_unit"
        sleep .1
    done
    pg_isready -q -t 1
    auxiliary_cpu_proof "$pg_unit" "$pg_cpu" startup /proof/postgres-cpu.tsv
else
    runuser -u postgres -- pg_ctl -D "$work/db" -o "-h '' -k $PGHOST" -l "$work/db/server.log" -w start >/dev/null
fi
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
media_env=()
console_args=()
if [[ ${LUMINOR_LAB_RC1_CONSOLE_CANARY:-0} == 1 ]]; then
    [[ $target == native && -f /web/index.html && ${LUMINOR_LAB_RC1_SIPP_CANARY:-0} == 1 ]]
    media_env=(LUMINOR_LAB_MEDIA_NG_SETS=50:22250,51:22251,52:22252,53:22253)
    console_args=(--web-root /web)
fi
env LD_LIBRARY_PATH=/runtime/lib:/runtime/modules LUMINOR_PATCHED_MODULE_DIR=/usr/lib/luminor/sbc/opensips/modules \
    LUMINOR_MODULES_MANIFEST="$work/module-sha256.txt" \
    "${media_env[@]}" \
    /evidence/node-agent --socket "$work/agent.sock" > /evidence/agent.log 2>&1 &
agent=$!
for attempt in {1..30}; do [[ ! -S $work/agent.sock ]] || break; kill -0 "$agent"; sleep .1; done
[[ -S $work/agent.sock ]]
/evidence/management-api --rc1-lab-deploy --db-url-file "$work/db-url" --totp-key-file "$work/totp-key" \
    --agent-socket "$work/agent.sock" "${console_args[@]}" > /evidence/api.log 2>&1 &
api=$!
if [[ -n $capture_cpu ]]; then
    capture_buffer=()
    capture_filter='udp and (port 5060 or port 15060 or portrange 22250-22253 or portrange 24000-32207)'
    if [[ $wire_canary == 1 ]]; then
        capture_buffer=(-B 131072)
    fi
    if [[ $load_c1640 == 1 ]]; then
        capture_filter='udp and (port 5060 or port 15060 or portrange 22250-22253)'
    fi
    systemd-run --quiet --unit="$capture_unit" --slice=luminoraux.slice --property=Type=exec \
        --property=AllowedCPUs="$capture_cpu" --property=CPUAffinity="$capture_cpu" \
        --property=KillSignal=SIGINT --property=TimeoutStopSec=20s \
        --property=NoNewPrivileges=yes --property=CapabilityBoundingSet=CAP_NET_RAW \
        --property=StandardError=append:/proof/capture.log -- \
        /usr/bin/tcpdump --immediate-mode -p -i lo -s 0 -U -Z root "${capture_buffer[@]}" -w /proof/rc1-mixed.pcap \
        "$capture_filter"
    for attempt in {1..60}; do
        if grep -Fq 'listening on lo' /proof/capture.log; then break; fi
        systemctl is-active --quiet "$capture_unit"
        sleep .1
    done
    grep -Fq 'listening on lo' /proof/capture.log
    auxiliary_cpu_proof "$capture_unit" "$capture_cpu" startup /proof/capture-cpu.tsv
fi
if [[ $wire_canary == 1 ]]; then
    [[ $target == native && ${LUMINOR_LAB_RC1_SIPP_CANARY:-0} == 1 ]]
    wire_cpus=10,12
    wire_caps=CAP_NET_RAW
    wire_args=()
    wire_timeout=230
    if [[ ${LUMINOR_LAB_RC1_CLOCK_CANARY:-0} == 1 ]]; then
        wire_cpus=8,10,12,14
        wire_caps='CAP_NET_RAW CAP_BPF'
        wire_args=(--clock)
    fi
    if [[ $load_c1640 == 1 ]]; then
        wire_args=(--sustained)
        wire_timeout=2000
    fi
    systemd-run --quiet --unit="$wire_unit" --slice=luminoraux.slice --property=Type=exec \
        --property=RemainAfterExit=yes --property=AllowedCPUs="$wire_cpus" --property=CPUAffinity="$wire_cpus" \
        --property=RuntimeMaxSec="${wire_timeout}s" --property=TimeoutStopSec=8s \
        --property=NoNewPrivileges=yes --property=CapabilityBoundingSet="$wire_caps" \
        --property=StandardError=append:/proof/wire-service.log -- \
        /usr/bin/python3 -B /repo/research/performance-lab-v3/candidate/systemd/native_wire_canary.py "${wire_args[@]}"
    for attempt in {1..120}; do
        [[ ! -f /proof/wire-ready ]] || break
        systemctl is-active --quiet "$wire_unit"
        sleep .1
    done
    [[ -f /proof/wire-ready ]]
fi
python3 -B /repo/research/performance-lab-v3/candidate/verify-rc1-admin-queue.py
if [[ $wire_canary == 1 ]]; then
    touch /proof/wire-stop
    wire_wait=450
    if [[ $load_c1640 == 1 ]]; then wire_wait=5500; fi
    for ((attempt=0; attempt<wire_wait; attempt++)); do
        [[ $(systemctl show -p SubState --value "$wire_unit") != exited ]] || break
        systemctl is-active --quiet "$wire_unit"
        sleep .1
    done
    [[ $(systemctl show -p SubState --value "$wire_unit") == exited &&
       $(systemctl show -p Result --value "$wire_unit") == success &&
       -s /proof/wire-canary.json ]]
fi
if [[ -n $pg_cpu ]]; then
    auxiliary_cpu_proof "$pg_unit" "$pg_cpu" drained /proof/postgres-cpu.tsv
    auxiliary_cpu_proof "$capture_unit" "$capture_cpu" drained /proof/capture-cpu.tsv
fi
