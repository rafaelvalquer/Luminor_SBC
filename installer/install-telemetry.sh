#!/usr/bin/env bash
# Provision the local CDR writer and optional SIP Ladder for the unified installer.
set -euo pipefail
umask 077
((EUID == 0 && ($# == 3 || ($# >= 5 && $# <= 7))))
node=$1
listeners=$2
ladder=$3
[[ $node =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$ && $ladder =~ ^[01]$ ]]
config=/etc/luminor/sbc
durable=0
evi_socket=/run/luminor-sbc-evi/events.sock
metrics_socket=/run/luminor-cdr-metrics/metrics.sock
compiler_env=$config/observability-compiler.env
w2_env=$config/rtcp-w2.env
ng_identity_env=$config/ng-context-identity.env
ng_context_identity=${LUMINOR_B2B_NG_CONTEXT_IDENTITY-}
standard_affinity=${LUMINOR_W2_STANDARD_AFFINITY-0}
primary_media_dropin=/etc/systemd/system/luminor-sbc-signaling.service.d/20-require-primary-media.conf
agent_affinity=/etc/systemd/system/luminor-sbc-agent.service.d/w2-standard-affinity.conf
agent_health=/etc/systemd/system/luminor-sbc-agent.service.d/w2-standard-health.conf
w2_capture_id=${6-}
w2_deferred=0
w2_journal=''
die() { printf 'FAIL %s\n' "$*" >&2; exit 1; }
sip_inventory=0
inventory_status=0
inventory_capability=$(dpkg-query -W -f='${db:Status-Status}:${X-Luminor-SIP-Inventory}' luminor-sbc-opensips-modules 2>/dev/null) || inventory_status=$?
((inventory_status <= 1)) || die 'cannot query installed SIP inventory capability'
case "$inventory_capability" in
    installed:read-only-v1) sip_inventory=1 ;;
    ''|*:) ;;
    *) die 'invalid installed SIP inventory capability' ;;
esac
emit_standard_health() {
    printf '[Service]\nStateDirectory=luminor-sbc-health\nStateDirectoryMode=0700\n'
    printf 'Environment=LUMINOR_SBC_HEALTH_STATE_DIR=/var/lib/luminor-sbc-health\n'
    printf 'Environment=LUMINOR_SBC_HEALTH_NODE=%s\n' "$node"
}
case "$ng_context_identity" in ''|0|1) ;; *) die 'invalid B2B NG identity selection' ;; esac
ng_identity_manifest=/usr/lib/luminor/sbc/b2b-ng-context-identity-v1.sha256
ng_identity_caps=()
for package in luminor-sbc-opensips-modules luminor-sbc-config; do
    query_status=0
    capability=$(dpkg-query -W -f='${db:Status-Status}:${X-Luminor-B2B-NG-Identity}' "$package" 2>/dev/null) || query_status=$?
    ((query_status <= 1)) || die "cannot query installed B2B NG identity capability: $package"
    case "$capability" in
        installed:v1) ng_identity_caps+=(v1) ;;
        ''|*:) ng_identity_caps+=('') ;;
        *) die "invalid installed B2B NG identity capability: $package" ;;
    esac
done
if [[ ${ng_identity_caps[0]} == v1 && ${ng_identity_caps[1]} == v1 ]]; then
    [[ -f $ng_identity_manifest && ! -L $ng_identity_manifest &&
       $(stat -c '%u:%g:%a:%h' -- "$ng_identity_manifest") == 0:0:644:1 ]] ||
        die 'invalid B2B NG identity manifest'
    [[ $ng_context_identity != 0 ]] || die 'B2B NG identity v1 cannot select legacy mode'
    if [[ -z $ng_context_identity && ! -e $ng_identity_env ]]; then
        die 'B2B NG identity v1 requires coordinated configuration before telemetry installation'
    fi
    ng_context_identity=1
elif [[ ${ng_identity_caps[0]} || ${ng_identity_caps[1]} || $ng_context_identity == 1 ||
        -e $ng_identity_manifest || -L $ng_identity_manifest ]]; then
    die 'B2B NG identity requires matching installed v1 capabilities'
else
    ng_context_identity=0
fi
if [[ -e $ng_identity_env || -L $ng_identity_env ]]; then
    [[ $ng_context_identity == 1 && -f $ng_identity_env && ! -L $ng_identity_env &&
       $(stat -c '%u:%g:%a:%h' -- "$ng_identity_env") == 0:0:600:1 ]] &&
       printf '%s\n' 'LUMINOR_B2B_NG_CONTEXT_IDENTITY=1' | cmp -s -- "$ng_identity_env" - ||
        die 'existing B2B NG identity selection differs'
