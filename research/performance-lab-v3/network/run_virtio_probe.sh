#!/usr/bin/env bash
set -euo pipefail
umask 077
script=$(realpath -e -- "$0")
here=$(dirname -- "$script")
trace=${LUMINOR_VIRTIO_SCHED_TRACE:-0}
[[ $trace == 0 || $trace == 1 ]]
trial=$(realpath -m -- "${1:?informe um diretório novo de evidências}")
if [[ ${2:-} != --inner ]]; then
    [[ $# -ge 1 && $# -le 3 && $EUID == 0 ]]
    runtime= deadline_seconds=120 profile=${3:-c10} evidence_size=96M
    if [[ $# -ge 2 ]]; then
        runtime=$(realpath -e -- "$2")
        deadline_seconds=180
    fi
    case $profile in
        c10) ;;
        c128|c128-drain|c128-shards|c128-shards-drain)
            [[ $runtime ]]
            [[ $(df -Pk /dev/shm | awk 'END {print $4}') -ge 2097152 ]] || {
                printf 'c128 requer 2048 MiB livres em /dev/shm\n' >&2
                exit 2
            }
            [[ $(awk '$1 == "MemAvailable:" {print $2}' /proc/meminfo) -ge 4194304 ]] || {
                printf 'c128 requer 4096 MiB de RAM disponível no host\n' >&2
                exit 2
            }
            evidence_size=512M
            ;;
        *) printf 'Perfil VirtIO inválido: %s\n' "$profile" >&2; exit 2 ;;
    esac
    if [[ $trace == 1 ]]; then
        [[ $runtime ]]
    fi
    exec 9>>/dev/shm/luminor-epoll-abba.lock
    flock -n 9
    mkdir -- "$trial"
    scratch=$(mktemp -d /dev/shm/luminor-virtio.XXXXXXXX)
    printf '%s\n' "$scratch" > "$trial/scratch"
    kversion=6.12.122+deb13-amd64
    test -s "/boot/vmlinuz-$kversion"
    test -s "/boot/initrd.img-$kversion"
    stage="$scratch/stage"
    mkdir "$stage"
    CGO_ENABLED=0 GOCACHE="$scratch/go-cache" go build -trimpath -o "$stage/luminor-probe" \
        "$here/virtio_guest.go" "$here/virtio_bridge_guest.go"
    tools=(/usr/sbin/ip /usr/bin/tcpdump)
    if [[ $runtime ]]; then
        tools+=(/usr/bin/sipp)
        if [[ $profile == c128-shards* ]]; then tools+=(/usr/bin/taskset); fi
        python3 -B "$here/virtio_bridge_host.py" prepare "$trial" "$stage/bridge" "$runtime" "$profile"
        truncate -s "$evidence_size" "$scratch/evidence.raw"
        mkfs.ext4 -q -F "$scratch/evidence.raw"
    fi
    for tool in "${tools[@]}"; do
        cp -L --parents "$tool" "$stage/"
        while read -r lib; do
            # Preserve os links /lib e /lib64 do initramfs com usrmerge.
            case $lib in /lib/* | /lib64/*) lib="/usr$lib" ;; esac
            cp -L --parents "$lib" "$stage/"
        done < <(
            ldd "$tool" | awk '$3 ~ /^\// {print $3} $1 ~ /^\// {print $1}'
        )
    done
    mkdir -p "$stage/etc"
    printf 'root:x:0:0:root:/root:/bin/sh\n' > "$stage/etc/passwd"
    printf 'root:x:0:\n' > "$stage/etc/group"
    cp -- "/boot/initrd.img-$kversion" "$scratch/initrd"
    (cd "$stage" && find . -print0 | cpio -o -0 -H newc --quiet | gzip -n) >> "$scratch/initrd"
    sha256sum "/boot/vmlinuz-$kversion" "/boot/initrd.img-$kversion" "$scratch/initrd" "$stage/luminor-probe" > "$trial/inputs.sha256"
    command -v qemu-system-x86_64
    qemu-system-x86_64 --version > "$trial/qemu-version.txt"
    before=$(readlink /proc/self/ns/net)
    printf '%s\n' "$before" > "$trial/host-namespace-id"
    snapshot_host() {
        ip -j addr show
        ip -j -4 route show table all
        ip -j -6 route show table all
    }
    snapshot_host > "$trial/host-before.jsonl"
    rc=0
    timeout --kill-after=10 "$deadline_seconds" unshare --net --pid --fork --kill-child --mount-proc \
        bash "$script" "$trial" --inner "$scratch" "$kversion" "$before" "$runtime" "$profile" || rc=$?
    if [[ $runtime ]]; then
        if [[ -f $scratch/host.pcap ]]; then cp -- "$scratch/host.pcap" "$trial/host.pcap"; fi
        mkdir -- "$trial/guest"
        debugfs -R "rdump / \"$trial/guest\"" "$scratch/evidence.raw" > "$trial/debugfs.log" 2>&1 || rc=1
    fi
    snapshot_host > "$trial/host-after.jsonl"
    cmp "$trial/host-before.jsonl" "$trial/host-after.jsonl" || rc=1
    printf '%s\n' "$rc" > "$trial/run-status"
    if [[ $rc == 0 ]]; then
        auditor=audit_virtio_probe.py
        if [[ $runtime ]]; then auditor=audit_virtio_bridge.py; fi
        if python3 -B "$here/$auditor" "$trial" > "$trial/audit.tmp" 2> "$trial/audit-errors.log"; then
            mv -- "$trial/audit.tmp" "$trial/audit.json"
            [[ $scratch == /dev/shm/luminor-virtio.* && -d $scratch && ! -L $scratch ]]
            rm -r -- "$scratch"
        else
            cat "$trial/audit-errors.log" >&2
            rm -f -- "$trial/audit.tmp"
            rc=1
        fi
    fi
    if [[ $profile != c10 ]]; then
        gap_rc=0
        python3 -B "$here/audit_virtio_egress_gap.py" "$trial" --max-gap-ms 100 \
            > "$trial/egress-gap.json" 2> "$trial/egress-gap-errors.log" || gap_rc=$?
        printf '%s\n' "$gap_rc" > "$trial/egress-gap-status"
        if [[ $rc == 0 && $gap_rc != 0 ]]; then rc=$gap_rc; fi
    fi
    if [[ $profile == *-drain ]]; then
        drain_rc=0
        python3 -B "$here/audit_virtio_delete_drain.py" "$trial" \
            > "$trial/delete-drain.json" 2> "$trial/delete-drain-errors.log" || drain_rc=$?
        printf '%s\n' "$drain_rc" > "$trial/delete-drain-status"
        if [[ $rc == 0 && $drain_rc != 0 ]]; then rc=$drain_rc; fi
    fi
    if [[ $profile == c128-shards* ]]; then
        load_rc=0
        python3 -B "$here/audit_virtio_bridge.py" "$trial" --load-only \
            > "$trial/load-audit.json" 2> "$trial/load-audit-errors.log" || load_rc=$?
        printf '%s\n' "$load_rc" > "$trial/load-audit-status"
        if [[ $rc == 0 && $load_rc != 0 ]]; then rc=$load_rc; fi
    fi
    printf '%s\n' "$rc" > "$trial/result-status"
    (cd "$trial" && find . -type f ! -path ./manifest.sha256 -print0 | sort -z | xargs -0 sha256sum > manifest.sha256)
    exit "$rc"
fi
[[ $# == 7 && $$ == 1 && $(readlink /proc/self/ns/net) != "$5" ]]
scratch=$3 kversion=$4 runtime=$6 profile=$7
tap_address=192.168.58.10
wire_filter='udp port 23876'
guest_drives=()
qemu=(qemu-system-x86_64)
vcpus=2
guest_memory=256
wire_path="$trial/host.pcap"
capture_command=(tcpdump)
capture_options=(--immediate-mode -U)
relay_max=14040
if [[ $profile == c128-shards* ]]; then relay_max=14512; fi
if [[ $runtime ]]; then
    tap_address=192.168.56.20
    wire_filter='ip and udp and host 192.168.56.20'
    guest_drives=(-drive "if=virtio,file=$scratch/evidence.raw,format=raw,cache=writeback")
    qemu=(taskset -c 24,26,28,30 qemu-system-x86_64)
    vcpus=4
    guest_memory=512
    wire_path="$scratch/host.pcap"
    capture_command=(taskset -c 12 tcpdump)
    capture_options=(--immediate-mode -B 32768)
    if [[ $profile != c10 ]]; then
        guest_memory=1536
        capture_options=(-B 65536)
    fi
fi
ip tuntap add dev p5tap mode tap
ip addr add "$tap_address/24" dev p5tap
ip link set p5tap up
[[ -z $(ip -4 route show table all default) && -z $(ip -6 route show table all default) ]]
ip -j -d link show > "$trial/namespace-links.json"
ip -j -4 route show table all > "$trial/namespace-routes.json"
ip -j -6 route show table all > "$trial/namespace-routes-ipv6.json"
readlink /proc/self/ns/net > "$trial/namespace-id"
"${capture_command[@]}" -Z root -i p5tap -n "${capture_options[@]}" -s 0 -w "$wire_path" "$wire_filter" > "$trial/host-tcpdump.log" 2>&1 &
capture=$!
guest= rtp= opensips= ng_capture= sampler= sched_observer=
cleanup() {
    if [[ $guest ]]; then
        kill -TERM "$guest" 2>/dev/null || true
        wait "$guest" || true
    fi
    if [[ $sched_observer && $rtp ]]; then kill -CONT "$rtp" 2>/dev/null || true; fi
    for pid in "$sched_observer" "$sampler" "$opensips" "$rtp"; do
        if [[ $pid ]]; then
            kill -TERM "$pid" 2>/dev/null || true
            wait "$pid" || true
        fi
    done
    for pid in "$capture" "$ng_capture"; do
        if [[ $pid ]]; then
            kill -INT "$pid" 2>/dev/null || true
            wait "$pid" || true
        fi
    done
}
trap cleanup EXIT
trap 'exit 124' INT TERM HUP
deadline=$((SECONDS + 5))
until grep -qs 'listening on p5tap' "$trial/host-tcpdump.log"; do
    ((SECONDS < deadline))
    kill -0 "$capture"
    sleep .05
done
if [[ $runtime ]]; then
    ip link set lo up
    taskset -c 14 tcpdump -Z root -i lo -n --immediate-mode -U -s 0 -w "$trial/ng.pcap" 'udp port 2223' \
        > "$trial/ng-tcpdump.log" 2>&1 &
    ng_capture=$!
    deadline=$((SECONDS + 5))
    until grep -qs 'listening on lo' "$trial/ng-tcpdump.log"; do
        ((SECONDS < deadline))
        kill -0 "$ng_capture"
        sleep .05
    done
    env "LD_LIBRARY_PATH=$runtime/lib:$runtime/modules" taskset -c 16,18,20,22 "$runtime/bin/rtpengine" \
        --config-file=none --interface=192.168.56.20 --listen-ng=127.0.0.1:2223 \
        --port-min=12000 --port-max="$relay_max" --delete-delay=0 --table=-1 \
        --foreground --log-stderr --num-threads=4 > "$trial/rtpengine.log" 2>&1 &
    rtp=$!
    python3 -B "$here/virtio_bridge_host.py" wait-ng "$rtp"
    env "LD_LIBRARY_PATH=$runtime/lib:$runtime/modules" taskset -c 16,18,20,22 "$runtime/bin/opensips" \
        -m 128 -F -P "$scratch/opensips.pid" -f "$trial/opensips.cfg" > "$trial/opensips.log" 2>&1 &
    opensips=$!
    deadline=$((SECONDS + 15))
    until grep -qs 'Listening on' "$trial/opensips.log" &&
            ss -Hlun | awk '$4 == "192.168.56.20:5060" {found=1} END {exit !found}'; do
        ((SECONDS < deadline))
        kill -0 "$opensips"
        sleep .05
    done
    python3 -B "$here/virtio_bridge_host.py" sample "$trial" "$rtp" "$opensips" &
    sampler=$!
    if [[ $trace == 1 ]]; then
        taskset -c 10 unshare --mount --propagation private python3 -B \
            "$here/virtio_sched_trace.py" "$trial" "$rtp" > "$trial/rtp-sched.log" 2>&1 &
        sched_observer=$!
        deadline=$((SECONDS + 8))
        until [[ -f $trial/rtp-sched-ready ]]; do
            ((SECONDS < deadline))
            kill -0 "$sched_observer"
            sleep .05
        done
    fi
fi
if [[ $runtime ]]; then
    ip -j -s link show dev p5tap > "$trial/host-link-before.json"
fi
"${qemu[@]}" -machine q35,accel=tcg -cpu max -smp "$vcpus" -m "$guest_memory" -nodefaults \
    -display none -monitor none -no-reboot -serial "file:$trial/guest-console.log" \
    -serial "file:$trial/guest-proof.log" \
    -kernel "/boot/vmlinuz-$kversion" -initrd "$scratch/initrd" \
    -append 'rdinit=/luminor-probe console=ttyS0,115200n8 panic=5' \
    -netdev tap,id=p5,ifname=p5tap,script=no,downscript=no,vhost=off \
    -device virtio-net-pci,netdev=p5,mac=52:54:00:58:00:20 "${guest_drives[@]}" \
    > "$trial/qemu.log" 2>&1 &
guest=$!
deadline=$((SECONDS + 60))
until grep -qs 'LUMINOR_GUEST_READY=1' "$trial/guest-proof.log"; do
    ((SECONDS < deadline))
    kill -0 "$guest"
    sleep .1
done
if [[ ! $runtime ]]; then
    ip -j -s link show dev p5tap > "$trial/host-link-before.json"
python3 -B - > "$trial/echo.json" <<'PY'
import json
import secrets
import socket
import time

with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
    client.bind(("192.168.58.10", 0))
    client.connect(("192.168.58.20", 23876))
    client.settimeout(2)
    nonce = secrets.token_bytes(16)
    durations = []
    for seq in range(100):
        payload = seq.to_bytes(4, "big") + nonce
        start = time.monotonic_ns()
        client.send(payload)
        reply = client.recv(64)
        if reply != payload:
            raise RuntimeError(f"eco divergente em {seq}")
        durations.append(time.monotonic_ns() - start)
        time.sleep(.02)
    print(json.dumps({"packets": len(durations), "nonce": nonce.hex(), "rtt_ns": durations}))
PY
fi
wait "$guest"
guest=
if [[ $runtime ]]; then
    kill -0 "$rtp" "$opensips"
    python3 -B "$here/virtio_bridge_host.py" drain "$trial"
    if [[ $sched_observer ]]; then
        kill -TERM "$sched_observer"
        wait "$sched_observer"
        sched_observer=
    fi
    kill -TERM "$sampler"
    wait "$sampler"
    sampler=
    kill -TERM "$opensips" "$rtp"
    wait "$opensips"
    wait "$rtp"
    opensips= rtp=
    python3 -B "$here/virtio_bridge_host.py" stopped "$trial"
    kill -INT "$ng_capture"
    wait "$ng_capture"
    ng_capture=
fi
ip -j -s link show dev p5tap > "$trial/host-link-after.json"
kill -INT "$capture"
wait "$capture"
capture=
grep -q 'LUMINOR_GUEST_STATUS=0' "$trial/guest-proof.log"
grep -q 'Power down' "$trial/guest-console.log"
