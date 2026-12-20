#!/usr/bin/env bash
# Compare EVI modes over native UDP in two private namespaces on the reference host.
set -euo pipefail
umask 077

here=$(cd -- "$(dirname -- "$0")" && pwd)
pg=$(realpath -e "${1:?extracted PostgreSQL runtime}")
engines=$(realpath -e "${2:?verified engine runtime}")
generator=$(realpath -e "${3:?verified SIPp runtime}")
tone=$(realpath -e "${4:?verified G.729 tone}")
base=$(realpath -e "${5:?directory for benchmark data}")
seconds=${6:?seconds per mode}
cps=${LUMINOR_MIXED_CPS:-4}
mixed_options=()
if [[ -v LUMINOR_MIXED_BRIDGE_CPS || -v LUMINOR_MIXED_TRANSCODE_CPS ]]; then
    if [[ ! -v LUMINOR_MIXED_BRIDGE_CPS || ! -v LUMINOR_MIXED_TRANSCODE_CPS ]]; then
        printf 'set both LUMINOR_MIXED_BRIDGE_CPS and LUMINOR_MIXED_TRANSCODE_CPS\n' >&2
        exit 2
    fi
    bridge_cps=$LUMINOR_MIXED_BRIDGE_CPS
    transcode_cps=$LUMINOR_MIXED_TRANSCODE_CPS
    mixed_options=(--bridge-cps "$bridge_cps" --transcode-cps "$transcode_cps")
else
    bridge_cps=$cps
    transcode_cps=$cps
fi
read -r class_calls class_caps extended_calls extended_analysis_s large_capture_calls max_duration < <(python3 -B "$here/mixed_workload_budget.py")
[[ $seconds =~ ^[1-9][0-9]{1,3}$ && $seconds -le $max_duration ]] || {
    printf 'invalid duration\n' >&2
    exit 2
}
# Each SIPp worker has its own descriptor and port budget.
for rate in "$bridge_cps" "$transcode_cps"; do
    [[ $rate =~ ^[1-9][0-9]{0,2}$ ]] && (( rate <= class_caps && seconds * rate <= class_calls )) || {
        printf 'invalid class rate: use 1–%s CPS and at most %s calls per class\n' "$class_caps" "$class_calls" >&2
        exit 2
    }
done
media_seconds=0
if [[ -v LUMINOR_MIXED_MEDIA_SECONDS ]]; then
    media_seconds=$LUMINOR_MIXED_MEDIA_SECONDS
    if [[ ! $media_seconds =~ ^([3-5][0-9]|60)$ || (! -v LUMINOR_MIXED_BRIDGE_CPS || ! -v LUMINOR_MIXED_TRANSCODE_CPS) ]] ||
        (( bridge_cps > 4 || transcode_cps > 4 ||
           seconds * (bridge_cps + transcode_cps) * media_seconds * 200 > 600000 )); then
        printf 'long media needs 30–60 s, explicit class rates up to 4 CPS each and at most 600000 RTP packets per block\n' >&2
        exit 2
    fi
fi
observability_options=()
pg_operational_options=()
health_agent=
if [[ -v LUMINOR_MIXED_HEALTH_AGENT ]]; then
    health_agent=$(realpath -e -- "$LUMINOR_MIXED_HEALTH_AGENT")
    [[ -f $health_agent && -x $health_agent && -v LUMINOR_MIXED_NATIVE_SIP_METRICS &&
       -v LUMINOR_MIXED_OPERATIONS_BIN_DIR ]]
fi
if [[ -v LUMINOR_MIXED_OPERATIONS_BIN_DIR ]]; then
    operators=$(realpath -e -- "$LUMINOR_MIXED_OPERATIONS_BIN_DIR")
    [[ -d $operators ]]
    for binary in admin-bootstrap management-api luminorctl; do [[ -x $operators/$binary ]]; done
    observability_options+=(--operational-queries "$operators")
    pg_operational_options+=(--setenv=LUMINOR_MIXED_PG_API=1)
fi
if [[ -v LUMINOR_MIXED_OPERATIONS_WEB_ROOT ]]; then
    [[ -v LUMINOR_MIXED_OPERATIONS_BIN_DIR ]]
    web_root=$(realpath -e -- "$LUMINOR_MIXED_OPERATIONS_WEB_ROOT")
    [[ -d $web_root && -f $web_root/index.html ]]
    observability_options+=(--operational-web-root "$web_root")
