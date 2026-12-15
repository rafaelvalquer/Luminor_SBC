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
port_max=20199
[[ ${2:-pilot} != hold ]] || port_max=20399
media=
signaling=
idle=
cleanup() {
    for pid in "$idle" "$signaling" "$media"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
trap 'exit 0' TERM INT
[[ $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" &&
   -z $(ip route show default) && -z $(ip -6 route show default) ]]
"$runtime/bin/opensips" -C -f "$runtime/opensips-example.cfg" > sip-parse.log 2>&1
media_args=(--config-file=none --interface=192.168.56.20
    --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max="$port_max"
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
else
    "$runtime/bin/rtpengine" "${media_args[@]}" "${forwarding_args[@]}" --foreground --log-stderr > media.log 2>&1 &
fi
media=$!
python3 "$PWD/lab/rtpengine_ng.py" --wait 5 ping > ng-ready.json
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
"$runtime/bin/opensips" -F -P "$PWD/opensips.pid" -f "$runtime/opensips-example.cfg" > sip.log 2>&1 &
signaling=$!
for ((n=0; n<40; n++)); do
    kill -0 "$signaling" "$media"
    if ss -H -lun 'sport = :5060' | grep -Fq '192.168.56.20:5060'; then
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