fi
if (($# == 7)); then
    [[ $7 == --rtcp-w2-deferred ]] || die 'invalid RTCP W2 deferred selection'
    w2_deferred=1
fi
case "$standard_affinity" in
    0)
        [[ ! -e $primary_media_dropin && ! -L $primary_media_dropin &&
           ! -e $agent_affinity && ! -L $agent_affinity && ! -e $agent_health && ! -L $agent_health ]] ||
            die 'existing signaling media dependency override requires explicit review'
        ;;
    1)
        ((w2_deferred && ng_context_identity)) ||
            die 'Standard/W2 requires deferred W2 and B2B NG identity'
        [[ $(dpkg-query -W -f='${X-Luminor-W2-Media-Affinity}' luminor-sbc-config) == w2-standard-affinity-v1 ]] ||
            die 'Standard/W2 requires the installed affinity package'
        bash /usr/lib/luminor/sbc/verify-w2-deferred-runtime.sh
        if [[ -e $primary_media_dropin || -L $primary_media_dropin ]]; then
            [[ -L $primary_media_dropin && $(readlink -- "$primary_media_dropin") == /dev/null ]] ||
                die 'cannot replace an existing signaling media dependency override'
        fi
        if [[ -e $agent_affinity || -L $agent_affinity ]]; then
            [[ -f $agent_affinity && ! -L $agent_affinity &&
               $(stat -c '%u:%g:%a:%h' -- "$agent_affinity") == 0:0:644:1 ]] &&
                printf '[Service]\nEnvironment=LUMINOR_W2_STANDARD_AFFINITY=1\n' | cmp -s -- "$agent_affinity" - ||
                die 'cannot replace an existing agent affinity override'
        fi
        if [[ -e $agent_health || -L $agent_health ]]; then
            [[ -f $agent_health && ! -L $agent_health &&
               $(stat -c '%u:%g:%a:%h' -- "$agent_health") == 0:0:644:1 ]] &&
                emit_standard_health | cmp -s -- "$agent_health" - ||
                die 'cannot replace an existing Standard health override'
        fi
        ;;
    *) die 'invalid Standard/W2 selection' ;;
esac

emit_compiler_env() {
    printf 'LUMINOR_OBSERVABILITY_NODE=%s\nLUMINOR_OBSERVABILITY_GENERATION=%s\n' "$node" "$seed"
    printf 'LUMINOR_OBSERVABILITY_CDR_SOCKET=%s\nLUMINOR_OBSERVABILITY_CDR_JOURNAL=%s\n' "$evi_socket" "$cdr_journal"
    printf 'LUMINOR_OBSERVABILITY_ROUTING_JOURNAL=%s\n' "$routing_journal"
    if [[ $w2_journal ]]; then printf 'LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL=%s\n' "$w2_journal"; fi
    if ((w2_deferred)); then printf '%s\n' 'LUMINOR_RTCP_W2_DEFERRED=1'; fi
}

