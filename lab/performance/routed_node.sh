#!/bin/bash
set -euo pipefail
umask 077
role=$1
job=$2
mode=${3:-pilot}
host=${4:?máquina reservada}
forwarding=${5:-userspace}
[[ $forwarding == userspace || ( $role == sbc && $mode == hold &&
    ( $forwarding == auto || ( $forwarding == kernel && $host == lightsail ) ) ) ]]
kernel_expected=
if [[ $forwarding == kernel || ( $forwarding == auto && $host == lightsail ) ]]; then kernel_expected=yes; fi
[[ $mode == pilot || $mode == hold ]]
[[ $host == hostinger || $host == lightsail ]]
if [[ $host == hostinger ]]; then
    export PATH="/var/tmp/luminor-p7-sipp377.RvuCFBmY/path:$PATH"
fi
[[ $job =~ ^[a-f0-9]{12}$ && $role =~ ^(sbc|generator)$ ]]
device="lw$job"
run_dir=$PWD
rc2_codec=
if [[ -f rc2/profile.json ]]; then
    [[ $mode == hold && $forwarding == userspace ]]
    rc2_codec=$(python3 -B lab/performance/routed_rc2.py config rc2)
fi
root_link=
keeper=
controller_watcher=
sbc_pid=
inner_capture=
sampler=
finished=
cleanup() {
    local rc=$?
    trap - EXIT
    trap '' TERM INT HUP
    for pid in "$controller_watcher" "$inner_capture" "$sampler" "$sbc_pid" "$keeper"; do
        if [[ $pid ]]; then
            kill -TERM "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
        fi
    done
    if [[ $root_link ]] && ip link show dev "$device" >/dev/null 2>&1; then
        ip link delete "$device" || rc=1
    fi
    if [[ $forwarding != userspace && -e /proc/rtpengine/42 ]]; then
        printf "%s\n" "A tabela de teste 42 permaneceu ativa após o encerramento" >&2
        rc=1
    fi
    if [[ -e host.before ]]; then
        # O socket WireGuard fica no namespace de origem até o kernel liberar a última referência.
        for ((check=0; check<20; check++)); do
            snapshot > host.after || { rc=1; break; }
            if cmp -s host.before host.after; then break; fi
            sleep .1
        done
        if ! cmp -s host.before host.after; then
            printf '%s\n' 'O estado do host divergiu após o encerramento' >&2
            rc=1
        fi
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
    if [[ $forwarding != userspace ]]; then
        if command -v nft >/dev/null; then
            nft -s -j list ruleset | sha256sum || return
        else
            [[ $host == hostinger && $forwarding == auto && ! -e /proc/rtpengine/control ]] || return 1
            iptables-save | sed '/^#/d' | sha256sum || return
            ip6tables-save | sed '/^#/d' | sha256sum || return
        fi
        ss -H -lntu | awk '{ print $1, $5, $6 }' | sort || return
    elif [[ $host == hostinger ]]; then
        ss -H -lun 'sport = :51820' | awk '{ print $(NF-1), $NF }' | sort || return
    fi
}
snapshot > host.before
host_namespace=$(readlink /proc/self/ns/net)
if [[ $mode == hold ]]; then
    expected_calls=${6:?chamadas reservadas}
    expected_caps=${7:?CAPS reservados}
    expected_window=${8:?janela reservada}
    safety_args=("${9:?captura máxima}" "${10:?reserva de disco}" "${11:?reserva de RAM}" "${12:?descritores do gerador}")
    if [[ $rc2_codec ]]; then safety_args+=("rc2-routed-$role"); fi
    limits=$(python3 -B lab/performance/hold_plan.py node "$expected_calls" "$expected_caps" "$expected_window" "${safety_args[@]}")
    read -r lifetime idle_limit free_kib expected_media min_ram_kib sbc_rtp_max watch <<< "$limits"
    available_kib=$(df -Pk . | awk 'NR==2{print $4}')
    if [[ ! $available_kib =~ ^[0-9]+$ || $available_kib -lt $free_kib ]]; then
        printf 'FAIL_RESOURCE_LIMIT disco com %s KiB livres para %s KiB necessários\n' "$available_kib" "$free_kib" >&2
        exit 1
    fi
    available_ram=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
    if [[ ! $available_ram =~ ^[0-9]+$ || $available_ram -lt $min_ram_kib ]]; then
        printf 'FAIL_RESOURCE_LIMIT RAM com %s KiB disponíveis para %s KiB necessários\n' "$available_ram" "$min_ram_kib" >&2
        exit 1
    fi
    if ((watch)); then
        python3 -B lab/performance/routed_resource.py "luminor-perf-${role}-${job}.service" "${safety_args[2]}" > memory-limit.bytes
        exec 3<&0
        python3 -B lab/performance/routed_watch.py "luminor-perf-${role}-${job}.service" 3 </dev/null \
            > controller-watcher.log 2>&1 &
        controller_watcher=$!
        exec 3<&-
        for ((attempt=0; attempt<20; attempt++)); do
            kill -0 "$controller_watcher"
            if [[ -f controller-watcher.ready ]]; then break; fi
            sleep .05
        done
        [[ -f controller-watcher.ready ]]
    fi
