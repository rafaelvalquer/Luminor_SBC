#!/usr/bin/env bash
# Run only under the exclusive Lightsail queue on a Debian 13 systemd host.
set -euo pipefail
umask 077
[[ $# == 3 && $EUID == 0 && $(ps -p 1 -o comm=) == systemd ]]
bundle=$(realpath -e -- "$1")
prometheus_bin=$(realpath -e -- "$2")
out=$(realpath -m -- "$3")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
pg=/usr/lib/postgresql/17/bin
(cd "$bundle" && sha256sum -c --strict SHA256SUMS)
evi_mode=${LUMINOR_LAB_CDR_EVI:-0}
scenario=${LUMINOR_LAB_CDR_SCENARIO:-}
routing_trace=${LUMINOR_LAB_ROUTING_TRACE:-0}
routing_ops=${LUMINOR_LAB_ROUTING_OPERATIONS:-0}
routing_admission=${LUMINOR_LAB_ROUTING_ADMISSION:-0}
trace_rollback=${LUMINOR_LAB_ROUTING_ROLLBACK:-0}
trace_unmatched=${LUMINOR_LAB_ROUTING_UNMATCHED:-0}
trace_unmatched_digest=${LUMINOR_LAB_ROUTING_UNMATCHED_DIGEST:-0}
trace_availability=${LUMINOR_LAB_ROUTING_AVAILABILITY:-0}
browser=${LUMINOR_LAB_ADMISSION_BROWSER:-0}
[[ $routing_ops == 0 || ( ( $routing_ops == 1 || $routing_ops == live ||
    $routing_ops == recover || $routing_ops == retain || $routing_ops == expire ) && $routing_trace == 1 ) ]]
[[ $routing_admission == 0 || ( $routing_admission == 1 && $routing_trace == 1 && $routing_ops == 0 ) ]]
[[ $browser == 0 || ( $browser == 1 && $routing_admission == 1 && -n ${SUDO_USER:-} && $SUDO_USER != root ) ]]
[[ $trace_rollback == 0 || ( $trace_rollback == 1 && $routing_admission == 1 && $browser == 0 ) ]]
[[ $trace_unmatched == 0 || ( $trace_unmatched == 1 && $routing_admission == 1 && $browser == 0 ) ]]
[[ $trace_unmatched_digest == 0 || ( $trace_unmatched_digest == 1 && $trace_unmatched == 1 && $trace_rollback == 0 ) ]]
[[ $trace_availability == 0 || ( ( $trace_availability == 1 || $trace_availability == v2 ) && $routing_admission == 1 &&
    $trace_unmatched == 0 && $trace_rollback == 0 && $browser == 0 ) ]]
if [[ $browser == 1 ]]; then
    command -v socat >/dev/null
    read -r browser_password
    [[ $browser_password =~ ^[0-9a-f]{48}$ ]]
fi
[[ $evi_mode == 0 || $evi_mode == 1 ]]
[[ $scenario != journal-rollback || $evi_mode == 1 ]]
[[ $routing_trace == 0 || ( $routing_trace == 1 && $evi_mode == 1 && $scenario == call-intelligence ) ]]
mkdir -m 0700 -- "$out"
work=$(mktemp -d /var/lib/luminor-cdr-lab.XXXXXXXX)
id=${work##*.}
ns=cdr-lab-$id
spool=$ns-spool
api=$ns-api
agent=$ns-agent
group=$ns
evi_group=$ns-evi
units=/run/systemd/system
created_group= created_evi_group= created_ns= started_pg= journal_mount= browser_bridge=
cleanup() {
    local result=$?
    set +e
    if [[ $browser_bridge ]]; then
        systemctl stop "$browser_bridge" || result=1
    fi
    for unit in "$api" "$spool" "$agent"; do
        if [[ -e "$units/$unit.service" ]]; then
            systemctl stop "$unit.service" || result=1
            rm -f -- "$units/$unit.service"
        fi
    done
    systemctl daemon-reload || result=1
    if [[ $started_pg ]]; then
        in_ns runuser -u postgres -- "$pg/pg_ctl" -D "$work/db" -m fast -w stop || result=1
    fi
    if [[ $created_ns ]]; then
        local pid
        for pid in $(ip netns pids "$ns"); do
            if [[ $(readlink "/proc/$pid/exe") == "$prometheus_bin/prometheus" ]]; then
                kill -TERM "$pid" || true
                result=1
            fi
        done
        for _ in {1..30}; do
            [[ -n $(ip netns pids "$ns") ]] || break
            sleep .1
        done
        [[ -z $(ip netns pids "$ns") ]] || result=1
        ip netns del "$ns" || result=1
    fi
    if [[ $created_evi_group ]]; then groupdel "$evi_group" || result=1; fi
    if [[ $created_group ]]; then groupdel "$group" || result=1; fi
    for dir in "/run/$spool-admission" "/run/$spool-metrics" "/run/$spool-evi" "/run/$agent"; do
        [[ ! -e $dir ]] || result=1
    done
    if [[ -d "/var/lib/private/$spool" ]]; then rm -rf -- "/var/lib/private/$spool"; fi
    if [[ -L "/var/lib/$spool" ]]; then rm -- "/var/lib/$spool"; fi
    if [[ $routing_trace == 1 ]]; then
        if [[ -d "/var/lib/private/$spool-routing" ]]; then rm -rf -- "/var/lib/private/$spool-routing"; fi
        if [[ -L "/var/lib/$spool-routing" ]]; then rm -- "/var/lib/$spool-routing"; fi
    fi
    if [[ $journal_mount ]]; then
        if ! mountpoint -q -- "$journal_mount" || { umount -- "$journal_mount" && ! mountpoint -q -- "$journal_mount"; }; then
            journal_mount=
        else
            result=1
        fi
    fi
    if [[ ! $journal_mount ]]; then rm -rf -- "$work"; fi
    exit "$result"
}
in_ns() { ip netns exec "$ns" "$@"; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
chmod 0755 "$work"
groupadd --system "$group"
created_group=1
if [[ $evi_mode == 1 ]]; then
    groupadd --system "$evi_group"
    created_evi_group=1
fi
ip netns add "$ns"
created_ns=1
ip -n "$ns" link set lo up
[[ $(ip -n "$ns" -o link show | wc -l) == 1 &&
   -z $(ip -n "$ns" -4 route show default) && -z $(ip -n "$ns" -6 route show default) ]]
install -d -m0700 -o postgres -g postgres "$work/db"
install -d -m0755 -o postgres -g postgres "$work/postgres-socket"
install -m0755 "$bundle/bin/"{luminor-management-api,luminor-cdr-spool,goose} "$work/"
if [[ $scenario == journal-rollback ]]; then
    install -m0755 "$bundle/bin/"{luminor-management-api,luminor-cdr-spool}-rollback "$work/"
    (cd "$work" && sha256sum luminor-{management-api,cdr-spool}{,-rollback}) >"$out/rollback-binaries.sha256"
fi
if [[ $trace_rollback == 1 ]]; then
    [[ ${LUMINOR_LAB_ROUTING_ROLLBACK_SHA256:-} =~ ^[0-9a-f]{64}$ ]]
    printf '%s  %s\n' "$LUMINOR_LAB_ROUTING_ROLLBACK_SHA256" "$bundle/bin/luminor-cdr-spool-trace-rollback" |
        sha256sum -c --strict
    if cmp -s "$bundle/bin/luminor-cdr-spool" "$bundle/bin/luminor-cdr-spool-trace-rollback"; then
        echo 'The rollback fixture must be a distinct collector build' >&2
        exit 1
    fi
    install -m0755 "$bundle/bin/luminor-cdr-spool-trace-rollback" "$work/"
    (cd "$work" && sha256sum luminor-cdr-spool{,-trace-rollback}) >"$out/trace-rollback-binaries.sha256"
fi
install -m0644 "$repo/lab/"{check-cdr-spool-systemd,prometheus_ingestion}.py "$work/"
in_ns runuser -u postgres -- "$pg/initdb" -D "$work/db" --auth-host=trust --auth-local=peer >"$out/initdb.log"
sed -i '1i local luminor_cdr_lab cdr_lab_writer scram-sha-256' "$work/db/pg_hba.conf"
in_ns runuser -u postgres -- "$pg/pg_ctl" -D "$work/db" -o "-h 127.0.0.1 -k $work/postgres-socket" -l "$work/db/postgres.log" -w start
started_pg=1
export PGHOST=127.0.0.1 PGUSER=postgres PGDATABASE=luminor_cdr_lab
in_ns "$pg/createdb" "$PGDATABASE"
in_ns "$work/goose" -dir "$bundle/migrations" postgres 'sslmode=disable' up >"$out/migrations.log" 2>&1
in_ns "$pg/psql" -Xq -v ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE cdr_lab_writer LOGIN;
CREATE ROLE cdr_lab_api LOGIN;
GRANT USAGE ON SCHEMA luminor TO cdr_lab_writer, cdr_lab_api;
GRANT SELECT ON luminor.cdr_event TO cdr_lab_writer;
GRANT SELECT, INSERT ON luminor.commercial_session, luminor.cdr_milestone TO cdr_lab_writer;
GRANT UPDATE (observed_us, sip_response, producer_sequence) ON luminor.cdr_milestone TO cdr_lab_writer;
SQL
writer_password=$(openssl rand -hex 24)
printf "ALTER ROLE cdr_lab_writer PASSWORD '%s';\n" "$writer_password" |
    in_ns "$pg/psql" -Xq -v ON_ERROR_STOP=1
printf 'postgresql://cdr_lab_writer:%s@/%s?host=%s&sslmode=disable\n' \
    "$writer_password" "$PGDATABASE" "$work/postgres-socket" >"$work/cdr-dsn"
unset writer_password
printf 'postgresql://cdr_lab_api@127.0.0.1/%s?sslmode=disable\n' "$PGDATABASE" >"$work/api-dsn"
if [[ $browser == 1 ]]; then
    printf '%s\n' "$browser_password" | in_ns "$bundle/bin/luminor-admin-bootstrap" --username browser-admin >"$out/browser-bootstrap.log"
    unset browser_password
    in_ns "$pg/psql" -Xq -v ON_ERROR_STOP=1 <<'SQL'
GRANT SELECT ON luminor.users, luminor.user_totp, luminor.sessions, luminor.role_permissions TO cdr_lab_api;
GRANT INSERT ON luminor.sessions, luminor.audit_events TO cdr_lab_api;
GRANT UPDATE (revoked_at) ON luminor.sessions TO cdr_lab_api;
SQL
    install -d -m0755 "$work/web" "$work/web/assets"
    install -m0644 "$bundle/web/index.html" "$work/web/"
    install -m0644 "$bundle/web/assets/"* "$work/web/assets/"
fi
openssl rand -hex 32 >"$work/totp"
{ printf 'luminor-cdr-metrics-'; openssl rand -hex 32; } >"$work/cdr-token"
printf 'LUMINOR_CDR_NODE=fixture-node\n' >"$work/spool.env"
sed -e "s|/etc/luminor/sbc/cdr-spool.env|$work/spool.env|g" \
    -e "s|/etc/luminor/sbc/cdr-postgres-dsn|$work/cdr-dsn|g" \
    -e "s|/opt/luminor/sbc/bin/luminor-cdr-spool|$work/luminor-cdr-spool|" \
    -e "s|Group=luminor-cdr-metrics|Group=$group|" \
    -e "s|luminor-cdr-admission|$spool-admission|g" \
    -e "s|luminor-cdr-metrics|$spool-metrics|g" \
    -e "s|^StateDirectory=luminor-cdr-spool|StateDirectory=$spool|" \
    -e "s|/var/lib/luminor-cdr-spool|/var/lib/$spool|" \
    -e "/^\[Service\]/a NetworkNamespacePath=/run/netns/$ns" \
    "$repo/infrastructure/systemd/luminor-sbc-cdr-spool.service" >"$units/$spool.service"
sed -e '/^Wants=/d' -e '/^After=/d' \
    -e "s|/opt/luminor/sbc/bin/luminor-management-api|$work/luminor-management-api|" \
    -e "s|/etc/luminor/sbc/api-db-url|$work/api-dsn|" \
    -e "s|/etc/luminor/sbc/totp-key|$work/totp|" \
    -e "s|^SupplementaryGroups=.*|SupplementaryGroups=$group|" \
    -e "/^\[Service\]/a NetworkNamespacePath=/run/netns/$ns" \
    -e "/^\[Service\]/a Environment=LUMINOR_SBC_CDR_METRICS_SOCKET=/run/$spool-metrics/metrics.sock" \
    -e "/^\[Service\]/a LoadCredential=cdr_metrics_token:$work/cdr-token" \
    "$repo/infrastructure/systemd/luminor-sbc-api.service" >"$units/$api.service"
if [[ $browser == 1 ]]; then
    sed -i -e 's/\r$//' -e "/^ExecStart=/s|$| --web-root $work/web|" "$units/$api.service"
fi
if [[ $evi_mode == 1 ]]; then
    evi_uid=$(id -u opensips)
    evi_gid=$(getent group "$evi_group" | cut -d: -f3)
    [[ $evi_uid =~ ^[0-9]+$ && $evi_gid =~ ^[0-9]+$ ]]
    evi_socket=/run/$spool-evi/events.sock
    evi_journal=$work/evi-journal/events
    install -d -m0750 -o "$evi_uid" -g "$evi_gid" "$work/evi-journal"
    if [[ $scenario == journal-storage || $scenario == journal-short-write ]]; then
        journal_mount=$work/evi-journal
        mount -t tmpfs -o "size=4m,nr_inodes=128,nodev,nosuid,noexec,mode=0750,uid=$evi_uid,gid=$evi_gid" \
            luminor-cdr-storage-test "$journal_mount"
    fi
    install -m0640 -o "$evi_uid" -g "$evi_gid" /dev/null "$evi_journal"
    if [[ $routing_trace == 1 ]]; then
        routing_journal=$evi_journal.routing
        if [[ $routing_ops != 0 ]]; then
            install -d -m0750 -o "$evi_uid" -g "$evi_gid" "$work/routing-journal"
            if [[ $routing_ops != recover && $routing_ops != retain && $routing_ops != expire ]]; then
                journal_mount=$work/routing-journal
                mount -t tmpfs -o "size=4m,nr_inodes=128,nodev,nosuid,noexec,mode=0750,uid=$evi_uid,gid=$evi_gid" \
                    luminor-routing-storage-test "$journal_mount"
            fi
            routing_journal=$work/routing-journal/events
            export LUMINOR_LAB_ROUTING_JOURNAL=$routing_journal
        fi
        install -m0640 -o "$evi_uid" -g "$evi_gid" /dev/null "$routing_journal"
        sed -i -e 's/\r$//' -e "/^StateDirectory=/s|$| $spool-routing|" \
            -e "/^ExecStart=/s|$| --routing-state-dir /var/lib/$spool-routing --routing-journal $routing_journal|" "$units/$spool.service"
        in_ns "$pg/psql" -Xq -v ON_ERROR_STOP=1 <<'SQL'
GRANT SELECT, INSERT ON luminor.call_routing_attempt TO cdr_lab_writer;
GRANT SELECT ON luminor.call_routing_attempt TO cdr_lab_api;
GRANT SELECT, INSERT ON luminor.routing_admission TO cdr_lab_writer;
GRANT SELECT ON luminor.routing_admission TO cdr_lab_api;
SQL
    fi
    sed -i -e 's/\r$//' -e "/^RuntimeDirectory=/s|$| $spool-evi|" \
        -e "/^\[Service\]/a SupplementaryGroups=$evi_group" \
        -e "/^ExecStart=/s|$| --evi-socket $evi_socket --evi-uid $evi_uid --evi-gid $evi_gid --evi-journal $evi_journal|" \
        "$units/$spool.service"
    if [[ $scenario != journal-rollback ]]; then
        in_ns "$pg/psql" -Xq -v ON_ERROR_STOP=1 -c 'GRANT INSERT ON luminor.cdr_event TO cdr_lab_writer'
    fi
fi
if [[ $scenario == call-intelligence ]]; then
    in_ns "$pg/psql" -Xq -v ON_ERROR_STOP=1 <<'SQL'
GRANT SELECT ON luminor.users, luminor.sessions, luminor.role_permissions, luminor.cdr_milestone, luminor.sip_trace TO cdr_lab_api;
GRANT SELECT (node,boot,logical_call) ON luminor.commercial_session TO cdr_lab_api;
SQL
fi
if [[ $scenario == health-intelligence || $scenario == call-intelligence ]]; then
    install -m0755 "$bundle/bin/luminor-node-agent" "$work/"
    install -d -m0700 -o opensips -g "$group" "$work/health-state"
    in_ns "$pg/psql" -Xq -v ON_ERROR_STOP=1 -c 'GRANT SELECT ON luminor.users, luminor.sessions, luminor.role_permissions TO cdr_lab_api'
    sed -i -e 's/\r$//' -e "/^ExecStart=/s|$| --agent-socket /run/$agent/control.sock|" "$units/$api.service"
    cat >"$units/$agent.service" <<UNIT
[Service]
Type=exec
User=opensips
Group=$group
NetworkNamespacePath=/run/netns/$ns
RuntimeDirectory=$agent
RuntimeDirectoryMode=0750
Environment=LUMINOR_SBC_HEALTH_STATE_DIR=$work/health-state
Environment=LUMINOR_SBC_HEALTH_NODE=fixture-node
ExecStart=$work/luminor-node-agent --socket /run/$agent/control.sock
NoNewPrivileges=yes
CapabilityBoundingSet=
ProtectSystem=strict
ReadWritePaths=$work/health-state
InaccessiblePaths=-/run/systemd/private -/run/dbus/system_bus_socket
RestrictAddressFamilies=AF_UNIX AF_INET AF_NETLINK
UMask=0077
UNIT
fi
systemctl daemon-reload
if [[ $scenario == health-intelligence ]]; then
    systemctl start "$agent.service" "$api.service"
    in_ns python3 -B "$repo/lab/check-health-intelligence.py" "$work" "$out" "$agent.service"
    sha256sum "$out/scrape.json"
    exit
fi
systemctl start "$spool.service" "$api.service"
if [[ $evi_mode == 1 ]]; then
    for _ in {1..50}; do
        [[ ! -S $evi_socket ]] || break
        sleep .1
    done
    if [[ ! -S $evi_socket ]]; then
        journalctl --no-pager -n 20 -u "$spool.service" >"$out/spool-start.log"
        tail -n 8 "$out/spool-start.log"
        exit 1
    fi
    case $scenario in
        journal-metrics) exercise=journal; expected=1 ;;
        journal-storage) exercise=journal-storage; expected=2 ;;
        journal-rollback) exercise=journal-rollback; expected=3 ;;
        *) exercise= ;;
    esac
    if [[ $exercise ]]; then
        if [[ $exercise == journal-storage ]]; then
            "$prometheus_bin/promtool" test rules "$repo/lab/cdr-journal-alerts.test.yml" | tee "$out/promtool.log"
        fi
        in_ns python3 "$work/check-cdr-spool-systemd.py" "$exercise" "$prometheus_bin" "$work" "$out" "$spool.service" "$api.service" "$evi_journal"
        for _ in {1..20}; do
            count=$(in_ns "$pg/psql" -XAtq -c 'SELECT count(*) FROM luminor.cdr_milestone')
            [[ $count == "$expected" ]] && break
            sleep .25
        done
        [[ $count == "$expected" ]]
        printf 'PASS: %s, confirmed %s projected CDR events\n' "$exercise" "$expected"
        sha256sum "$out/scrape.json"
        exit
    fi
    in_ns bash "$repo/lab/run-cdr-evi-in-lab.sh" "$work" "$evi_socket" "$evi_group" "$out" "$evi_journal" "$spool.service"
    if [[ $trace_rollback == 1 ]]; then
        in_ns python3 -B "$repo/lab/check-routing-trace-rollback.py" "$work" "$out" "$spool.service" \
            "$evi_journal" "$routing_journal" "$evi_group" "$(command -v rtpengine)" "$trace_unmatched"
        sha256sum "$out/routing-rollback.json" "$out/trace-rollback-binaries.sha256"
    fi
    if [[ $browser == 1 ]]; then
        browser_socket=$work/browser.sock
        browser_bridge=$ns-browser.service
        systemd-run --quiet --collect --unit="$browser_bridge" --property=Type=exec \
            --property="NetworkNamespacePath=/run/netns/$ns" --property=NoNewPrivileges=yes \
            --property="RestrictAddressFamilies=AF_UNIX AF_INET" --property=RuntimeMaxSec=120s \
            "$(command -v socat)" "UNIX-LISTEN:$browser_socket,mode=0600,user=$SUDO_USER,fork" TCP4:127.0.0.1:8080
        for _ in {1..40}; do
            [[ ! -S $browser_socket ]] || break
            systemctl is-active --quiet "$browser_bridge"
            sleep .1
        done
        [[ $(stat -c '%a:%U' "$browser_socket") == 600:"$SUDO_USER" ]]
        printf 'BROWSER_SOCKET %s\n' "$browser_socket"
        read -r -t 90 browser_result
        [[ $browser_result == PASS ]]
    fi
    if [[ $routing_ops != 0 ]]; then
        PYTHONPATH="$repo/lab" in_ns python3 -B "$repo/lab/check-routing-journal.py" "$prometheus_bin" "$work" "$out" \
            "$spool.service" "$routing_journal" "$evi_journal" "$evi_group" "$(command -v rtpengine)"
        sha256sum "$out/routing-journal-scrape.json"
    fi
    exit
fi
in_ns python3 "$work/check-cdr-spool-systemd.py" exercise "$prometheus_bin" "$work" "$out" "$spool.service" "$api.service"
for _ in {1..20}; do
    count=$(in_ns "$pg/psql" -XAtq -c 'SELECT count(*) FROM luminor.cdr_event')
    [[ $count == 1 ]] && break
    sleep .25
done
[[ $count == 1 ]]
in_ns "$pg/psql" -XAtq -c "SELECT encode(payload, 'hex') FROM luminor.cdr_event" >"$out/record.hex"
cmp "$out/expected.hex" "$out/record.hex"
printf 'Persisted CDR events: %s\n' "$count"
sha256sum "$out/scrape.json"
