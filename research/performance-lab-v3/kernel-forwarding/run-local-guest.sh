#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

if (( EUID != 0 || $# < 1 || $# > 2 )); then
    printf 'Uso: unshare --mount --propagation private bash %s DIRETORIO_DE_EVIDENCIAS [RUNTIME_OPENSIPS]\n' "$0" >&2
    exit 2
fi
if [[ $(readlink /proc/self/ns/mnt) == "$(readlink /proc/1/ns/mnt)" ]]; then
    printf 'Execute em um namespace de montagem privado.\n' >&2
    exit 2
fi
mount --make-rprivate /

source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
repo=$(cd -- "$source_dir/../../.." && pwd -P)
output_root=$(realpath -e -- "$1")
[[ -d $output_root && -w $output_root ]]
cd -- "$repo"
inputs=(
    lab/rtpengine_ng.py
    lab/verify-rc2-kernel-flows.py
    research/performance-lab-v3/kernel-forwarding/verify_additional_media.py
    research/performance-lab-v3/kernel-forwarding/verify_hybrid_reoffer.py
    research/performance-lab-v3/kernel-forwarding/verify_kernel_cohort.py
    research/performance-lab-v3/kernel-forwarding/verify_kernel_cpu_control.py
    benchmarks/capacity-cps10/results/qualification/local_passthrough_g729_q1/uac.g729
)
version=12.5.1.31-1+deb13u1
sip_inputs=()
if (( $# == 2 )); then
    runtime=$(realpath -e -- "$2")
    [[ -x $runtime/bin/opensips && -d $runtime/modules && -d $runtime/lib ]]
    sip_inputs=(
        lab/check-p2-deferred-reinvite-sip.py
        lab/sip_cancel.py
        engines/opensips/{compile-trunks,render_routing_numbers_v2,routing_numbers_v2,routing_plan_v2,routing_v2_egress_policies,simulate_routing_numbers_v2}.py
        engines/opensips/templates/p0.cfg
        research/performance-lab-v3/kernel-forwarding/verify_kernel_sip.py
    )
fi

run=$(mktemp -d "$output_root/P3-kernel-local.XXXXXXXX")
printf 'Evidências: %s\n' "$run"
exec 9>>/dev/shm/luminor-epoll-abba.lock
if ! flock -n 9; then
    printf 'Bancada ocupada pelo arquivo de trava.\n' | tee "$run/preflight.log" >&2
    exit 3
fi
ps --cols 160 -eo pid=,stat=,comm= | awk '
    $2 !~ /^Z/ && $3 ~ /^(qemu-system-|apt-get$|dpkg$|sipp$|opensips$|rtpengine$)/ {print $1 ":" $3}
' > "$run/preflight.log"
if [[ -s $run/preflight.log ]]; then
    cat "$run/preflight.log" >&2
    exit 3
fi

scratch=$(mktemp -d /dev/shm/luminor-kernel-local.XXXXXXXX)
guest=$scratch/guest
devices=(null zero random urandom)
unmount_guest() {
    local device
    for device in "${devices[@]}"; do
        if mountpoint -q "$guest/dev/$device"; then umount "$guest/dev/$device" || return 1; fi
    done
    if mountpoint -q "$guest/proc"; then umount "$guest/proc" || return 1; fi
}
cleanup() {
    unmount_guest || return 1
    rm -r -- "$scratch"
}
trap cleanup EXIT

sha256sum -- "${inputs[@]}" "${sip_inputs[@]}" \
    research/performance-lab-v3/kernel-forwarding/{run-local-guest,boot,guest-init}.sh > "$run/sources.sha256"
cp -- "$source_dir/run-local-guest.sh" "$run/"
cd -- "$scratch"
apt-get download debootstrap wget > "$run/bootstrap-download.log" 2>&1
for package in ./*.deb; do dpkg-deb -x "$package" "$scratch/tools"; done
mkdir -- "$guest"
PATH="$scratch/tools/usr/bin:$PATH" DEBOOTSTRAP_DIR="$scratch/tools/usr/share/debootstrap" \
    "$scratch/tools/usr/sbin/debootstrap" --arch=amd64 --variant=minbase trixie "$guest" \
    http://deb.debian.org/debian > "$run/bootstrap.log" 2>&1
printf '#!/bin/sh\nexit 101\n' > "$guest/usr/sbin/policy-rc.d"
chmod 0755 "$guest/usr/sbin/policy-rc.d"
printf '%s\n' 'deb http://deb.debian.org/debian-security trixie-security main' >> "$guest/etc/apt/sources.list"
mount -t proc proc "$guest/proc"
for device in "${devices[@]}"; do mount --bind "/dev/$device" "$guest/dev/$device"; done
chroot "$guest" apt-get update > "$run/packages.log" 2>&1
chroot "$guest" env DEBIAN_FRONTEND=noninteractive apt-get -o Dpkg::Use-Pty=0 install -y --no-install-recommends \
    linux-image-amd64 linux-headers-amd64 initramfs-tools busybox kmod iproute2 iptables nftables python3 \
    "rtpengine-daemon=$version" "rtpengine-kernel-dkms=$version" >> "$run/packages.log" 2>&1
unmount_guest

cd -- "$repo"
sha256sum --check --quiet "$run/sources.sha256"
mkdir -p -- "$guest/evidence" "$guest/opt/luminor-proof" "$guest/usr/local/sbin"
install -m 0755 "$source_dir/guest-init.sh" "$guest/usr/local/sbin/luminor-kernel-proof"
cp -- "${inputs[@]}" "$guest/opt/luminor-proof/"
if (( ${#sip_inputs[@]} )); then
    sip=$guest/opt/luminor-sip
    mkdir -p -- "$sip/bin"
    install -m 0755 "$runtime/bin/opensips" "$sip/bin/"
    cp -a -- "$runtime/modules" "$runtime/lib" "$sip/"
    cp --parents -- "${sip_inputs[@]}" "$sip/"
    (
        cd -- "$sip"
        find -L bin modules lib -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum
    ) > "$sip/runtime.sha256"
fi
LUMINOR_KERNEL_GUEST_ROOT="$guest" LUMINOR_KERNEL_OUTPUT_ROOT="$run" TMPDIR="$scratch" \
    bash "$source_dir/boot.sh"
