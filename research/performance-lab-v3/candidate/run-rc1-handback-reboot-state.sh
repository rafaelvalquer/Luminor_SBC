#!/usr/bin/env bash
# Verify retained rollback state by booting a disposable copy, without network or SBC load.
set -euo pipefail
umask 077
if [[ $# -lt 2 || $# -gt 3 || $EUID != 0 ]]; then
    echo "Uso como root: $0 IMAGEM_VM_ENCERRADA DIRETÓRIO_EVIDÊNCIA [--media|--automatic-media|--persistent-media]" >&2
    exit 2
fi
mode=${3:-}
[[ -z $mode || $mode == --media || $mode == --automatic-media || $mode == --persistent-media ]]
boot_unit=luminor-rc1-reboot-check.service
automatic=0
persistent=0
if [[ $mode == --persistent-media ]]; then persistent=1; fi
if [[ $mode == --automatic-media || $mode == --persistent-media ]]; then
    boot_unit=multi-user.target
    automatic=1
fi
here=$(cd -- "$(dirname -- "$0")" && pwd)
archived=$(realpath -e -- "$1")
destination=$(realpath -e -- "$2")
[[ $archived == /var/tmp/luminor-rc1-systemd-transition.* && $destination == /mnt/e/Luminor-SBC-evidence ]]
[[ $(cat "$archived/qemu.status") == 0 && $(cat "$archived/proof/vm-exercise.status") == 0 ]]
for file in root.raw evidence.raw; do [[ -f $archived/$file && ! -L $archived/$file ]]; done
exec 9<>/dev/shm/luminor-native-profile-f.lock
flock -n 9
if pgrep -x 'qemu-system-x86|sipp|rtpengine|opensips' >/dev/null; then
    echo "Bancada WSL ocupada." >&2
    exit 2
fi
kernel=/boot/vmlinuz-6.12.122+deb13-amd64
initrd=/boot/initrd.img-6.12.122+deb13-amd64
printf '%s  %s\n' 13ded5fca1b02fa7d147024193ada49840330bbd75383be2559ad0d68a49a04b "$kernel" \
    584e261f7f22d89e70ea2892a94ca33fba0fdd402038c18a7dbf002e67cf4b3c "$initrd" | sha256sum -c --strict -
out=$(mktemp -d "$destination/rc1-handback-reboot.XXXXXXXX")
printf 'Evidência %s\n' "$out"
inputs=("$0" "$archived/root.raw" "$archived/evidence.raw")
extra_disks=()
fixture_flag=
vm_timeout=120s
service_timeout=45
if [[ -n $mode ]]; then
    [[ -f $archived/input.raw && ! -L $archived/input.raw ]]
    guest_media=$here/rc1-reboot-media-guest.sh
    inputs+=("$guest_media" "$archived/input.raw")
    extra_disks=(-drive "if=virtio,file=$archived/input.raw,format=raw,readonly=on,cache=none")
    fixture_flag=' luminor.rc1_fixture=1'
    vm_timeout=210s
    service_timeout=150
fi
if ((persistent)); then
    cdr_disk=$out/persistent-cdr.raw
    [[ ! -e $cdr_disk ]]
    truncate -s 512M "$cdr_disk"
    mkfs.ext4 -q -F -L luminor-rc1-cdr "$cdr_disk"
    extra_disks+=(-drive "if=virtio,file=$cdr_disk,format=raw")
fi
sha256sum -- "${inputs[@]}" > "$out/inputs.sha256"
cp --sparse=always -- "$archived/root.raw" "$out/reboot-root.raw"
cat > "$out/check.sh" <<'GUEST'
#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $(cat /proc/1/comm) == systemd ]]
grep -qw 'luminor.rc1_reboot_state=1' /proc/cmdline
[[ $(ip -o link show | awk -F ': ' '{print $2}') == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
for ((attempt=0; attempt<100; attempt++)); do
    [[ ! -b /dev/vdb ]] || break
    sleep .2
done
[[ -b /dev/vdb && $(blockdev --getro /dev/vdb) == 1 ]]
mkdir -p /evidence
if ! mountpoint -q /evidence; then
    mount -t ext4 -o ro,noload,nodev,nosuid,noexec /dev/vdb /evidence
fi
[[ $(findmnt -n -o SOURCE /evidence) == /dev/vdb ]]
findmnt -n -o OPTIONS /evidence | grep -Eq '(^|,)ro(,|$)'
python3 -B - <<'PYTHON'
from hashlib import sha256
import json
from pathlib import Path

proof = Path("/evidence")
state = Path("/var/lib/luminor-rc1-lab")
return_raw = (state / "generic-return.json").read_bytes()
returned = json.loads(return_raw)
assert returned["phase"] == "generic_committed"
boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
assert boot_id and boot_id != returned["generic"]["boot_id"]
assert (state / "current").is_symlink() and (state / "current").resolve(strict=True).is_dir()

queue_raw = (proof / "queue-result.json").read_bytes()
queue = json.loads(queue_raw)
assert queue["status"] == "PASS"
cdr = queue["runtime_evidence"]["ordinary_cdr_v1"]
assert cdr["status"] == "PASS"
journal_path = proof / "ordinary-observability/cdr/events.log"
journal = journal_path.read_bytes()
cursor_raw = (proof / "ordinary-cdr-cursor.json").read_bytes()
cursor = json.loads(cursor_raw)
assert sha256(journal).hexdigest() == cdr["journal_sha256"]
assert sha256(cursor_raw).hexdigest() == cdr["cursor_sha256"]
assert cursor["Inode"] == journal_path.stat().st_ino and cursor["Offset"] == len(journal)
assert cdr["drain"] == {"cursor_bytes": len(journal), "journal_bytes": len(journal), "pending_events": 0}
print("RC1_REBOOT_STATE=" + json.dumps({
    "status": "PASS_RETAINED_HANDBACK_STATE",
    "boot_id_changed": True,
    "phase": returned["phase"],
    "return_state_sha256": sha256(return_raw).hexdigest(),
    "legacy_generation_link_resolved": True,
    "queue_sha256": sha256(queue_raw).hexdigest(),
    "journal_sha256": cdr["journal_sha256"],
    "cursor_sha256": cdr["cursor_sha256"],
    "cursor_bytes": cursor["Offset"],
    "postgres_counts_from_original_boot": cdr["postgres"],
    "post_reboot_sip_rtp_exercised": False,
    "evidence_disk_read_only": True,
}, sort_keys=True))
PYTHON
GUEST
if [[ -n $mode ]]; then printf '\n. /etc/systemd/system/luminor-rc1-reboot-media.sh\n' >> "$out/check.sh"; fi
boot_requirements=
if ((automatic)); then
    boot_requirements=$'Wants=luminor-sbc-signaling.service luminor-rc1-reboot-fixture.service\nAfter=luminor-sbc-signaling.service luminor-rc1-reboot-fixture.service'
fi
cat > "$out/check.service" <<UNIT
[Unit]
Description=Check retained RC.1 handback state after reboot
ConditionKernelCommandLine=luminor.rc1_reboot_state=1
$boot_requirements

[Service]
Type=oneshot
Environment=LUMINOR_RC1_REBOOT_AUTOMATIC=$automatic LUMINOR_RC1_REBOOT_PERSISTENT=$persistent
StandardOutput=journal+console
StandardError=journal+console
TimeoutStartSec=$service_timeout
ExecStart=/bin/bash /etc/systemd/system/luminor-rc1-reboot-check.sh
ExecStopPost=/usr/bin/systemctl --no-block poweroff
UNIT

printf 'write %s /etc/systemd/system/luminor-rc1-reboot-check.sh\nwrite %s /etc/systemd/system/luminor-rc1-reboot-check.service\n' \
    "$out/check.sh" "$out/check.service" > "$out/edit.txt"
printf 'set_inode_field /etc/systemd/system/luminor-rc1-reboot-check.sh mode 0100644\nset_inode_field /etc/systemd/system/luminor-rc1-reboot-check.service mode 0100644\n' >> "$out/edit.txt"
if [[ -n $mode ]]; then
    printf 'write %s /etc/systemd/system/luminor-rc1-reboot-media.sh\nset_inode_field /etc/systemd/system/luminor-rc1-reboot-media.sh mode 0100644\n' "$guest_media" >> "$out/edit.txt"
fi
if ((automatic)); then
    cat > "$out/fixture.service" <<UNIT
[Unit]
Description=Mount the sealed RC.1 test fixture for normal boot
ConditionKernelCommandLine=luminor.rc1_reboot_state=1
Before=luminor-sbc-media.service luminor-sbc-signaling.service

[Service]
Type=oneshot
RemainAfterExit=yes
TimeoutStartSec=90
Environment=LUMINOR_RC1_REBOOT_AUTOMATIC=1 LUMINOR_RC1_REBOOT_PREP_ONLY=1 LUMINOR_RC1_REBOOT_PERSISTENT=$persistent
ExecStart=/bin/bash /etc/systemd/system/luminor-rc1-reboot-fixture.sh
UNIT
    cat > "$out/fixture.sh" <<'GUEST'
#!/usr/bin/env bash
set -euo pipefail
test "$(cat /proc/1/comm)" = systemd
grep -qw luminor.rc1_reboot_state=1 /proc/cmdline
[[ $(ip -o link show | awk -F ': ' '{print $2}') == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
for ((attempt=0; attempt<100; attempt++)); do
    [[ ! -b /dev/vdb ]] || break
    sleep .2
done
[[ -b /dev/vdb && $(blockdev --getro /dev/vdb) == 1 ]]
mkdir -p /evidence
mount -t ext4 -o ro,noload,nodev,nosuid,noexec /dev/vdb /evidence
. /etc/systemd/system/luminor-rc1-reboot-media.sh
GUEST
    printf 'write %s /etc/systemd/system/luminor-rc1-reboot-fixture.sh\nwrite %s /etc/systemd/system/luminor-rc1-reboot-fixture.service\n' \
        "$out/fixture.sh" "$out/fixture.service" >> "$out/edit.txt"
    printf 'set_inode_field /etc/systemd/system/luminor-rc1-reboot-fixture.sh mode 0100644\nset_inode_field /etc/systemd/system/luminor-rc1-reboot-fixture.service mode 0100644\n' >> "$out/edit.txt"
    printf 'symlink /etc/systemd/system/multi-user.target.wants/luminor-rc1-reboot-check.service /etc/systemd/system/luminor-rc1-reboot-check.service\n' >> "$out/edit.txt"
fi
debugfs -w -f "$out/edit.txt" "$out/reboot-root.raw" > "$out/debugfs.log" 2>&1
for name in sh service; do
    debugfs -R "cat /etc/systemd/system/luminor-rc1-reboot-check.$name" "$out/reboot-root.raw" 2>>"$out/debugfs.log" |
        cmp -- "$out/check.$name" -
done
if [[ -n $mode ]]; then
    debugfs -R 'cat /etc/systemd/system/luminor-rc1-reboot-media.sh' "$out/reboot-root.raw" 2>>"$out/debugfs.log" |
        cmp -- "$guest_media" -
fi
if ((automatic)); then
    for name in sh service; do
        debugfs -R "cat /etc/systemd/system/luminor-rc1-reboot-fixture.$name" "$out/reboot-root.raw" 2>>"$out/debugfs.log" |
            cmp -- "$out/fixture.$name" -
    done
fi
boot() {
    local logdir=$1 cycle_flag=${2:-} status
    status=0
    timeout --kill-after=10s "$vm_timeout" qemu-system-x86_64 \
        -L /usr/share/qemu -bios /usr/share/seabios/bios.bin \
        -machine q35,accel=tcg -cpu max -smp 2 -m 1536 -nodefaults -nic none \
        -display none -monitor none -no-reboot -serial "file:$logdir/serial.log" \
        -kernel "$kernel" -initrd "$initrd" \
        -append "root=/dev/vda rw noresume console=ttyS0,115200n8 systemd.unit=$boot_unit luminor.rc1_reboot_state=1$cycle_flag$fixture_flag" \
        -drive "if=virtio,file=$out/reboot-root.raw,format=raw" \
        -drive "if=virtio,file=$archived/evidence.raw,format=raw,readonly=on,cache=none" "${extra_disks[@]}" || status=$?
    printf '%s\n' "$status" > "$logdir/qemu.status"
    return "$status"
}
status=0
if ((persistent)); then
    for cycle in 1 2; do
        logdir=$out/cycle-$cycle
        mkdir "$logdir"
        echo "Boot persistente $cycle"
        boot "$logdir" " luminor.rc1_reboot_cycle=$cycle" || { status=$?; break; }
        python3 -B "$here/audit_rc1_reboot_state.py" "$logdir" --require-automatic > "$logdir/result.json" ||
            { status=$?; break; }
    done
else
    boot "$out" || status=$?
fi
sha256sum --check --strict "$out/inputs.sha256"
[[ $status == 0 ]]
audit_args=()
if [[ -n $mode ]]; then audit_args+=(--require-media); fi
if ((automatic)); then audit_args+=(--require-automatic); fi
if ((persistent)); then audit_args+=(--require-persistent); fi
python3 -B "$here/audit_rc1_reboot_state.py" "$out" "${audit_args[@]}" > "$out/result.json"
cat "$out/result.json"
