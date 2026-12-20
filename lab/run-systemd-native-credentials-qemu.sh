#!/usr/bin/env bash
# Executa apenas a sonda de credenciais em uma cópia de um guest descartável.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ $# == 2 ]]
root_tar=$(realpath -e -- "$1")
[[ -f $root_tar ]]
out=$(realpath -m -- "$2")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
mkdir -m 0700 -- "$out"
work=$(mktemp -d /var/tmp/luminor-native-credentials.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT

kernel=/boot/vmlinuz-6.12.122+deb13-amd64
initrd=/boot/initrd.img-6.12.122+deb13-amd64
[[ -f $kernel && -f $initrd ]]
sha256sum "$root_tar" >"$out/source.sha256"
tree=$work/root-tree
mkdir "$tree"
tar -xpf "$root_tar" --numeric-owner --acls --xattrs -C "$tree"
[[ ! -e $tree/etc/luminor/sbc && ! -e $tree/opt/luminor/sbc/alpha/current ]]
# Preserve a origem e prepare somente a raiz nova do guest.
[[ ! -L $tree/run && ! -L $tree/run/systemd ]]
rm -f -- "$tree/.dockerenv" "$tree/run/.containerenv" "$tree/run/systemd/container"
mkdir -p "$tree"/{proc,sys,dev,run,tmp,root} "$tree/etc/systemd/system"
chmod 1777 "$tree/tmp"
: >"$tree/etc/machine-id"

cat >"$work/probe-runner.sh" <<'RUNNER'
#!/bin/bash
status=0
if [[ $(systemd-detect-virt) != qemu ]]; then
    printf 'BLOCKED: guest classified as %s\n' "$(systemd-detect-virt || true)"
    status=1
else
    bash /root/luminor-native-credentials.sh || status=$?
fi
printf 'LUMINOR_NATIVE_CREDENTIAL_STATUS=%s\n' "$status" >/dev/ttyS0
systemctl poweroff --no-block
exit "$status"
RUNNER
cat >"$work/luminor-native-credentials.service" <<'UNIT'
[Unit]
Description=Luminor native systemd credential probe
Requires=dbus.service
After=dbus.service

[Service]
Type=oneshot
ExecStart=/bin/bash /root/luminor-native-credentials-runner.sh
TimeoutStartSec=120
StandardOutput=journal+console
StandardError=journal+console
UNIT
install -m 0600 "$repo/lab/verify-systemd-native-credentials.sh" "$tree/root/luminor-native-credentials.sh"
install -m 0600 "$work/probe-runner.sh" "$tree/root/luminor-native-credentials-runner.sh"
install -m 0644 "$work/luminor-native-credentials.service" "$tree/etc/systemd/system/luminor-native-credentials.service"
truncate -s 4G "$work/root.raw"
mke2fs -q -F -t ext4 -d "$tree" "$work/root.raw"

timeout --kill-after=15s 240s qemu-system-x86_64 \
    -L /usr/share/qemu -bios /usr/share/seabios/bios.bin \
    -machine q35,accel=tcg -cpu max -smp 2 -m 1024 -nodefaults -nic none \
    -display none -monitor none -no-reboot -serial "file:$out/serial.log" \
    -kernel "$kernel" -initrd "$initrd" \
    -append 'root=/dev/vda rw noresume panic=10 console=ttyS0,115200n8 fstab=no systemd.unit=luminor-native-credentials.service' \
    -drive "if=virtio,file=$work/root.raw,format=raw,cache=none"

sha256sum --check --strict "$out/source.sha256"
grep -Fq 'LUMINOR_NATIVE_CREDENTIAL_STATUS=0' "$out/serial.log"
grep -Eq 'reboot: Power down|Powering off' "$out/serial.log"
printf 'NATIVE_CREDENTIAL_QEMU=PASS\n'
