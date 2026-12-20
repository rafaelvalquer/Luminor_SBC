#!/bin/bash
set -euo pipefail
umask 077
if [[ -f runtime.index ]]; then
    IFS= read -r runtime < runtime.index
    [[ $runtime =~ ^/var/tmp/luminor-candidate-[0-9a-f]{7}\.[A-Za-z0-9]+/runtime\.[A-Za-z0-9]+$ ]]
    [[ $(realpath -e "$runtime") == "$runtime" ]]
    (cd "$runtime"; tail -n +2 "$OLDPWD/runtime.index" | sha256sum -c --strict - >&2)
else
    runtime=/tmp/luminor-25375d0-runtime
sha256sum -c - <<EOF >&2
29f2d909bf0d4443dd74f71d53913f2881d7866cae97d4376575114327534087  $runtime/bin/opensips
702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8  $runtime/bin/rtpengine
6cadd6ed64ed7403bd17be4c3d869a188c2df0ca19332fa9e021ba4a8e909870  $runtime/opensips-example.cfg
EOF
fi
export LD_LIBRARY_PATH="$runtime/lib:$runtime/modules" PYTHONDONTWRITEBYTECODE=1
forwarding=${3:-userspace}
[[ $forwarding == userspace || $forwarding == kernel || $forwarding == auto ]]
host=${4:-}
if [[ $forwarding == auto ]]; then
    [[ ${1:-} == routed && ${2:-} == hold && -f runtime.index ]]
    [[ $host == lightsail || $host == hostinger ]]
    [[ ! -e /proc/rtpengine/42 ]]
    if [[ $host == hostinger ]]; then [[ ! -e /proc/rtpengine/control ]]; fi
fi
port_max=${6:-20199}
[[ $port_max =~ ^[0-9]{5}$ && $port_max -ge 20199 && $port_max -le 65535 ]]
media=
signaling=
idle=
trace_binary=
traced=
trace_identity() {
    [[ $traced =~ ^[1-9][0-9]*$ && /proc/$traced/exe -ef "$runtime/bin/rtpengine" &&
       $(readlink "/proc/$traced/ns/net") == "$(readlink /proc/self/ns/net)" &&
       $(awk '$1=="TracerPid:" {print $2}' "/proc/$traced/status") == "$media" ]]
}
trace_fdsize() {
    awk '$1=="FDSize:" && $2>0 {print $2; ok=1} END {exit !ok}' "/proc/$traced/status"
}
finish_trace() {
    local rc=0
    if ! trace_identity || ! trace_fdsize > socket-trace/fdsize.before-stop || ! kill -TERM "$traced"; then
        rc=1
        kill -TERM "$media" 2>/dev/null || true
    fi
    for ((attempt=0; attempt<50; attempt++)); do
        if ! kill -0 "$media" 2>/dev/null; then break; fi
        sleep .1
    done
    if kill -0 "$media" 2>/dev/null; then
        kill -KILL "$media" 2>/dev/null || true
        rc=1
    fi
    wait "$media" || rc=1
    ((rc == 0)) && [[ ! /proc/$traced/exe -ef "$runtime/bin/rtpengine" ]] &&
        grep -Eq '(^|[[:space:]])(socket|bind|epoll_ctl)\(' socket-trace/syscalls.log || return 1
    python3 -B - "$trace_expected" > socket-trace/proof.json <<'PY2'
import hashlib
import json
from pathlib import Path
import sys

root = Path("socket-trace")
names = ("syscalls.log", "processes.txt", "fdsize.ready", "fdsize.before-stop", "strace-version.log")
hashes = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}
print(json.dumps({"instrumentacao": "strace_socket_bind_epoll_ctl",
                  "strace_sha256": sys.argv[1], "sha256": hashes,
                  "fdsize_ready": int((root / "fdsize.ready").read_text()),
                  "fdsize_before_stop": int((root / "fdsize.before-stop").read_text())}))
