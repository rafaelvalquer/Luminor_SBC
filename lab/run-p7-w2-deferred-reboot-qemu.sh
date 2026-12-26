#!/usr/bin/env bash
# Start one phase of the dedicated, no-NIC QEMU reboot fixture.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ $# == 2 || $# == 3 ]]
fixture=$(realpath -e -- "$1")
phase=$2
[[ $phase == prepare || $phase == check ]]
mode=${3:---w2-deferred}
[[ $mode == --w2-deferred || $mode == --routing-r2 ]]
if [[ -f $fixture/fixture-mode && ! -L $fixture/fixture-mode ]]; then
    [[ $(cat "$fixture/fixture-mode") == "$mode" ]]
else
    [[ $mode == --w2-deferred && ! -e $fixture/fixture-mode && ! -L $fixture/fixture-mode ]]
fi
if [[ $mode == --routing-r2 ]]; then
    fixture_name=R2
else
    fixture_name=W2
fi
for disk in root journal input evidence; do
    [[ -f $fixture/$disk.raw && ! -L $fixture/$disk.raw ]]
done
[[ ! -e $fixture/$phase.serial.log && ! -e $fixture/$phase.host-status ]]
if [[ $phase == check ]]; then
    [[ $(cat "$fixture/prepare.host-status") == 0 && $(cat "$fixture/queue-offline.status") == 0 ]]
fi
(cd "$fixture" && sha256sum --check --strict input-disk.sha256)
kernel=/boot/vmlinuz-6.12.122+deb13-amd64
initrd=/boot/initrd.img-6.12.122+deb13-amd64
[[ -f $kernel && -f $initrd ]]
finish() {
    local status=$?
    trap - EXIT
    printf '%s\n' "$status" >"$fixture/$phase.host-status"
    exit "$status"
}
trap finish EXIT
timeout --kill-after=15s 1000s qemu-system-x86_64 \
    -L /usr/share/qemu -bios /usr/share/seabios/bios.bin \
    -machine q35,accel=tcg -cpu max -smp 2 -m 1024 -nodefaults -nic none \
    -display none -monitor none -no-reboot -serial "file:$fixture/$phase.serial.log" \
    -kernel "$kernel" -initrd "$initrd" \
    -append 'root=/dev/vda rw noresume console=ttyS0,115200n8' \
    -drive "if=virtio,file=$fixture/root.raw,format=raw,cache=none" \
    -drive "if=virtio,file=$fixture/journal.raw,format=raw,cache=none" \
    -drive "if=virtio,file=$fixture/input.raw,format=raw,cache=none,readonly=on" \
    -drive "if=virtio,file=$fixture/evidence.raw,format=raw,cache=none"
(cd "$fixture" && sha256sum --check --strict input-disk.sha256)
grep -Fq "LUMINOR_${fixture_name}_REBOOT_${phase^^}_STATUS=0" "$fixture/$phase.serial.log"
grep -Eq 'reboot: Power down|Powering off' "$fixture/$phase.serial.log"
[[ $(debugfs -R "cat /$phase.status" "$fixture/evidence.raw" 2>/dev/null) == 0 ]]
guest_log=$(debugfs -R "cat /$phase.log" "$fixture/evidence.raw" 2>/dev/null)
if [[ $mode == --routing-r2 ]]; then
    if [[ $phase == prepare ]]; then
        grep -Eq '^R2_PREPARED cdr_pending=7 routing_pending=[0-9]+$' <<<"$guest_log"
    else
        grep -Fxq 'R2_PERSISTENT_REBOOT=PASS' <<<"$guest_log"
        grep -Fxq 'R2_PERSISTENT_DOWNGRADE=PASS sessions=6 cdr=42 routing=12 pending=0' <<<"$guest_log"
    fi
elif [[ $phase == prepare ]]; then
    grep -Eq '^W2_REBOOT_PREPARED queued=[0-9]+$' <<<"$guest_log"
else
    grep -Fxq 'W2_PERSISTENT_REBOOT=PASS' <<<"$guest_log"
fi
if [[ $phase == prepare ]]; then
    # The guest is fully stopped. Read the queue from its disk, without
    # mounting it or allowing the admission service to drain it first.
    mkdir -m 0700 "$fixture/offline-queue"
    if [[ $mode == --routing-r2 ]]; then
        queue=$fixture/offline-queue
        queue_depth=()
        mkdir -p "$queue/var/lib" "$fixture/offline-journal"
        debugfs -R "rdump /var/lib/luminor-cdr-spool $queue/var/lib" "$fixture/root.raw" >"$fixture/queue-extraction.log" 2>&1
        debugfs -R "rdump /var/lib/luminor-cdr-routing $queue/var/lib" "$fixture/root.raw" >>"$fixture/queue-extraction.log" 2>&1
        debugfs -R "rdump /cdr $fixture/offline-journal" "$fixture/journal.raw" >>"$fixture/queue-extraction.log" 2>&1
        debugfs -R "rdump /routing $fixture/offline-journal" "$fixture/journal.raw" >>"$fixture/queue-extraction.log" 2>&1
        debugfs -R "dump /proof/journals-before.sha256 $fixture/journals-before.sha256" "$fixture/evidence.raw" >>"$fixture/queue-extraction.log" 2>&1
        [[ -s $fixture/journals-before.sha256 ]]
        (cd "$fixture/offline-journal" && sha256sum --check --strict --quiet "$fixture/journals-before.sha256")
    else
        debugfs -R "rdump /var/lib/luminor-rtcp-capture $fixture/offline-queue" "$fixture/root.raw" >"$fixture/queue-extraction.log" 2>&1
        queue=$fixture/offline-queue/luminor-rtcp-capture
        queue_depth=(-maxdepth 1)
    fi
    debugfs -R "dump /proof/queue-before.sha256 $fixture/queue-before.sha256" "$fixture/evidence.raw" >>"$fixture/queue-extraction.log" 2>&1
    manifest=$fixture/queue-before.sha256
    [[ -s $manifest && -d $queue ]]
    (cd "$queue" && sha256sum --check --strict --quiet "$manifest")
    [[ $(find "$queue" "${queue_depth[@]}" -type f -name '*.cdr' -printf . | wc -c) == "$(wc -l <"$manifest")" ]]
    printf 'verified_queue_files=%s\n' "$(wc -l <"$manifest")" >"$fixture/queue-offline.log"
    printf '0\n' >"$fixture/queue-offline.status"
else
    before=$(debugfs -R 'cat /proof/boot-before.txt' "$fixture/evidence.raw" 2>/dev/null)
    after=$(debugfs -R 'cat /proof/boot-after.txt' "$fixture/evidence.raw" 2>/dev/null)
    [[ $before && $after && $before != "$after" ]]
fi
printf '%s_QEMU_%s=PASS\n' "$fixture_name" "${phase^^}"