else
    lifetime=170
    idle_limit=235
    sbc_rtp_max=20199
fi
unshare --net sleep "$lifetime" &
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
    allowed=192.168.56.10/32,192.168.56.30/32
    source_ip=192.168.56.20
    peer_ip=192.168.56.10
else
    allowed=192.168.56.20/32
    source_ip=192.168.56.10
    peer_ip=192.168.56.20
fi
if [[ $host == hostinger ]]; then
    [[ $endpoint == none ]]
    ns "$wg" set "$device" listen-port 51820 peer "$peer" allowed-ips "$allowed"
else
    [[ $endpoint =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}:51820$ ]]
    ns "$wg" set "$device" peer "$peer" allowed-ips "$allowed" endpoint "$endpoint" persistent-keepalive 10
fi
ns ip addr add "$source_ip/32" dev "$device"
ns ip route add "$peer_ip/32" dev "$device" src "$source_ip"
if [[ $role == sbc ]]; then
    ns ip route add 192.168.56.30/32 dev "$device" src "$source_ip"
    if [[ $forwarding != userspace && -e /proc/rtpengine/42 ]]; then
        printf "%s\n" "A tabela de teste 42 já estava ocupada" >&2
        exit 1
    fi
    nsenter --target "$keeper" --net -- bash "$run_dir/routed_sbc.sh" routed "$mode" "$forwarding" "$host" "$lifetime" "$sbc_rtp_max" </dev/null &
    sbc_pid=$!
else
    ns ip addr add 192.168.56.30/32 dev "$device"
    printf 'READY generator\n'
fi

while read -r -t "$idle_limit" action; do
    action=${action%$'\r'}
    case "$action" in
        probe)
            ns ip route get "$peer_ip" from "$source_ip"
            if ns ping -q -I "$source_ip" -c 5 -i 1 -W 3 "$peer_ip" &&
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
            if [[ $mode == hold ]]; then
                sample_args=()
                if [[ $kernel_expected ]]; then sample_args=(--kernel-table 42); fi
                nsenter --target "$keeper" --net -- python3 -B lab/performance/hold_sampler.py \
                    samples.jsonl "${sample_args[@]}" &
                sampler=$!
            fi
            printf 'RECORDING\n'
            ;;
        stop_record-120|stop_record-240|stop_record-480)
            [[ $role == sbc && $inner_capture ]]
            kill -TERM "$inner_capture"
            wait "$inner_capture"
            inner_capture=
            grep -Fxq '0 packets dropped by kernel' inner-capture.log
            sha256sum sbc.pcap
            python3 -B \
                lab/performance/verify_routed_pcma.py sbc.pcap "${action#stop_record-}" > sbc-rtp.json
            printf 'RECORDED %s\n' "$(sha256sum sbc-rtp.json | cut -d ' ' -f 1)"
            ;;
        stop_hold_record-*)
            [[ $role == sbc && $mode == hold && $inner_capture && $sampler ]]
            [[ $action == "stop_hold_record-$expected_calls-$expected_media-$expected_window" ]]
            count=$expected_calls
            seconds=$expected_media
            window=$expected_window
            capture_status=0 sampler_status=0 rtp_status=0 sip_status=0 metrics_status=1
            kill -TERM "$inner_capture" && wait "$inner_capture" || capture_status=$?
            inner_capture=
            kill -TERM "$sampler" && wait "$sampler" || sampler_status=$?
            sampler=
            if [[ $forwarding == auto && ! $kernel_expected ]]; then
                [[ ! -e /proc/rtpengine/control && ! -e /proc/rtpengine/42 ]]
            fi
            if [[ $rc2_codec ]]; then
                ns python3 -B lab/performance/routed_rc2.py after rc2 "$count" "$seconds" > rc2-after.json || true
            fi
            if [[ $sbc_pid ]]; then
                kill -TERM "$sbc_pid"
                wait "$sbc_pid"
                sbc_pid=
            fi
            # Evite que a dissecação offline de RTP dispute memória com as engines.
            tcpdump -nr sbc.pcap -w sbc-sip.pcap 'udp port 5060' > sbc-sip-capture.log 2>&1 || sip_status=$?
            if ((sip_status == 0)); then
                python3 -B lab/performance/hold_sip.py sbc-sip.pcap --calls "$count" --window "$window" \
                    --leg both > sbc-sip.json || sip_status=$?
            fi
            sip_window=()
            if ((sip_status == 0)); then
                sip_window=(--sip sbc-sip.json)
                metrics_status=0
                python3 -B lab/performance/hold_metrics.py samples.jsonl --sip sbc-sip.json \
                    > sbc-metrics.json || metrics_status=$?
            fi
            analysis_started=$SECONDS
            if [[ $rc2_codec ]]; then
                rc2_args=(sbc.pcap sbc-sip.pcap --codec "$rc2_codec"
                    --calls "$count" --seconds "$seconds" --window "$window" --inputs rc2)
                python3 -B lab/performance/rc2_routed_media.py "${rc2_args[@]}" --audio > sbc-rtp.json || rtp_status=$?
                if ((rtp_status != 0 && sip_status == 0)); then
                    python3 -B lab/performance/rc2_routed_media.py "${rc2_args[@]}" --counts-only > rc2-counts.json || true
                fi
            else
                python3 -B lab/performance/hold_rtp.py inspect sbc.pcap --calls "$count" --seconds "$seconds" \
                    "${sip_window[@]}" > sbc-rtp.json || rtp_status=$?
            fi
            kernel_status=0
            if [[ $kernel_expected ]]; then
                if ((sip_status != 0)); then
                    kernel_status=1
                else
                    python3 -B lab/performance/hold_kernel.py samples.jsonl --sip sbc-sip.json --calls "$count" --max-port "$sbc_rtp_max" \
                        > kernel.json || kernel_status=$?
                fi
                if [[ -e /proc/rtpengine/42 ]]; then kernel_status=1; fi
            fi
            python3 - "$capture_status" "$sampler_status" "$rtp_status" "$sip_status" "$metrics_status" "$kernel_status" "$forwarding" "$((SECONDS - analysis_started))" <<'PY'
