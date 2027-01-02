#!/bin/bash
set -Eeuo pipefail
umask 077

# The container only builds disk images and runs a software-emulated guest.
output_root=${LUMINOR_KERNEL_OUTPUT_ROOT:-/out}
guest_root=${LUMINOR_KERNEL_GUEST_ROOT:-/guest}
[[ -d $output_root && -w $output_root ]]
run=$(mktemp -d "$output_root/kernel-proof.XXXXXXXX")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
printf 'Evidências: %s\n' "$run"

set -- "$guest_root"/boot/vmlinuz-*
[[ $# == 1 && -f $1 ]]
kernel=$1
initrd="$guest_root/boot/initrd.img-${kernel##*/vmlinuz-}"
[[ -s $initrd && -x $guest_root/usr/local/sbin/luminor-kernel-proof ]]
(cd -- "$guest_root/boot" && sha256sum -- "${kernel##*/}" "${initrd##*/}") > "$run/boot-inputs.sha256"
qemu-system-x86_64 --version > "$run/qemu-version.txt"

truncate -s 4G "$work/root.raw"
mke2fs -q -t ext4 -F -d "$guest_root" "$work/root.raw"
truncate -s 128M "$work/evidence.raw"
mke2fs -q -t ext4 -F "$work/evidence.raw"

qemu_status=0
timeout --kill-after=10s 240s qemu-system-x86_64 \
    -machine q35,accel=tcg -cpu max -smp 2 -m 1536 -nodefaults \
    -nic none -display none -monitor none -no-reboot \
    -serial "file:$run/serial.log" \
    -kernel "$kernel" -initrd "$initrd" \
    -append 'root=/dev/vda rootfstype=ext4 rw noresume console=ttyS0,115200n8 luminor_kernel_proof=1 init=/usr/local/sbin/luminor-kernel-proof' \
    -drive "if=virtio,file=$work/root.raw,format=raw,cache=none" \
    -drive "if=virtio,file=$work/evidence.raw,format=raw,cache=none" \
    >"$run/qemu.log" 2>&1 || qemu_status=$?
printf '%s\n' "$qemu_status" > "$run/qemu.exit"

mkdir "$run/guest"
debugfs -R "rdump / $run/guest" "$work/evidence.raw" > "$run/extract.log" 2>&1

if [[ $qemu_status == 0 && -s $run/guest/kernel-flow.json &&
      -f $run/guest/status && $(cat "$run/guest/status") == PASS ]] &&
   grep -Fqx '  "status": "PASS",' "$run/guest/pcmu/result.json" &&
   grep -Fqx '  "codec": "PCMU",' "$run/guest/pcmu/result.json" &&
   grep -Fqx '  "status": "PASS",' "$run/guest/g729/result.json" &&
   grep -Fqx '  "codec": "G729",' "$run/guest/g729/result.json" &&
   grep -Fqx '  "status": "PASS",' "$run/guest/hybrid-reoffer/result.json" &&
   grep -Fqx '  "status": "PASS",' "$run/guest/cohort/result.json" &&
   grep -Fqx '  "status": "PASS",' "$run/guest/cpu-control/result.json" &&
   { [[ ! -d $guest_root/opt/luminor-sip ]] || {
       grep -Fqx '  "status": "PASS",' "$run/guest/sip/result.json" &&
       grep -Fqx '    "simultaneous_dialogs": 3,' "$run/guest/sip/result.json"
   }; } &&
   grep -Eq '^LUMINOR_KERNEL_PROOF=PASS[[:space:]]*$' "$run/serial.log"; then
    printf 'PASS\n' > "$run/status"
else
    printf 'FAIL\n' > "$run/status"
fi

(
    cd "$run"
    find . -type f ! -name manifest.sha256 -print0 |
        LC_ALL=C sort -z | xargs -0 sha256sum
) > "$run/manifest.sha256"
[[ $(cat "$run/status") == PASS ]]