if (($# >= 6)); then
    [[ $w2_capture_id =~ ^[1-9][0-9]{0,9}$ ]] && (( w2_capture_id <= 2147483647 )) ||
        die 'RTCP W2 requires a positive signed 32-bit capture ID'
elif [[ -e $w2_env || -L $w2_env ]]; then
    die 'existing RTCP W2 requires its capture ID'
fi

if (($# >= 5)); then
    durable=1
    storage=$4
    seed=$5
    [[ $ladder == 1 && $seed =~ ^[a-f0-9]{32}$ &&
       $storage =~ ^(/[A-Za-z0-9_.-]+)+$ && -d $storage &&
       $(realpath -e -- "$storage") == "$storage" ]] || die 'invalid observability storage or identity'
    [[ $(stat -c %u -- "$storage") == 0 ]] || die 'observability storage must belong to root'
    storage_mode=$(stat -c %a -- "$storage")
    storage_device=$(stat -c %d -- "$storage")
    if ((8#$storage_mode & 022)) || ! mountpoint -q -- "$storage" ||
       [[ $storage_device == "$(stat -c %d /)" || $storage_device == "$(stat -c %d /var/lib)" ]]; then
        die 'observability requires a separate root-owned mount without group or other write access'
    fi
    ((8#$storage_mode & 0011)) || die 'observability mount must allow traversal by unprivileged services'
    storage_unit=$(systemd-escape --path --suffix=mount -- "$storage")
    cdr_journal=$storage/cdr/events.log
    routing_journal=$storage/routing/events.log
    if [[ $w2_capture_id ]]; then w2_journal=$storage/rtcp-window/events.log; fi
    if [[ -e $compiler_env || -L $compiler_env ]]; then
        [[ -f $compiler_env && ! -L $compiler_env && $(stat -c '%u:%g:%a:%h' -- "$compiler_env") == 0:0:600:1 ]] &&
            emit_compiler_env | cmp -s -- "$compiler_env" - || die 'existing observability compiler contract differs'
    fi
elif [[ -e $compiler_env || -L $compiler_env ]]; then
    die 'existing durable observability requires storage and seed'
fi

prepare_journal() (
    local file=$1 directory
    directory=$(dirname -- "$file")
    if [[ ! -e $directory && ! -L $directory ]]; then
        mkdir -m 0750 -- "$directory"
        chown -- "$evi_uid:$evi_gid" "$directory"
    fi
    [[ -d $directory && ! -L $directory &&
       $(stat -c '%u:%g:%a:%d' -- "$directory") == "$evi_uid:$evi_gid:750:$storage_device" ]] ||
        die "invalid journal directory metadata: $directory"
    if [[ ! -e $file && ! -L $file ]]; then
        local temporary
        temporary=$(mktemp -- "$storage/.journal.XXXXXXXX")
        trap 'rm -f -- "$temporary"' EXIT
        chmod 0640 -- "$temporary"
        chown -- "$evi_uid:$evi_gid" "$temporary"
        mv -T --no-copy --update=none-fail -- "$temporary" "$file"
        trap - EXIT
    fi
    [[ -f $file && ! -L $file &&
       $(stat -c '%u:%g:%a:%h:%d' -- "$file") == "$evi_uid:$evi_gid:640:1:$storage_device" ]] ||
        die "invalid active journal metadata: $file"
)

pg() { runuser -u postgres -- psql -Xq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }
if [[ $w2_journal ]]; then
    [[ $(pg -Atc "SELECT to_regclass('luminor.call_media_rtcp_window') IS NOT NULL AND to_regclass('luminor.call_media_rtcp_window_conflict') IS NOT NULL") == t ]] ||
        die 'RTCP W2 database migrations are missing'
    w2_group=luminor-rtcp-hep
    media_user=luminor-rtpengine-hep
    w2_gid=$(getent group "$w2_group" | cut -d: -f3)
    [[ $w2_gid =~ ^[1-9][0-9]*$ ]] || die 'RTCP W2 group from the spool package is missing'
    if ! id "$media_user" >/dev/null 2>&1; then
        useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --gid "$w2_group" "$media_user"
    fi
    media_uid=$(id -u "$media_user")
    [[ $media_uid =~ ^[1-9][0-9]*$ && $(id -g "$media_user") == "$w2_gid" && $media_uid != "$(id -u opensips)" ]] ||
        die 'RTCP W2 requires a dedicated RTPengine identity'
    emit_w2_env() {
        printf 'LUMINOR_CDR_NODE=%s\nLUMINOR_RTCP_CAPTURE_ID=%s\n' "$node" "$w2_capture_id"
        printf 'LUMINOR_RTCP_PUBLISHER_UID=%s\nLUMINOR_RTCP_PUBLISHER_GID=%s\n' "$media_uid" "$w2_gid"
        if ((w2_deferred)); then printf '%s\n' 'LUMINOR_RTCP_W2_DEFERRED=1'; fi
    }
    if [[ -e $w2_env || -L $w2_env ]]; then
        [[ -f $w2_env && ! -L $w2_env && $(stat -c '%u:%g:%a:%h' -- "$w2_env") == 0:0:600:1 ]] &&
            emit_w2_env | cmp -s -- "$w2_env" - || die 'existing RTCP W2 identity contract differs'
    fi
fi
for role in luminor_cdr_writer luminor_sip_trace_writer; do
    if ! id "$role" >/dev/null 2>&1; then
        useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$role"
    fi
done
if ! getent group luminor-sbc-evi >/dev/null; then groupadd --system luminor-sbc-evi; fi
evi_uid=$(id -u opensips)
evi_gid=$(getent group luminor-sbc-evi | cut -d: -f3)
if ((durable)); then
    prepare_journal "$cdr_journal"
    prepare_journal "$routing_journal"
    if [[ $w2_journal ]]; then
        [[ $media_uid != "$(id -u luminor_cdr_writer)" ]] || die 'RTCP W2 requires distinct sender and collector UIDs'
        prepare_journal "$w2_journal"
    fi
fi
install -d -m 0755 /etc/tmpfiles.d
printf '%s\n' 'd /run/luminor-sbc-evi 0750 luminor_cdr_writer luminor-sbc-evi -' >/etc/tmpfiles.d/luminor-sbc-evi.conf
if ((durable)); then
    printf '%s\n' 'f /run/lock/luminor-sbc-journal-writer.lock 0640 root opensips -' >>/etc/tmpfiles.d/luminor-sbc-evi.conf
fi
chmod 0644 /etc/tmpfiles.d/luminor-sbc-evi.conf
systemd-tmpfiles --create /etc/tmpfiles.d/luminor-sbc-evi.conf
pg <<'SQL'
SELECT 'CREATE ROLE luminor_cdr_writer LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='luminor_cdr_writer') \gexec
SELECT 'CREATE ROLE luminor_sip_trace_writer LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='luminor_sip_trace_writer') \gexec
GRANT CONNECT ON DATABASE luminor_alpha TO luminor_cdr_writer, luminor_sip_trace_writer;
GRANT USAGE ON SCHEMA luminor TO luminor_cdr_writer, luminor_sip_trace_writer;
GRANT SELECT, INSERT ON luminor.cdr_event, luminor.commercial_session TO luminor_cdr_writer;
GRANT SELECT, INSERT ON luminor.cdr_milestone TO luminor_cdr_writer;
GRANT SELECT, INSERT ON luminor.call_routing_attempt TO luminor_cdr_writer;
GRANT SELECT, INSERT ON luminor.call_media_attempt TO luminor_cdr_writer;
SELECT 'GRANT SELECT, INSERT ON luminor.call_media_rtcp_observation TO luminor_cdr_writer'
WHERE to_regclass('luminor.call_media_rtcp_observation') IS NOT NULL \gexec
SELECT 'GRANT SELECT, INSERT ON luminor.call_media_rtcp_window TO luminor_cdr_writer'
WHERE to_regclass('luminor.call_media_rtcp_window') IS NOT NULL \gexec
SELECT 'GRANT SELECT, INSERT ON luminor.call_media_rtcp_window_conflict TO luminor_cdr_writer'
WHERE to_regclass('luminor.call_media_rtcp_window_conflict') IS NOT NULL \gexec
GRANT SELECT, INSERT ON luminor.routing_admission TO luminor_cdr_writer;
GRANT UPDATE (observed_us,sip_response,producer_sequence) ON luminor.cdr_milestone TO luminor_cdr_writer;
SELECT 'GRANT UPDATE (origin_number,destination_number) ON luminor.cdr_milestone TO luminor_cdr_writer'
WHERE EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'luminor.cdr_milestone'::regclass
              AND attname = 'origin_number' AND NOT attisdropped) \gexec
GRANT SELECT, INSERT, UPDATE (first_us,last_us,partial), DELETE ON luminor.sip_trace TO luminor_sip_trace_writer;
SELECT 'GRANT UPDATE (capture_gap) ON luminor.sip_trace TO luminor_sip_trace_writer'
WHERE EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'luminor.sip_trace'::regclass
              AND attname = 'capture_gap' AND NOT attisdropped) \gexec
GRANT SELECT, INSERT, UPDATE (expired_us), DELETE ON luminor.sip_trace_expired TO luminor_sip_trace_writer;
GRANT SELECT, INSERT, UPDATE (leg, attempt) ON luminor.sip_trace_message TO luminor_sip_trace_writer;
GRANT USAGE ON SEQUENCE luminor.sip_trace_message_id_seq TO luminor_sip_trace_writer;
GRANT SELECT ON luminor.sip_trace,luminor.sip_trace_expired,luminor.cdr_milestone TO luminor_alpha_api;
GRANT SELECT ON luminor.call_routing_attempt TO luminor_alpha_api;
GRANT SELECT ON luminor.call_media_attempt TO luminor_alpha_api;
SELECT 'GRANT SELECT ON luminor.call_media_rtcp_observation TO luminor_alpha_api'
WHERE to_regclass('luminor.call_media_rtcp_history_order') IS NOT NULL \gexec
GRANT SELECT ON luminor.routing_admission TO luminor_alpha_api;
GRANT SELECT (node,boot,logical_call) ON luminor.commercial_session TO luminor_alpha_api;
GRANT SELECT (trace_id,id,observed_us,leg,direction,attempt,method,cseq,status,diagnostic_transport,diagnostic_sip_bytes) ON luminor.sip_trace_message TO luminor_alpha_api;
SQL

printf 'LUMINOR_CDR_NODE=%s\n' "$node" >"$config/cdr-spool.env"
printf 'host=/var/run/postgresql dbname=luminor_alpha user=luminor_cdr_writer sslmode=disable\n' >"$config/cdr-postgres-dsn"
for unit in signaling cdr-spool sip-trace; do
    install -d -m 0755 "/etc/systemd/system/luminor-sbc-$unit.service.d"
done
cat >/etc/systemd/system/luminor-sbc-signaling.service.d/integrated.conf <<'UNIT'
[Unit]
Wants=luminor-sbc-cdr-spool.service
After=luminor-sbc-cdr-spool.service
UNIT
if ((standard_affinity)); then
    printf '%s\n' 'Wants=luminor-sbc-media.service luminor-sbc-media-standard.service' \
        'After=luminor-sbc-media.service luminor-sbc-media-standard.service' \
        >>/etc/systemd/system/luminor-sbc-signaling.service.d/integrated.conf
    if [[ ! -L $primary_media_dropin ]]; then ln -sT /dev/null "$primary_media_dropin"; fi
fi
ladder_context=0
if ((ladder)) && [[ $(/opt/luminor/sbc/bin/luminor-sip-trace-collector listener-context-version 2>/dev/null || :) == b1 ]]; then
    ladder_context=1
    printf 'Wants=luminor-sbc-sip-trace.service\nAfter=luminor-sbc-sip-trace.service\n' \
        >>/etc/systemd/system/luminor-sbc-signaling.service.d/integrated.conf
fi
if ((durable)); then
    printf 'Wants=%s\nAfter=%s\n' "$storage_unit" "$storage_unit" >>/etc/systemd/system/luminor-sbc-signaling.service.d/integrated.conf
fi
cat >>/etc/systemd/system/luminor-sbc-signaling.service.d/integrated.conf <<'UNIT'
[Service]
DynamicUser=no
User=opensips
Group=opensips
SupplementaryGroups=luminor-sbc-evi
UNIT
if ((ladder_context)); then
    printf 'Environment=LUMINOR_SIP_LADDER_BIND_CONTEXT=1\n' \
        >>/etc/systemd/system/luminor-sbc-signaling.service.d/integrated.conf
fi
if ((sip_inventory)); then
    getent group luminor-sip-inventory >/dev/null || groupadd --system luminor-sip-inventory
    inventory_group_entry=$(getent group luminor-sip-inventory) || die 'cannot resolve SIP inventory group'
    IFS=: read -r inventory_group_name _ inventory_gid inventory_members <<<"$inventory_group_entry"
    [[ $inventory_group_name == luminor-sip-inventory && $inventory_gid =~ ^[1-9][0-9]*$ && ! $inventory_members ]] ||
        die 'the SIP inventory group must be dedicated to the systemd units'
    getent group | awk -F: -v gid="$inventory_gid" '$3 == gid && $1 != "luminor-sip-inventory" { found=1 } END { exit found }' ||
        die 'the SIP inventory group cannot share a local GID'
    getent passwd | awk -F: -v gid="$inventory_gid" '$4 == gid { found=1 } END { exit found }' ||
        die 'the SIP inventory group cannot be the primary group of a local identity'
    inventory_tmpfiles=/etc/tmpfiles.d/luminor-sip-inventory.conf
    inventory_tmpfiles_line='d /run/luminor-sip-inventory 2710 opensips luminor-sip-inventory -'
    if [[ -e $inventory_tmpfiles || -L $inventory_tmpfiles ]]; then
        [[ -f $inventory_tmpfiles && ! -L $inventory_tmpfiles &&
           $(stat -c '%u:%g:%a' -- "$inventory_tmpfiles") == 0:0:644 ]] &&
            printf '%s\n' "$inventory_tmpfiles_line" | cmp -s -- "$inventory_tmpfiles" - ||
            die 'existing SIP inventory socket setup differs'
    else
        install -m 0644 <(printf '%s\n' "$inventory_tmpfiles_line") "$inventory_tmpfiles"
    fi
    systemd-tmpfiles --create "$inventory_tmpfiles"
    cat >>/etc/systemd/system/luminor-sbc-signaling.service.d/integrated.conf <<'UNIT'

[Unit]
After=systemd-tmpfiles-setup.service

[Service]
Environment=LUMINOR_SIP_INVENTORY=1
SupplementaryGroups=luminor-sip-inventory
ReadWritePaths=/run/luminor-sip-inventory
UNIT
fi
for unit in agent deploy deploy-recover@; do
    dropin=/etc/systemd/system/luminor-sbc-$unit.service.d
    install -d -m 0755 "$dropin"
    printf '[Service]\nEnvironment=LUMINOR_SIP_LADDER_BIND_CONTEXT=%s\n' "$ladder_context" \
        >"$dropin/ladder-context.conf"
    chmod 0644 "$dropin/ladder-context.conf"
done
inventory_agent=/etc/systemd/system/luminor-sbc-agent.service.d/sip-inventory.conf
if ((sip_inventory)); then
    previous_inventory_agent_config=$'[Service]\nSupplementaryGroups=luminor-sip-inventory\n'
    inventory_agent_config=$'[Service]\nEnvironment=LUMINOR_SIP_INVENTORY=1\nSupplementaryGroups=luminor-sip-inventory\n'
    if [[ -e $inventory_agent || -L $inventory_agent ]]; then
        [[ -f $inventory_agent && ! -L $inventory_agent &&
           $(stat -c '%u:%g:%a:%h' -- "$inventory_agent") == 0:0:644:1 ]] &&
            { printf '%s' "$inventory_agent_config" | cmp -s -- "$inventory_agent" - ||
              printf '%s' "$previous_inventory_agent_config" | cmp -s -- "$inventory_agent" -; } ||
            die 'existing SIP inventory agent setup differs'
    fi
    if ! printf '%s' "$inventory_agent_config" | cmp -s -- "$inventory_agent" -; then
        install -m 0644 <(printf '%s' "$inventory_agent_config") "$inventory_agent"
    fi
fi
if ((durable)); then
    {
        printf 'Environment=LUMINOR_OBSERVABILITY_STORAGE=%s\n' "$storage"
        printf 'ReadWritePaths=-%s/cdr -%s/routing\n' "$storage" "$storage"
        if [[ $w2_journal ]]; then
            printf 'Environment=LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL=%s\nReadWritePaths=-%s/rtcp-window\n' "$w2_journal" "$storage"
        fi
        if ((w2_deferred)); then printf '%s\n' 'Environment=LUMINOR_RTCP_W2_DEFERRED=1'; fi
        if ((standard_affinity)); then printf '%s\n' 'Environment=LUMINOR_W2_STANDARD_AFFINITY=1'; fi
        cat <<'UNIT'
ExecStartPre=
ExecStart=
KillMode=control-group
SupplementaryGroups=luminor-cdr-metrics
Environment=LUMINOR_OBSERVABILITY_WRITER_LOCK=/run/lock/luminor-sbc-journal-writer.lock
ExecStart=/usr/lib/luminor/sbc/opensips-runtime.sh --activate /etc/luminor/sbc/opensips.cfg /run/luminor-sbc-signaling/opensips.cfg
UNIT
    } >>/etc/systemd/system/luminor-sbc-signaling.service.d/integrated.conf
fi
cat >/etc/systemd/system/luminor-sbc-cdr-spool.service.d/integrated.conf <<UNIT
[Unit]
Wants=postgresql@17-main.service
After=systemd-tmpfiles-setup.service postgresql@17-main.service
UNIT
if ((durable)); then
    printf 'RequiresMountsFor=%s\nConditionPathIsMountPoint=%s\n' "$storage" "$storage" >>/etc/systemd/system/luminor-sbc-cdr-spool.service.d/integrated.conf
fi
cat >>/etc/systemd/system/luminor-sbc-cdr-spool.service.d/integrated.conf <<UNIT
[Service]
DynamicUser=no
User=luminor_cdr_writer
SupplementaryGroups=luminor-sbc-evi
ReadWritePaths=/run/luminor-sbc-evi
ExecStart=
UNIT
if ((durable)); then
    printf 'StateDirectory=luminor-cdr-routing\n' >>/etc/systemd/system/luminor-sbc-cdr-spool.service.d/integrated.conf
fi
spool_start=(/opt/luminor/sbc/bin/luminor-cdr-spool --node "$node" --state-dir /var/lib/luminor-cdr-spool
             --admission-socket /run/luminor-cdr-admission/events.sock --evi-socket "$evi_socket"
             --evi-uid "$evi_uid" --evi-gid "$evi_gid")
if ((durable)); then
    spool_start+=(--evi-journal "$cdr_journal" --routing-journal "$routing_journal"
                  --routing-state-dir /var/lib/luminor-cdr-routing --metrics-socket "$metrics_socket")
fi
if [[ $w2_journal ]]; then
    printf 'StateDirectory=luminor-cdr-rtcp-window\n' >>/etc/systemd/system/luminor-sbc-cdr-spool.service.d/integrated.conf
    spool_start+=(--rtcp-window-journal "$w2_journal" --rtcp-window-state-dir /var/lib/luminor-cdr-rtcp-window)
    install -d -m 0755 /etc/systemd/system/luminor-sbc-media.service.d
    cat >/etc/systemd/system/luminor-sbc-media.service.d/rtcp-w2.conf <<UNIT
[Unit]
Wants=luminor-sbc-rtcp-capture.service
After=luminor-sbc-rtcp-capture.service
[Service]
DynamicUser=no
User=$media_user
Group=$w2_group
EnvironmentFile=$w2_env
UNIT
    chmod 0644 /etc/systemd/system/luminor-sbc-media.service.d/rtcp-w2.conf
    if [[ ! -e $w2_env ]]; then
        (
            temporary=$(mktemp -- "$config/.rtcp-w2.XXXXXXXX")
            trap 'rm -f -- "$temporary"' EXIT
            emit_w2_env >"$temporary"
            chown 0:0 -- "$temporary"
            mv -T --no-copy --update=none-fail -- "$temporary" "$w2_env"
        )
    fi
fi
printf 'ExecStart=%s\n' "${spool_start[*]}" >>/etc/systemd/system/luminor-sbc-cdr-spool.service.d/integrated.conf
if ((ladder)); then
    printf 'LUMINOR_SIP_TRACE_NODE=%s\nLUMINOR_SIP_TRACE_LISTENERS=%s\n' "$node" "$listeners" >"$config/sip-trace.env"
    printf 'host=/var/run/postgresql dbname=luminor_alpha user=luminor_sip_trace_writer sslmode=disable\n' >"$config/sip-trace-postgres-dsn"
    cat >/etc/systemd/system/luminor-sbc-sip-trace.service.d/integrated.conf <<'UNIT'
[Unit]
Wants=postgresql@17-main.service
After=postgresql@17-main.service
[Service]
DynamicUser=no
User=luminor_sip_trace_writer
UNIT
fi
chmod 0644 /etc/systemd/system/luminor-sbc-{signaling,cdr-spool}.service.d/integrated.conf
if ((ladder)); then chmod 0644 /etc/systemd/system/luminor-sbc-sip-trace.service.d/integrated.conf; fi
if ((ng_context_identity)); then
    if [[ ! -e $ng_identity_env ]]; then
        (
            temporary=$(mktemp -- "$config/.ng-identity.XXXXXXXX")
            trap 'rm -f -- "$temporary"' EXIT
            printf '%s\n' 'LUMINOR_B2B_NG_CONTEXT_IDENTITY=1' >"$temporary"
            chown 0:0 -- "$temporary"
            mv -T --no-copy --update=none-fail -- "$temporary" "$ng_identity_env"
        )
    fi
    for unit in luminor-sbc-agent.service luminor-sbc-deploy.service luminor-sbc-deploy-recover@.service luminor-sbc-signaling.service; do
        directory=/etc/systemd/system/$unit.d
        install -d -m 0755 "$directory"
        printf '[Service]\nEnvironmentFile=%s\n' "$ng_identity_env" >"$directory/ng-context-identity.conf"
        chmod 0644 "$directory/ng-context-identity.conf"
    done
fi
if ((durable)); then
    if [[ ! -e $compiler_env ]]; then
        (
            temporary=$(mktemp -- "$config/.observability.XXXXXXXX")
            trap 'rm -f -- "$temporary"' EXIT
            emit_compiler_env >"$temporary"
            chown 0:0 -- "$temporary"
            mv -T --no-copy --update=none-fail -- "$temporary" "$compiler_env"
        )
    fi
    install -d -m 0755 /etc/systemd/system/luminor-sbc-agent.service.d
    printf '[Service]\nEnvironmentFile=%s\n' "$compiler_env" >/etc/systemd/system/luminor-sbc-agent.service.d/observability.conf
    chmod 0644 /etc/systemd/system/luminor-sbc-agent.service.d/observability.conf
    if ((standard_affinity)) && [[ ! -e $agent_affinity ]]; then
        printf '[Service]\nEnvironment=LUMINOR_W2_STANDARD_AFFINITY=1\n' >"$agent_affinity"
        chmod 0644 "$agent_affinity"
    fi
    if ((standard_affinity)) && [[ ! -e $agent_health ]]; then
        emit_standard_health >"$agent_health"
        chmod 0644 "$agent_health"
    fi
    if [[ $w2_journal ]]; then
        for unit in deploy.service deploy-recover@.service; do
            dropin=/etc/systemd/system/luminor-sbc-$unit.d
            install -d -m 0755 "$dropin"
            {
                printf '[Service]\nEnvironment=LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL=%s\n' "$w2_journal"
                if ((w2_deferred)); then printf '%s\n' 'Environment=LUMINOR_RTCP_W2_DEFERRED=1'; fi
                if ((standard_affinity)); then printf '%s\n' 'Environment=LUMINOR_W2_STANDARD_AFFINITY=1'; fi
            } >"$dropin/rtcp-w2.conf"
            chmod 0644 "$dropin/rtcp-w2.conf"
        done
    fi
fi
systemctl daemon-reload
if ((standard_affinity)); then
    signaling=luminor-sbc-signaling.service
    requires=" $(systemctl show -p Requires --value "$signaling") "
    wants=" $(systemctl show -p Wants --value "$signaling") "
    after=" $(systemctl show -p After --value "$signaling") "
    for relay in luminor-sbc-media.service luminor-sbc-media-standard.service; do
        [[ $requires != *" $relay "* && $wants == *" $relay "* && $after == *" $relay "* ]] ||
            die 'systemd did not load both independent relay dependencies'
    done
fi
if ((durable)); then
    systemctl enable luminor-sbc-cdr-spool.service luminor-sbc-sip-trace.service
    systemctl restart luminor-sbc-cdr-spool.service luminor-sbc-sip-trace.service
    telemetry_ready() {
        local pid cdr_metrics routing_metrics
        systemctl is-active --quiet luminor-sbc-cdr-spool.service &&
            systemctl is-active --quiet luminor-sbc-sip-trace.service || return 1
        [[ -S $evi_socket ]] || return 1
        cdr_metrics=$(curl --unix-socket "$metrics_socket" --max-time 0.4 -fs http://localhost/metrics) || return 1
        grep -Fxq 'luminor_sbc_cdr_journal_replay_up 1' <<<"$cdr_metrics" || return 1
        routing_metrics=$(curl --unix-socket "$metrics_socket" --max-time 0.4 -fs http://localhost/routing/metrics) || return 1
        grep -Fxq 'luminor_sbc_routing_trace_journal_replay_up 1' <<<"$routing_metrics" &&
            grep -Fxq 'luminor_sbc_routing_trace_delivery_replay_up 1' <<<"$routing_metrics" || return 1
        pid=$(systemctl show --property=MainPID --value luminor-sbc-sip-trace.service) || return 1
        [[ $pid =~ ^[1-9][0-9]*$ ]] || return 1
        ss -H -lunp 'sport = :9060' | awk -v pid="$pid" '
            $4 == "127.0.0.1:9060" && index($0, "pid=" pid ",") { ready=1 }
            END { exit !ready }'
    }
    for _ in {1..30}; do
        if telemetry_ready; then
            alpha_active=0
            if systemctl is-active --quiet luminor-sbc-alpha.target; then alpha_active=1; fi
            systemctl restart luminor-sbc-agent.service
            if ((alpha_active)); then
                # The API requires the agent, and the Alpha target requires the API.
                systemctl start luminor-sbc-alpha.target
            fi
            exit 0
        fi
        sleep .2
    done
    die 'durable observability consumers did not become ready'
fi
systemctl enable --now luminor-sbc-cdr-spool.service
if ((ladder)); then systemctl enable --now luminor-sbc-sip-trace.service; fi
for _ in {1..50}; do
    if [[ -S /run/luminor-sbc-evi/events.sock ]]; then break; fi
    sleep .1
done
[[ -S /run/luminor-sbc-evi/events.sock ]]
if ((ng_context_identity || sip_inventory)); then
    alpha_active=0
    if systemctl is-active --quiet luminor-sbc-alpha.target; then alpha_active=1; fi
    systemctl restart luminor-sbc-agent.service
    if ((alpha_active)); then systemctl start luminor-sbc-alpha.target; fi
fi
