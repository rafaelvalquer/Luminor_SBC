#!/usr/bin/env bash
# Boots only a new disposable Debian image, without a virtual NIC.
set -euo pipefail
umask 077

if [[ $# != 4 || $EUID != 0 ]]; then
    echo "Uso: $0 ROOTFS KERNEL INITRD NOVO_DIRETORIO" >&2
    exit 2
fi
root=$(realpath -e -- "$1")
kernel=$(realpath -e -- "$2")
initrd=$(realpath -e -- "$3")
out=$(realpath -m -- "$4")
[[ $root =~ ^/var/tmp/luminor-native-perf\.[A-Za-z0-9_-]+/rootfs$ && -f $root/.luminor-profile-f-root ]]
[[ -x $root/usr/lib/systemd/systemd && -f $kernel && -f $initrd ]]
[[ $out =~ ^/var/tmp/luminor-rc1-systemd-qualify\.[A-Za-z0-9_-]+$ && ! -e $out ]]
[[ -z $(findmnt -rn -o TARGET | awk -v prefix="$root" '$0 == prefix || index($0, prefix "/") == 1') ]]

exec 9>/dev/shm/luminor-native-profile-f.lock
flock -n 9 || { echo "Bancada ocupada" >&2; exit 2; }
for process in qemu-system-x86 opensips rtpengine sipp; do
    if pgrep -x "$process" >/dev/null; then
        echo "Bancada ocupada por $process" >&2
        exit 2
    fi
done

mkdir -m 0700 -- "$out"
printf 'Evidência %s\n' "$out"
cat > "$out/probe.sh" <<'GUEST'
#!/bin/bash
set -euo pipefail
[[ $(cat /proc/1/comm) == systemd ]]
[[ $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
[[ $(ip -o link show | awk -F ': ' '{print $2}') == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
[[ $(systemctl show -p PrivateNetwork --value luminor-rc1-qualify.service) == yes ]]
for unit in luminor-sbc-signaling.service luminor-sbc-media.service luminor-sbc-deploy.service; do
    [[ $(systemctl show -p LoadState --value "$unit") == not-found ]]
done
{
    printf 'systemd_pid1 yes\n'
    printf 'unit_private_network yes\n'
    printf 'guest_kernel %s\n' "$(uname -r)"
    printf 'systemd_version '
    systemctl --version | sed -n '1p'
    printf 'production_units_absent yes\n'
} > /var/lib/luminor-rc1-qualified
sync /var/lib/luminor-rc1-qualified
echo LUMINOR_RC1_SYSTEMD_QUALIFY=PASS
GUEST
cat > "$out/luminor-rc1-qualify.service" <<'UNIT'
[Unit]
Description=Luminor SBC RC.1 disposable systemd qualification

[Service]
Type=oneshot
PrivateNetwork=yes
StandardOutput=journal+console
StandardError=journal+console
ExecStart=/bin/bash /etc/systemd/system/luminor-rc1-probe.sh
ExecStartPost=/usr/bin/systemctl --no-block poweroff
UNIT
chmod 0644 "$out/luminor-rc1-qualify.service"
sha256sum -- "$0" "$kernel" "$initrd" "${root%/*}/packages.tsv" \
    "$out/probe.sh" "$out/luminor-rc1-qualify.service" > "$out/inputs.sha256"
qemu-system-x86_64 --version > "$out/qemu-version.txt"
truncate -s 5G "$out/root.raw"
mke2fs -q -t ext4 -F -d "$root" "$out/root.raw" > "$out/image.log" 2>&1
printf 'write %s /etc/systemd/system/luminor-rc1-probe.sh\nwrite %s /etc/systemd/system/luminor-rc1-qualify.service\n' \
    "$out/probe.sh" "$out/luminor-rc1-qualify.service" > "$out/image-edit.txt"
debugfs -w -f "$out/image-edit.txt" "$out/root.raw" >> "$out/image.log" 2>&1
timeout --kill-after=15s 300s qemu-system-x86_64 \
    -L /usr/share/qemu -bios /usr/share/seabios/bios.bin \
    -machine q35,accel=tcg -cpu max -smp 4 -m 2048 -nodefaults -nic none \
    -display none -monitor none -no-reboot -serial "file:$out/serial.log" \
    -kernel "$kernel" -initrd "$initrd" \
    -append 'root=/dev/vda rw noresume console=ttyS0,115200n8 systemd.unit=luminor-rc1-qualify.service' \
    -drive "if=virtio,file=$out/root.raw,format=raw,cache=none"
grep -Fq 'LUMINOR_RC1_SYSTEMD_QUALIFY=PASS' "$out/serial.log"
grep -Eq 'reboot: Power down|Powering off' "$out/serial.log"
debugfs -R 'cat /var/lib/luminor-rc1-qualified' "$out/root.raw" > "$out/qualified.txt" 2> "$out/extract.log"
grep -Fxq 'unit_private_network yes' "$out/qualified.txt"
cat "$out/qualified.txt"
