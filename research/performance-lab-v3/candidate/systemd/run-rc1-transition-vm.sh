#!/usr/bin/env bash
# Executa o ensaio systemd em uma VM descartável sem rede externa.
set -euo pipefail
umask 077
export LC_ALL=C

if [[ $# != 5 || $EUID != 0 ]]; then
    echo "Uso como root: $0 ROOTFS KERNEL INITRD INPUT_DIR NOVO_DIRETORIO" >&2
    exit 2
fi
root=$(realpath -e -- "$1")
kernel=$(realpath -e -- "$2")
initrd=$(realpath -e -- "$3")
input=$(realpath -e -- "$4")
out=$(realpath -m -- "$5")
[[ $root =~ ^/var/tmp/luminor-native-perf\.[A-Za-z0-9_-]+/rootfs$ && -f $root/.luminor-profile-f-root ]]
[[ -x $root/usr/lib/systemd/systemd && -f $kernel && -f $initrd ]]
[[ $input =~ ^/var/tmp/luminor-rc1-systemd-input\.[A-Za-z0-9_-]+$ && -d $input ]]
[[ -f $input/exercise.sh && ! -L $input/exercise.sh ]]
[[ $out =~ ^/var/tmp/luminor-rc1-systemd-transition\.[A-Za-z0-9_-]+$ && ! -e $out && ! -L $out ]]
memory_mib=2048
if [[ -f $input/rc1-c1640 && ! -L $input/rc1-c1640 ]]; then
    memory_mib=4096
fi

exec 9<>/dev/shm/luminor-native-profile-f.lock
flock -n 9 || { echo "Bancada ocupada" >&2; exit 2; }
for process in qemu-system-x86 opensips rtpengine sipp; do
    if pgrep -x "$process" >/dev/null; then
        echo "Bancada ocupada por $process" >&2
        exit 2
    fi
done
mounts=$(findmnt -rn -o TARGET | awk -v root="$root" -v input="$input" \
    '$0 == root || index($0, root "/") == 1 || $0 == input || index($0, input "/") == 1')
[[ -z $mounts ]]

mkdir -m 0700 -- "$out"
printf 'Evidência %s\n' "$out"
printf 'vcpus=4\nram_mib=%s\n' "$memory_mib" > "$out/guest-resources.txt"
cat > "$out/guest.sh" <<'GUEST'
#!/bin/bash
set -euo pipefail
umask 077

wait_disks() {
    local attempt
    for ((attempt=0; attempt<100; attempt++)); do
        [[ -b /dev/vdb && -b /dev/vdc ]] && return 0
        sleep .2
    done
    echo "Discos de entrada e evidência indisponíveis" >&2
    return 1
}

finish() {
    local status=$?
    trap - EXIT
    if mountpoint -q /proof; then
        printf '%s\n' "$status" > /proof/vm-exercise.status
        sync -f /proof
    fi
    printf 'LUMINOR_RC1_SYSTEMD_TRANSITION_STATUS=%s\n' "$status"
    exit "$status"
}
trap finish EXIT

[[ $(cat /proc/1/comm) == systemd ]]
grep -Eq '(^|[[:space:]])luminor\.rc1_fixture=1([[:space:]]|$)' /proc/cmdline
[[ $(ip -o link show | awk -F ': ' '{print $2}') == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
for unit in luminor-sbc-signaling.service luminor-sbc-media.service luminor-sbc-deploy.service; do
    [[ $(systemctl show -p LoadState --value "$unit") == not-found ]]
done

wait_disks
mkdir -p /proof /opt/luminor-rc1
mount -t ext4 -o nodev,nosuid,noexec /dev/vdc /proof
mount -t ext4 -o ro,noload,nodev,nosuid /dev/vdb /opt/luminor-rc1
[[ $(blockdev --getro /dev/vdb) == 1 ]]
{
    printf 'kernel %s\n' "$(uname -r)"
    awk '/^MemTotal:/ { print }' /proc/meminfo
    printf 'systemd '
    systemctl --version | sed -n '1p'
    findmnt -n -o SOURCE,FSTYPE,OPTIONS /opt/luminor-rc1
    findmnt -n -o SOURCE,FSTYPE,OPTIONS /proof
} > /proof/vm-environment.txt
cd /opt/luminor-rc1
/bin/bash /opt/luminor-rc1/exercise.sh > /proof/vm-exercise.log 2>&1
GUEST

cat > "$out/luminor-rc1-transition.service" <<'UNIT'
[Unit]
Description=Luminor RC.1 disposable systemd transition fixture
ConditionKernelCommandLine=luminor.rc1_fixture=1

[Service]
Type=oneshot
StandardOutput=journal+console
StandardError=journal+console
TimeoutStartSec=330
ExecStart=/bin/bash /etc/systemd/system/luminor-rc1-transition.sh
ExecStopPost=/usr/bin/systemctl --no-block poweroff
UNIT
chmod 0644 "$out/luminor-rc1-transition.service"
sha256sum -- "$0" "$kernel" "$initrd" "${root%/*}/packages.tsv" "$input/exercise.sh" \
    "$out/guest.sh" "$out/luminor-rc1-transition.service" > "$out/inputs.sha256"
if [[ -f $input/rc1-lab.deb ]]; then
    sha256sum -- "$input/rc1-lab.deb" >> "$out/inputs.sha256"
fi
qemu-system-x86_64 --version > "$out/qemu-version.txt"

truncate -s 5G "$out/root.raw"
truncate -s 2G "$out/input.raw"
truncate -s 1G "$out/evidence.raw"
{
    mke2fs -q -t ext4 -F -d "$root" "$out/root.raw"
    mke2fs -q -t ext4 -F -d "$input" "$out/input.raw"
    mke2fs -q -t ext4 -F "$out/evidence.raw"
} > "$out/image.log" 2>&1
printf 'write %s /etc/systemd/system/luminor-rc1-transition.sh\nwrite %s /etc/systemd/system/luminor-rc1-transition.service\n' \
    "$out/guest.sh" "$out/luminor-rc1-transition.service" > "$out/image-edit.txt"
debugfs -w -f "$out/image-edit.txt" "$out/root.raw" >> "$out/image.log" 2>&1
debugfs -R 'cat /etc/systemd/system/luminor-rc1-transition.sh' "$out/root.raw" 2>> "$out/image.log" |
    cmp -- "$out/guest.sh" -
debugfs -R 'cat /etc/systemd/system/luminor-rc1-transition.service' "$out/root.raw" 2>> "$out/image.log" |
    cmp -- "$out/luminor-rc1-transition.service" -
sha256sum -- "$out/input.raw" > "$out/input-disk.sha256"

qemu_status=0
timeout --kill-after=15s 390s qemu-system-x86_64 \
    -L /usr/share/qemu -bios /usr/share/seabios/bios.bin \
    -machine q35,accel=tcg -cpu max -smp 4 -m "$memory_mib" -nodefaults -nic none \
    -display none -monitor none -no-reboot -serial "file:$out/serial.log" \
    -kernel "$kernel" -initrd "$initrd" \
    -append 'root=/dev/vda rw noresume console=ttyS0,115200n8 systemd.unit=luminor-rc1-transition.service luminor.rc1_fixture=1' \
    -drive "if=virtio,file=$out/root.raw,format=raw,cache=none" \
    -drive "if=virtio,file=$out/input.raw,format=raw,cache=none,readonly=on" \
    -drive "if=virtio,file=$out/evidence.raw,format=raw,cache=none" || qemu_status=$?

printf '%s\n' "$qemu_status" > "$out/qemu.status"
mkdir -m 0700 "$out/proof"
debugfs -R "rdump / $out/proof" "$out/evidence.raw" > "$out/extract.log" 2>&1
sha256sum --check --strict "$out/input-disk.sha256"
if ((qemu_status != 0)); then
    echo "QEMU encerrou com status $qemu_status; consulte $out/serial.log" >&2
    exit "$qemu_status"
fi
if [[ -f $out/proof/vm-exercise.status && ! -L $out/proof/vm-exercise.status ]] &&
   read -r guest_status < "$out/proof/vm-exercise.status" &&
   [[ $guest_status =~ ^(0|[1-9][0-9]{0,2})$ ]] && ((guest_status <= 255)) &&
   grep -aEq "LUMINOR_RC1_SYSTEMD_TRANSITION_STATUS=$guest_status[[:space:]]*$" "$out/serial.log" &&
   grep -Eq 'reboot: Power down|Powering off' "$out/serial.log"; then
    printf 'LUMINOR_RC1_SYSTEMD_TRANSITION_STATUS=%s\n' "$guest_status"
    exit "$guest_status"
fi
echo "Encerramento ou evidência incompleta; consulte $out/serial.log" >&2
exit 1
