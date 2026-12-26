#!/usr/bin/env bash
set -euo pipefail
umask 077
script=$(realpath -e -- "$0")
here=$(dirname -- "$script")
trial=$(realpath -m -- "${1:?informe um diretório novo de evidências}")
if [[ ${2:-} != --inner ]]; then
    [[ $# == 1 && $EUID == 0 ]]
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
    CGO_ENABLED=0 GOCACHE="$scratch/go-cache" go build -trimpath -o "$stage/luminor-probe" "$here/virtio_guest.go"
    for tool in /usr/sbin/ip /usr/bin/tcpdump; do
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
    timeout --kill-after=10 120 unshare --net --pid --fork --kill-child --mount-proc \
        bash "$script" "$trial" --inner "$scratch" "$kversion" "$before" || rc=$?
    snapshot_host > "$trial/host-after.jsonl"
    cmp "$trial/host-before.jsonl" "$trial/host-after.jsonl" || rc=1
    printf '%s\n' "$rc" > "$trial/run-status"
    if [[ $rc == 0 ]]; then
        if python3 -B "$here/audit_virtio_probe.py" "$trial" > "$trial/audit.tmp"; then
            mv -- "$trial/audit.tmp" "$trial/audit.json"
            [[ $scratch == /dev/shm/luminor-virtio.* && -d $scratch && ! -L $scratch ]]
            rm -r -- "$scratch"
        else
            rm -f -- "$trial/audit.tmp"
            rc=1
        fi
    fi
    printf '%s\n' "$rc" > "$trial/result-status"
    (cd "$trial" && find . -type f ! -path ./manifest.sha256 -print0 | sort -z | xargs -0 sha256sum > manifest.sha256)
    exit "$rc"
fi
[[ $# == 5 && $$ == 1 && $(readlink /proc/self/ns/net) != "$5" ]]
scratch=$3 kversion=$4
ip tuntap add dev p5tap mode tap
ip addr add 192.168.58.10/24 dev p5tap
ip link set p5tap up
[[ -z $(ip -4 route show table all default) && -z $(ip -6 route show table all default) ]]
ip -j -d link show > "$trial/namespace-links.json"
ip -j -4 route show table all > "$trial/namespace-routes.json"
ip -j -6 route show table all > "$trial/namespace-routes-ipv6.json"
readlink /proc/self/ns/net > "$trial/namespace-id"
tcpdump -Z root -i p5tap -n --immediate-mode -U -s 0 -w "$trial/host.pcap" 'udp port 23876' > "$trial/host-tcpdump.log" 2>&1 &
capture=$!
guest=
cleanup() {
    if [[ $guest ]]; then
        kill -TERM "$guest" 2>/dev/null || true
        wait "$guest" || true
    fi
    if [[ $capture ]]; then
        kill -INT "$capture" 2>/dev/null || true
        wait "$capture" || true
    fi
}
trap cleanup EXIT
trap 'exit 124' INT TERM HUP
deadline=$((SECONDS + 5))
until grep -q 'listening on p5tap' "$trial/host-tcpdump.log"; do
    ((SECONDS < deadline))
    kill -0 "$capture"
    sleep .05
done
qemu-system-x86_64 -machine q35,accel=tcg -cpu max -smp 2 -m 256 -nodefaults \
    -display none -monitor none -no-reboot -serial "file:$trial/guest-console.log" \
    -serial "file:$trial/guest-proof.log" \
    -kernel "/boot/vmlinuz-$kversion" -initrd "$scratch/initrd" \
    -append 'rdinit=/luminor-probe console=ttyS0,115200n8 panic=5' \
    -netdev tap,id=p5,ifname=p5tap,script=no,downscript=no,vhost=off \
    -device virtio-net-pci,netdev=p5,mac=52:54:00:58:00:20 \
    > "$trial/qemu.log" 2>&1 &
guest=$!
deadline=$((SECONDS + 60))
until grep -qs 'LUMINOR_GUEST_READY=1' "$trial/guest-proof.log"; do
    ((SECONDS < deadline))
    kill -0 "$guest"
    sleep .1
done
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
wait "$guest"
guest=
ip -j -s link show dev p5tap > "$trial/host-link-after.json"
kill -INT "$capture"
wait "$capture"
capture=
grep -q 'LUMINOR_GUEST_STATUS=0' "$trial/guest-proof.log"
grep -q 'Power down' "$trial/guest-console.log"