PY2
}
cleanup() {
    local rc=$?
    trap - EXIT
    for pid in "$idle" "$signaling"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    if [[ $media ]]; then
        if [[ $trace_binary ]]; then
            finish_trace || rc=1
        else
            kill -TERM "$media" 2>/dev/null || true
            wait "$media" || true
        fi
    fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 0' TERM INT
[[ -z $(ip route show default) && -z $(ip -6 route show default) ]]
if [[ $(readlink /proc/self/ns/net) == "$(readlink /proc/1/ns/net)" ]]; then
    [[ ${LUMINOR_PERF_CONTAINER:-} == 1 && -f /.dockerenv && $(ip -o link show | wc -l) -eq 1 ]]
    ip link show dev lo >/dev/null
fi
sip_config="$runtime/opensips-example.cfg"
ng_port=2223
rc2=
if [[ -n ${LUMINOR_PERF_RYZEN_PARTITIONS:-} ]]; then
    [[ ${LUMINOR_PERF_RYZEN_PARTITIONS} =~ ^[2-8]$ &&
       ${LUMINOR_PERF_CONTAINER:-} == 1 && -f /.dockerenv &&
       $(ip -o link show | wc -l) -eq 1 && ${1:-} == routed && ${2:-} == hold &&
       $forwarding == userspace && ! -e runtime.index && ! -e rc2/profile.json ]]
    sip_config="$PWD/pcma-shard/opensips-benchmark.cfg"
fi
if [[ -f rc2/profile.json ]]; then
    [[ ${1:-} == routed && ${2:-} == hold && $forwarding == userspace && -f runtime.index ]]
    rc2=yes
    ng_port=$(python3 -B lab/performance/routed_rc2.py configure rc2 "$runtime")
    [[ $ng_port =~ ^2223[01]$ ]]
    sip_config="$PWD/opensips.cfg"
fi
if [[ -f socket-trace.index ]]; then
    [[ ${1:-},${2:-},$host,$forwarding == routed,hold,lightsail,userspace && -f runtime.index &&
       ! $rc2 && ! ${LUMINOR_PERF_CONTAINER:-} && ! ${LUMINOR_PERF_RYZEN_PARTITIONS:-} &&
       $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" &&
       $(ip -o link show | wc -l) -eq 1 ]]
    mapfile -t trace_index < socket-trace.index
    [[ ${#trace_index[@]} == 2 ]]
    trace_binary=${trace_index[0]} trace_expected=${trace_index[1]}
    [[ $trace_binary =~ ^/var/tmp/luminor-[A-Za-z0-9._-]+(/[A-Za-z0-9_-][A-Za-z0-9._-]*)*/strace$ &&
       $trace_expected =~ ^[0-9a-f]{64}$ && -f $trace_binary && -x $trace_binary &&
       $(realpath -e -- "$trace_binary") == "$trace_binary" ]]
    printf '%s  %s\n' "$trace_expected" "$trace_binary" | sha256sum -c --strict - >&2
    mkdir -m700 -- socket-trace
    trace_env=(env -u LD_LIBRARY_PATH)
    if [[ $trace_binary == */usr/bin/strace ]]; then
        trace_lib="${trace_binary%/usr/bin/strace}/usr/lib/x86_64-linux-gnu"
        if [[ -e $trace_lib || -L $trace_lib ]]; then
            [[ -d $trace_lib && $(realpath -e -- "$trace_lib") == "$trace_lib" ]]
            trace_env=(env "LD_LIBRARY_PATH=$trace_lib")
        fi
    fi
    trace_help=$("${trace_env[@]}" "$trace_binary" --help)
    grep -Fq -- --kill-on-exit <<< "$trace_help"
    "${trace_env[@]}" "$trace_binary" --version > socket-trace/strace-version.log
fi
"$runtime/bin/opensips" -C -f "$sip_config" > sip-parse.log 2>&1
media_args=(--config-file=none --interface=192.168.56.20
    --listen-ng="127.0.0.1:$ng_port" --port-min=20000 --port-max="$port_max"
    --delete-delay=0 --offer-timeout=15 --silent-timeout=15 --timeout=15)
forwarding_args=(--table=-1)
if [[ $forwarding == kernel || ( $forwarding == auto && $host == lightsail ) ]]; then
    [[ -f runtime.index && ${2:-pilot} == hold ]]
    # O namespace e a tabela são exclusivos da rodada. Nunca toque na chain do host.
    [[ -w /proc/rtpengine/control && ! -e /proc/rtpengine/42 ]]
    [[ -z $(ip -4 route show table all default) && -z $(ip -6 route show table all default) ]]
    rule_args=(--table=42 --nftables-chain=lpbench_rtp
        --nftables-base-chain=INPUT --nftables-family=ip)
    "$runtime/bin/rtpengine" "${media_args[@]}" "${rule_args[@]}" --nftables-start > kernel-init.log 2>&1
    iptables-nft -D INPUT -p udp -j lpbench_rtp
    iptables-nft -A INPUT -p udp --dport "20000:$port_max" -j lpbench_rtp
    "$runtime/bin/rtpengine" "${media_args[@]}" "${rule_args[@]}" --nftables-status >> kernel-init.log 2>&1
    [[ ! -e /proc/rtpengine/42 ]]
    nft list ruleset > kernel-rules.netns.txt
    forwarding_args=(--table=42 --no-fallback --nftables-chain=)
fi
if [[ $forwarding == auto ]]; then
    awk '$2=="bin/rtpengine" { print $1, "rtpengine" }' runtime.index > auto-runtime.sha256
    cat > auto-media.conf <<EOF
[rtpengine]
interface = 192.168.56.20
listen-ng = 127.0.0.1:2223
port-min = 20000
port-max = $port_max
delete-delay = 0
offer-timeout = 15
silent-timeout = 15
timeout = 15
EOF
    LUMINOR_MEDIA_MODE=AUTO LUMINOR_MEDIA_KERNEL_TABLE=42 LUMINOR_MEDIA_NFT_CHAIN=lpbench_rtp \
        python3 -B lab/performance/routed_auto.py "$runtime/bin/rtpengine" "$PWD/auto-media.conf" > media.log 2>&1 &
elif [[ $rc2 ]]; then
    LD_PRELOAD="$PWD/rc2/libbcg729.so.0" "$runtime/bin/rtpengine" "${media_args[@]}" "${forwarding_args[@]}" \
        --foreground --log-stderr > media.log 2>&1 &
elif [[ $trace_binary ]]; then
    env -u LD_LIBRARY_PATH prlimit --fsize=8388608:8388608 -- "${trace_env[@]}" \
        "$trace_binary" --kill-on-exit -f -ttt -T -e trace=socket,bind,epoll_ctl \
        -E "LD_LIBRARY_PATH=$LD_LIBRARY_PATH" -o socket-trace/syscalls.log -- \
        "$runtime/bin/rtpengine" "${media_args[@]}" "${forwarding_args[@]}" --foreground --log-stderr > media.log 2>&1 &
else
    "$runtime/bin/rtpengine" "${media_args[@]}" "${forwarding_args[@]}" --foreground --log-stderr > media.log 2>&1 &
fi
media=$!
if [[ $rc2 ]]; then
    printf '%s\n' "$media" > rc2-media.pid
    python3 -B lab/performance/routed_rc2.py before rc2 > rc2-before.json
else
    python3 "$PWD/lab/rtpengine_ng.py" --wait 5 ping > ng-ready.json
fi
if [[ $forwarding == auto ]]; then
    [[ $(readlink "/proc/$media/exe") == "$runtime/bin/rtpengine" ]]
    if [[ $host == lightsail ]]; then
        grep -Fxq 'RTPengine AUTO: requesting kernel table 42' media.log
        grep -zFxq -- '--table=42' "/proc/$media/cmdline"
        [[ -e /proc/rtpengine/42 ]]
        printf '%s\n' '{"effective":"kernel","table":42,"decision":"requesting kernel table 42"}' > auto-path.json
    else
        grep -Fxq 'RTPengine AUTO: userspace fallback: kernel module is unavailable in this environment' media.log
        grep -zFxq -- '--table=-1' "/proc/$media/cmdline"
        [[ ! -e /proc/rtpengine/control && ! -e /proc/rtpengine/42 ]]
        printf '%s\n' '{"effective":"userspace","table":-1,"decision":"kernel module unavailable"}' > auto-path.json
    fi
fi
opensips_memory=()
if [[ -n ${LUMINOR_PERF_SBC_SHM_MIB:-} ]]; then
    [[ ${LUMINOR_PERF_CONTAINER:-} == 1 && -f /.dockerenv &&
       $(ip -o link show | wc -l) -eq 1 && $forwarding == userspace ]]
    case "$LUMINOR_PERF_SBC_SHM_MIB" in
        32|64) ;;
        96|128) [[ ${LUMINOR_PERF_RYZEN_PARTITIONS:-} =~ ^[2-8]$ && -f pcma-shard/partitions.json ]] ;;
        *) exit 2 ;;
    esac
    opensips_memory=(-m "$LUMINOR_PERF_SBC_SHM_MIB")
fi
"$runtime/bin/opensips" "${opensips_memory[@]}" -F -P "$PWD/opensips.pid" -f "$sip_config" > sip.log 2>&1 &
signaling=$!
for ((n=0; n<40; n++)); do
    kill -0 "$signaling" "$media"
    if ss -H -lun 'sport = :5060' | grep -Fq '192.168.56.20:5060'; then
        if [[ $trace_binary ]]; then
            read -r traced extra <<< "$(< "/proc/$media/task/$media/children")"
            [[ ! $extra ]] && trace_identity
            trace_fdsize > socket-trace/fdsize.ready
            printf 'strace=%s\nrtpengine=%s\n' "$media" "$traced" > socket-trace/processes.txt
        fi
        printf 'READY SBC\n'
        if [[ ${1:-} == routed ]]; then
            sleep "${5:-320}" & idle=$!
            wait "$idle"
            exit 0
        fi
        read -r -t 110 _ || true
        exit 0
    fi
    sleep .1
done
exit 1