import json
from hashlib import file_digest
from pathlib import Path
import sys

capture_rc, sampler_rc, rtp_rc, sip_rc, metrics_rc, kernel_rc = map(int, sys.argv[1:7])
forwarding = sys.argv[7]
digest = None
if Path("samples.jsonl").is_file():
    with Path("samples.jsonl").open("rb") as samples:
        digest = file_digest(samples, "sha256").hexdigest()
complete = "0 packets dropped by kernel" in Path("inner-capture.log").read_text().splitlines()
counts = Path("rc2-counts.json")
proof = Path("rc2-after.json")
print("HOLD_CAPTURE " + json.dumps({"rc2_counts": json.loads(counts.read_bytes())
                                        if counts.is_file() and counts.stat().st_size else None,
                                    "rtp": json.loads(Path("sbc-rtp.json").read_text()) if rtp_rc == 0 else None,
                                    "capture_complete": capture_rc == 0 and complete, "samples_sha256": digest,
                                    "sip": json.loads(Path("sbc-sip.json").read_text()) if sip_rc == 0 else None,
                                    "metrics": json.loads(Path("sbc-metrics.json").read_text()) if metrics_rc == 0 else None,
                                    "capture_status": capture_rc, "sampler_status": sampler_rc,
                                    "rtp_status": rtp_rc, "sip_status": sip_rc, "metrics_status": metrics_rc,
                                    "forwarding": forwarding, "kernel_status": kernel_rc,
                                    "rc2": json.loads(proof.read_bytes())
                                        if proof.is_file() and proof.stat().st_size else None,
                                    "pcap_bytes": Path("sbc.pcap").stat().st_size, "rtp_analysis_s": int(sys.argv[8]),
                                    "auto_path": json.loads(Path("auto-path.json").read_text())
                                        if forwarding == "auto" else None,
                                    "kernel": json.loads(Path("kernel.json").read_text())
                                        if Path("kernel.json").is_file()
                                        and Path("kernel.json").stat().st_size > 0 else None}))
PY
            ;;
        hold-*)
            [[ $role == generator && $mode == hold ]]
            [[ $action == "hold-$expected_calls-$expected_caps-$expected_window" ]]
            count=$expected_calls cps=$expected_caps window=$expected_window
            mkdir "$action"
            cp -- p0-uac.xml p0-uas.xml "$action/"
            if [[ $rc2_codec ]]; then cp -- p0-uas-g729.xml "$action/"; fi
            if (cd "$action"; ns bash "$run_dir/routed_hold.sh" "$count" "$cps" "$window" "$device" "${safety_args[@]}"); then
                printf 'CASE OK %s\n' "$action"
            else
                printf 'CASE FAILED %s\n' "$action"
            fi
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
            if [[ $rc2_codec ]]; then
                ns python3 -B lab/performance/routed_rc2.py sessions rc2
            else
                ns python3 "$run_dir/lab/rtpengine_ng.py" list | python3 -c 'import json,sys; data=json.load(sys.stdin); assert data["result"] == "ok" and not data.get("limit_reached"); print("SESSIONS",len(data["calls"]))'
            fi
            ;;
        finish)
            ns "$wg" show "$device" transfer | awk '{printf "WG bytes rx=%s tx=%s\n",$2,$3}'
            finished=yes
            exit 0
            ;;
        *) exit 2 ;;
    esac
done
