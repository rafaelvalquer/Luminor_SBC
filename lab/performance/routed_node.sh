#!/bin/bash
set -euo pipefail
umask 077
role=$1
job=$2
[[ $job =~ ^[a-f0-9]{12}$ && $role =~ ^(sbc|generator)$ ]]
device="lw$job"
run_dir=$PWD
root_link=
keeper=
sbc_pid=
inner_capture=
finished=
cleanup() {
    local rc=$?
    trap - EXIT
    trap '' TERM INT HUP
    for pid in "$inner_capture" "$sbc_pid" "$keeper"; do
        if [[ $pid ]]; then
            kill -TERM "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
        fi
    done
    if [[ $root_link ]] && ip link show dev "$device" >/dev/null 2>&1; then
        ip link delete "$device" || rc=1
    fi
    if [[ -e host.before ]]; then
        snapshot > host.after || rc=1
        cmp -s host.before host.after || rc=1
    fi
    if (( rc == 0 )) && [[ $finished ]]; then
        printf 'TEARDOWN OK\n'
    elif (( rc == 0 )); then
        rc=1
    fi
    exit "$rc"
}
ns() { nsenter --target "$keeper" --net -- "$@"; }
trap cleanup EXIT
trap 'exit 124' TERM INT HUP

wg=/tmp/luminor-routed-74656c36/tools/usr/bin/wg
[[ -x $wg ]]
printf "%s  %s\n" 37dca4cf6f81fa76da5ae36c4cff0207920bc279684a66a0326530c241f99432 "$wg" | sha256sum -c - >&2
snapshot() {
    ip -br address | sort
    ip -4 route show default
    ip -6 route show default | sed -E 's/ expires [0-9]+sec//g'
}
snapshot > host.before
host_namespace=$(readlink /proc/self/ns/net)
unshare --net sleep 170 &
keeper=$!
for ((attempt=0; attempt<40; attempt++)); do
    kill -0 "$keeper"
    if [[ $(readlink "/proc/$keeper/ns/net") != "$host_namespace" ]]; then break; fi
    sleep .05
done
[[ $(readlink "/proc/$keeper/ns/net") != "$host_namespace" ]]
ip link add dev "$device" type wireguard
root_link=yes
ip link set "$device" netns "$keeper"
root_link=
ns ip link set lo up
ns ip link set "$device" mtu 1380 up
[[ -z $(ns ip -4 route show table all default) && -z $(ns ip -6 route show table all default) ]]

"$wg" genkey | ns "$wg" set "$device" private-key /dev/stdin
printf 'KEY %s\n' "$(ns "$wg" show "$device" public-key)"
read -r -t 55 peer endpoint
endpoint=${endpoint%$'\r'}
[[ $peer =~ ^[A-Za-z0-9+/]{43}=$ ]]
if [[ $role == sbc ]]; then
    [[ $endpoint == none ]]
    ns "$wg" set "$device" listen-port 51820 peer "$peer" allowed-ips 192.168.56.10/32,192.168.56.30/32
    ns ip addr add 192.168.56.20/32 dev "$device"
    ns ip route add 192.168.56.10/32 dev "$device" src 192.168.56.20
    ns ip route add 192.168.56.30/32 dev "$device" src 192.168.56.20
    nsenter --target "$keeper" --net -- bash "$run_dir/routed_sbc.sh" routed </dev/null &
    sbc_pid=$!
else
    [[ $endpoint =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}:51820$ ]]
    ns "$wg" set "$device" peer "$peer" allowed-ips 192.168.56.20/32 endpoint "$endpoint" persistent-keepalive 10
    ns ip addr add 192.168.56.10/32 dev "$device"
    ns ip addr add 192.168.56.30/32 dev "$device"
    ns ip route add 192.168.56.20/32 dev "$device" src 192.168.56.10
    printf 'READY generator\n'
fi

while read -r -t 120 action; do
    action=${action%$'\r'}
    case "$action" in
        probe)
            [[ $role == generator ]]
            ns ip route get 192.168.56.20 from 192.168.56.10
            if ns ping -q -I 192.168.56.10 -c 5 -i 1 -W 3 192.168.56.20 &&
               ns "$wg" show "$device" latest-handshakes | awk '$2 > 0 {found=1} END {exit !found}'; then
                printf 'ROUTED OK\n'
            else
                printf 'ROUTED FAILED\n'
            fi
            ;;
        record)
            [[ $role == sbc && -z $inner_capture ]]
            nsenter --target "$keeper" --net -- tcpdump -B 16384 -ni "$device" -w sbc.pcap udp > inner-capture.log 2>&1 &
            inner_capture=$!
            for ((attempt=0; attempt<20; attempt++)); do
                if grep -q 'listening on' inner-capture.log; then break; fi
                sleep .1
            done
            grep -q 'listening on' inner-capture.log
            printf 'RECORDING\n'
            ;;
        stop_record-120|stop_record-240|stop_record-480)
            [[ $role == sbc && $inner_capture ]]
            kill -TERM "$inner_capture"
            wait "$inner_capture"
            inner_capture=
            grep -Fxq '0 packets dropped by kernel' inner-capture.log
            sha256sum sbc.pcap
            PATH=/var/tmp/luminor-p7-sipp377.RvuCFBmY/path:$PATH python3 -B \
                lab/performance/verify_routed_pcma.py sbc.pcap "${action#stop_record-}" > sbc-rtp.json
            printf 'RECORDED %s\n' "$(sha256sum sbc-rtp.json | cut -d ' ' -f 1)"
            ;;
        smoke|cps2|cps4|cps8)
            [[ $role == generator ]]
            case "$action" in
                smoke) count=1; cps=1 ;;
                cps2) count=120; cps=2 ;;
                cps4) count=240; cps=4 ;;
                cps8) count=480; cps=8 ;;
            esac
            mkdir "$action"
            cp -- p0-uac.xml p0-uas.xml "$action/"
            if (cd "$action"; ns bash "$run_dir/routed_generator.sh" "$count" "$cps" "$device"); then
                printf 'CASE OK %s\n' "$action"
            else
                tail -n 3 "$action/capture.log" >&2 || true
                for leg in uac uas; do
                    awk '/Successful call|Failed call|Total Calls created/{print}' "$action/$leg.log" | tail -3 >&2 || true
                done
                printf 'CASE FAILED %s\n' "$action"
            fi
            ;;
        sessions)
            [[ $role == sbc ]]
            ns python3 /tmp/luminor-25375d0-runtime/lab/rtpengine_ng.py list | python3 -c 'import json,sys; data=json.load(sys.stdin); assert data["result"] == "ok" and not data.get("limit_reached"); print("SESSIONS",len(data["calls"]))'
            ;;
        finish)
            ns "$wg" show "$device" transfer | awk '{printf "WG bytes rx=%s tx=%s\n",$2,$3}'
            finished=yes
            exit 0
            ;;
        *) exit 2 ;;
    esac
done