fi
readiness_seconds=25
browser_seconds=0
if [[ -v LUMINOR_MIXED_OPERATIONS_BROWSER ]]; then
    [[ $LUMINOR_MIXED_OPERATIONS_BROWSER == 1 && -v LUMINOR_MIXED_OPERATIONS_WEB_ROOT ]]
    observability_options+=(--operational-browser)
    readiness_seconds=65
    browser_seconds=45
fi
if [[ -v LUMINOR_MIXED_NATIVE_SIP_METRICS ]]; then
    [[ $LUMINOR_MIXED_NATIVE_SIP_METRICS == 1 ]]
    observability_options+=(--native-sip-metrics)
fi
if [[ -v LUMINOR_MIXED_CDR_FORMAT ]]; then
    case "$LUMINOR_MIXED_CDR_FORMAT" in
        v1|v2) observability_options+=(--cdr-format "$LUMINOR_MIXED_CDR_FORMAT") ;;
        *) printf 'invalid CDR format: use v1 or v2\n' >&2; exit 2 ;;
    esac
fi
if [[ -v LUMINOR_MIXED_SIP_TRACE_COLLECTOR ]]; then
    trace_collector=$LUMINOR_MIXED_SIP_TRACE_COLLECTOR
    if [[ $trace_collector != /* ]] || ! trace_collector=$(realpath -e -- "$trace_collector") ||
        [[ ! -f $trace_collector || ! -x $trace_collector ]]; then
        printf 'SIP trace collector requires an absolute executable file path\n' >&2
        exit 2
    fi
    observability_options+=(--observability-profile standard --sip-trace-collector "$trace_collector")
fi
shift 6
(( EUID == 0 ))
(( $# > 0 )) || set -- individual batch batch individual
for mode; do [[ $mode == individual || $mode == batch ]]; done
health_plan=()
if [[ -v LUMINOR_MIXED_HEALTH_ABBA ]]; then
    [[ $LUMINOR_MIXED_HEALTH_ABBA == 1 && $health_agent && $# == 4 && $browser_seconds == 0 ]]
    for mode; do [[ $mode == individual ]]; done
    health_plan=(off on on off)
elif [[ $health_agent ]]; then
    [[ $# == 1 && $1 == individual ]]
    health_plan=(on)
fi
packet_capture=()
file_mib=
if [[ -v LUMINOR_MIXED_PACKET_CAPTURE_MIB && ! -v LUMINOR_MIXED_PACKET_CAPTURE ]]; then
    printf 'capture quota requires an operational capture profile\n' >&2
    exit 2
fi
if [[ -v LUMINOR_MIXED_PACKET_CAPTURE ]]; then
    file_mib=$(PYTHONPATH="$here" python3 -B -c 'from mixed_operational_capture import capture_limit_mib; import os; print(capture_limit_mib(os.environ.get("LUMINOR_MIXED_PACKET_CAPTURE_MIB")))')
    observability_options+=(--packet-capture-mib "$file_mib")
    [[ -v LUMINOR_MIXED_BRIDGE_CPS && -v LUMINOR_MIXED_TRANSCODE_CPS ]]
    case "$LUMINOR_MIXED_PACKET_CAPTURE" in
        off|sip|sip-media) [[ $# == 1 ]] ;;
        sip-media,sip-media,sip-media,sip-media) [[ ${#health_plan[@]} == 4 ]] ;;
        off,sip,sip-media,sip-media,sip,off) [[ $# == 6 ]] ;;
        *) printf 'modo ou série de captura operacional inválido\n' >&2; exit 2 ;;
    esac
    for mode; do [[ $mode == individual ]]; done
    IFS=, read -r -a packet_capture <<< "$LUMINOR_MIXED_PACKET_CAPTURE"
fi
python3 -c 'import os; assert {0, 1, 2, 3} <= os.sched_getaffinity(0), "reference topology requires CPUs 0–3"'
calls_total=$((seconds * (bridge_cps + transcode_cps)))
analysis_extra=0
generator_memory=()
verifier_memory=()
if ((calls_total > extended_calls)); then
    analysis_extra=$extended_analysis_s
    ready_ram_gib=6
    generator_memory=(-p MemoryMax=2G)
    verifier_memory=(-p MemoryMax=2G)
    if ((calls_total > large_capture_calls || seconds > 300)); then
        # Reserve extra headroom for long windows and post-run tshark reconciliation.
        ready_ram_gib=7
        verifier_memory=(-p MemoryMax=2560M)
    fi
    available_ram=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)
    [[ $available_ram =~ ^[0-9]+$ ]] && ((available_ram >= ready_ram_gib * 1024 * 1024)) || {
        printf 'extended workload requires %s GiB available RAM before launch\n' "$ready_ram_gib" >&2
        exit 2
    }
fi
pg_seconds=$((90 + $# * (seconds + media_seconds + browser_seconds + 120 + analysis_extra)))
if ((media_seconds || ${#packet_capture[@]} || analysis_extra)); then
    qualification_kib=$(PYTHONPATH="$here" python3 -B -c 'from mixed_workload_budget import qualification_capture_mib; import sys; print(1024 * qualification_capture_mib(int(sys.argv[1])))' "$calls_total")
    available_kib=$(df --output=avail -k -- "$base" | tail -1)
    operational_kib=0
    if ((${#packet_capture[@]})); then
        for selection in "${packet_capture[@]}"; do
            if [[ $selection != off ]]; then
                operational_kib=$((operational_kib + file_mib * 1024))
            fi
        done
    fi
    ((available_kib >= 524288 + $# * qualification_kib + operational_kib)) || {
        printf 'reserve 512 MiB plus the planned qualification and operational capture allowances\n' >&2
        exit 2
    }
fi
for item in "$engines/bin/opensips" "$engines/bin/rtpengine" "$engines/bin/luminor-cdr-spool" "$generator/path/sipp"; do
    [[ -x $item ]]
done
if ((${#mixed_options[@]})); then
    for tool in tcpdump tshark; do
        PATH="$generator/path:$PATH" command -v "$tool" >/dev/null
    done
fi
printf '%s  %s\n' 72a2726e6d5cab97ee5c9450d8a6db31a965b0c80279dcbafad97b7f0c632a19 "$tone" | sha256sum -c -
exec 9>/run/luminor-p7-native.lock
flock -n 9

out=$(mktemp -d "$base/luminor-p7-native.XXXXXXXX")
chmod 0711 "$out"
printf 'NATIVE_WORK=%s\n' "$out"
job=${out##*.}
host_ns=$(readlink /proc/self/ns/net)
pg_unit="luminor-p7-pg-$job"
pg_runner=
sbc_ns=
gen_ns=
active_units=()
active_runners=()
owned_health_slice=

stop_owned_unit() {
    if systemctl stop "$1" >/dev/null 2>&1; then return 0; fi
    local state
    state=$(systemctl show --value --property=ActiveState -- "$1")
    [[ $state == inactive || $state == failed ]]
}

health_slice_empty() {
    local events="/sys/fs/cgroup/$1/cgroup.events"
    [[ ! -f $events ]] || grep -qx 'populated 0' "$events"
}

snapshot() {
    ip -br addr show | LC_ALL=C sort
    for family in -4 -6; do
        ip -j "$family" route show default | python3 -c '
import json,sys
routes = json.load(sys.stdin)
for route in routes:
    route.pop("expires", None)
print(json.dumps(routes, sort_keys=True))
'
    done
}
cleanup() {
    local rc=$?
    for unit in "${active_units[@]}"; do stop_owned_unit "$unit" || rc=1; done
    if [[ $owned_health_slice ]]; then health_slice_empty "$owned_health_slice" || rc=1; fi
    for runner in "${active_runners[@]}"; do wait "$runner" || true; done
    if [[ $pg_runner ]]; then
        if ! touch "$out/pg.stop"; then
            systemctl stop "$pg_unit" || true
            rc=1
        fi
        wait "$pg_runner" || rc=1
    fi
    for pid in "$sbc_ns" "$gen_ns"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    snapshot >"$out/host.after" || rc=1
    cmp "$out/host.before" "$out/host.after" || rc=1
    printf '%s\n' "$rc" >"$out/exit-status"
    exit "$rc"
}
snapshot >"$out/host.before"
trap cleanup EXIT
trap 'exit 124' TERM INT HUP

await_namespace() {
    local pid=$1 start=$SECONDS location
    while (( SECONDS - start < 5 )); do
        location=$(readlink "/proc/$pid/ns/net")
        if [[ $location != "$host_ns" ]]; then return; fi
        sleep .05
    done
    printf 'private network namespace did not start\n' >&2
    return 1
}

unshare --net sleep "$pg_seconds" 9>&- &
sbc_ns=$!
unshare --net sleep "$pg_seconds" 9>&- &
gen_ns=$!
await_namespace "$sbc_ns"
await_namespace "$gen_ns"
nsenter -t "$sbc_ns" -n ip link add sbcv type veth peer name genv netns "$gen_ns"
for pid in "$sbc_ns" "$gen_ns"; do nsenter -t "$pid" -n ip link set lo up; done
nsenter -t "$sbc_ns" -n ip addr add 192.168.57.20/24 dev sbcv
nsenter -t "$gen_ns" -n ip addr add 192.168.57.10/24 dev genv
for suffix in 11 30 31; do nsenter -t "$gen_ns" -n ip addr add "192.168.57.$suffix/32" dev genv; done
nsenter -t "$sbc_ns" -n ip link set sbcv up
nsenter -t "$gen_ns" -n ip link set genv up

service=(systemd-run --quiet --pipe --wait --collect -p CPUAccounting=yes -p MemoryAccounting=yes -p IOAccounting=yes)
"${service[@]}" --unit="$pg_unit" -p AllowedCPUs=2 -p "RuntimeMaxSec=$pg_seconds" "${pg_operational_options[@]}" \
    bash "$here/run-routing-benchmark-postgres.sh" "$pg" "$here/../database/migrations" "$base" -- bash -eu -c '
    cpu=$(sed -n "s/^Cpus_allowed_list:[[:space:]]*//p" /proc/self/status)
    [[ $cpu == 2 ]]
    printf "%s\n" "$cpu" >"$1/pg.cpus"
    printf "%s\n" "$LUMINOR_BENCH_PG_SOCKET" "$LUMINOR_BENCH_PSQL" "$LUMINOR_BENCH_PG_CGROUP" >"$1/pg.tmp"
    mv "$1/pg.tmp" "$1/pg.ready"
    until [[ -f $1/pg.stop ]]; do sleep .2; done
' -- "$out" >"$out/pg.log" 2>&1 9>&- &
pg_runner=$!

await_file() {
    local file=$1 pid=$2 limit=$3 start=$SECONDS
    until [[ -f $file ]]; do
        if ! kill -0 "$pid" 2>/dev/null || (( SECONDS - start >= limit )); then
            printf 'prontidão ausente: %s\n' "$file" >&2
            return 1
        fi
        sleep .1
    done
}

await_file "$out/pg.ready" "$pg_runner" 45
mapfile -t pg_config <"$out/pg.ready"
(( ${#pg_config[@]} == 3 ))

run_case() {
    local mode=$1 index=$2
    local dir="$out/$index-$mode" sbc_runner gen_runner sbc_rc=0 gen_rc=0
    local sbc_unit="luminor-p7-sbc-$job-$index" gen_unit="luminor-p7-gen-$job-$index"
    local health_prefix= health_slice=
    local -a health_units=() health_options=()
    if [[ $health_agent ]]; then
        health_prefix="luminor_p8_${job}_${index}"
        health_slice="$health_prefix.slice"
        sbc_unit="${health_prefix}_bench"
        health_units=("${health_prefix}_agent.service" "${health_prefix}_sip.service" "${health_prefix}_media.service")
        health_options=("--slice=$health_slice")
    fi
    local -a batch=() generator_rates=() sbc_toolchain=() sbc_rates=(--cps-per-class "$cps")
    if (("${#mixed_options[@]}")); then
        generator_rates=("LUMINOR_MIXED_BRIDGE_CPS=$bridge_cps" "LUMINOR_MIXED_TRANSCODE_CPS=$transcode_cps")
        sbc_rates=("${mixed_options[@]}")
        sbc_toolchain=("PATH=$generator/path:$PATH")
    fi
    if ((media_seconds)); then
        generator_rates+=("LUMINOR_MIXED_MEDIA_SECONDS=$media_seconds")
        sbc_rates+=(--media-seconds "$media_seconds")
    fi
    if ((${#packet_capture[@]})); then
        sbc_rates+=(--packet-capture "${packet_capture[index - 1]}")
    fi
    if [[ $health_slice ]]; then
        sbc_rates+=(--health-units "$health_prefix")
        if [[ ${health_plan[index - 1]} == on ]]; then
            sbc_rates+=(--health-agent "$health_agent")
        fi
    fi
    mkdir -m 0711 -- "$dir"
    [[ $mode == individual ]] || batch=(--evi-batch)
    active_units=("$sbc_unit" "${health_units[@]}")
    if [[ $health_slice ]]; then
        owned_health_slice=$health_slice
        active_units+=("$health_slice")
    fi
    "${service[@]}" --unit="$sbc_unit" "${health_options[@]}" "${verifier_memory[@]}" -p AllowedCPUs=0,1 -p "RuntimeMaxSec=$((seconds + media_seconds + browser_seconds + 105 + analysis_extra))" \
        nsenter -t "$sbc_ns" -n env "${sbc_toolchain[@]}" "LD_LIBRARY_PATH=$engines/lib" "LUMINOR_BENCH_PG_CGROUP=${pg_config[2]}" \
        python3 -B "$here/verify-mixed-cdr.py" "$engines/modules" "$dir/state" "$engines/bin/luminor-cdr-spool" "${pg_config[1]}" \
        "$dir/generator/summary.json" "$dir/result.json" --seconds "$seconds" "${sbc_rates[@]}" --link sbcv --pg-socket "${pg_config[0]}" \
        --publisher-user daemon --opensips "$engines/bin/opensips" --rtpengine "$engines/bin/rtpengine" "${batch[@]}" \
        "${observability_options[@]}" \
        >"$dir/sbc.log" 2>&1 9>&- &
    sbc_runner=$!
    active_runners=("$sbc_runner")
    await_file "$dir/result.ready" "$sbc_runner" "$readiness_seconds"
    active_units+=("$gen_unit")
    "${service[@]}" --unit="$gen_unit" "${generator_memory[@]}" -p AllowedCPUs=3 -p "RuntimeMaxSec=$((seconds + media_seconds + 60 + analysis_extra))" \
        nsenter -t "$gen_ns" -n env "PATH=$generator/path:$PATH" LUMINOR_MIXED_LINK=genv LUMINOR_MIXED_UDP_OBSERVE=1 "LUMINOR_MIXED_CPS=$cps" "${generator_rates[@]}" \
        bash -eu -c '
            cpu=$(sed -n "s/^Cpus_allowed_list:[[:space:]]*//p" /proc/self/status)
            [[ $cpu == 3 ]]
            printf "%s\n" "$cpu" >"$1/generator.cpus"
            shift
            exec bash "$@"
        ' -- "$dir" "$here/run-mixed-cdr-generator.sh" "$seconds" "$tone" "$dir/generator" \
        >"$dir/generator.log" 2>&1 9>&- &
    gen_runner=$!
    active_runners+=("$gen_runner")
    wait "$gen_runner" || gen_rc=$?
    wait "$sbc_runner" || sbc_rc=$?
    if [[ $health_slice ]]; then
        local sibling
        for sibling in "${health_units[@]}"; do stop_owned_unit "$sibling" || sbc_rc=1; done
        stop_owned_unit "$health_slice" || sbc_rc=1
        if ! health_slice_empty "$health_slice"; then
            printf 'Health benchmark slice still populated\n' >&2
            return 1
        fi
        if ((sbc_rc == 0)); then printf '%s\n' "$health_slice" >"$dir/health-teardown.ok"; fi
        owned_health_slice=
    fi
    active_runners=()
    active_units=()
    printf '%s\t%s\t%s\n' "$mode" "$gen_rc" "$sbc_rc" | tee -a "$out/results.tsv"
    if (( gen_rc != 0 || sbc_rc != 0 )); then
        # Keep the comparison balanced when a failed block still has a complete report.
        [[ -f $dir/result.json ]] || return 1
        series_rc=1
    fi
    python3 -c 'import json,sys; assert json.load(open(sys.argv[1]))["affinity"] == [0, 1]' "$dir/result.json"
}

index=0
series_rc=0
for mode; do
    index=$((index+1))
    run_case "$mode" "$index"
done
exit "$series_rc"
