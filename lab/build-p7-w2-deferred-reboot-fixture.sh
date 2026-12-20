#!/usr/bin/env bash
# Build new ext4 disks from a clean Debian root archive and the validated W2 bundle.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ $# == 3 && $EUID == 0 ]]
root_tar=$(realpath -e -- "$1")
release=$(realpath -e -- "$2")
out=$(realpath -m -- "$3")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
[[ -f $root_tar && -d $release/bundle && -f $release/profile.json && -f $release/rtpengine.conf ]]
mkdir -m 0700 -- "$out"
tree=$out/root-tree
input=$out/input-tree
mkdir "$tree" "$input"
tar -xpf "$root_tar" --numeric-owner --acls --xattrs -C "$tree"
[[ ! -e $tree/etc/luminor/sbc && ! -e $tree/opt/luminor/sbc/alpha/current ]]
# A raiz Debian vem de um contêiner de build. O marcador faria o systemd
# tratar o guest QEMU como Docker e ignorar funcionalidades de VM.
[[ ! -L $tree/run && ! -L $tree/run/systemd ]]
rm -f -- "$tree/.dockerenv" "$tree/run/.containerenv" "$tree/run/systemd/container"
# The bootable root must contain the device manager and system bus.
[[ -f $tree/usr/lib/systemd/system/systemd-udevd.service && -f $tree/usr/lib/systemd/system/dbus.service ]]
mkdir -p "$tree"/{proc,sys,dev,run,tmp,mnt}
chmod 1777 "$tree/tmp"
mkdir -p "$tree/var/lib/luminor-observability" "$tree/mnt/luminor-proof-input" "$tree/mnt/luminor-proof-evidence"
printf '%s\n' luminor-w2-reboot >"$tree/etc/hostname"
: >"$tree/etc/machine-id"

cp -a "$release/bundle" "$release/profile.json" "$release/rtpengine.conf" "$input/"
# The wrapper is part of the fixture source; the package manifest remains unchanged.
install -m 0644 "$repo/installer/install-v0.1.sh" "$input/bundle/installer/install-v0.1.sh"
mkdir "$input/lab"
for script in run-p7-w2-deferred-reboot-guest.sh verify-p7-w2-deferred-reboot.sh \
    verify-installed-rtcp-w2-deferred.sh check-p2-deferred-reinvite-sip.py \
    check-p7-media-concurrent-fixture.py check-p7-w2-deferred-sip-journal.py \
    check-p7-rtcp-window-journal.py check-p7-media-call-correlation.py check-p7-rtcp-hep.py \
    rtpengine_ng.py sip_cancel.py; do
    install -m 0644 "$repo/lab/$script" "$input/lab/$script"
done
(cd "$input" && find . -type f -print0 | sort -z | xargs -0 sha256sum) >"$out/input.sha256"
cp "$out/input.sha256" "$input/SHA256SUMS"
for script in run-p7-w2-deferred-reboot-guest.sh verify-p7-w2-deferred-reboot.sh verify-installed-rtcp-w2-deferred.sh; do
    bash -n "$input/lab/$script"
done

truncate -s 128M "$out/journal.raw"
truncate -s 256M "$out/input.raw"
truncate -s 256M "$out/evidence.raw"
mke2fs -q -F -t ext4 -L w2journal "$out/journal.raw"
mke2fs -q -F -t ext4 -L w2input -d "$input" "$out/input.raw"
mke2fs -q -F -t ext4 -L w2evidence "$out/evidence.raw"
journal_uuid=$(blkid -s UUID -o value "$out/journal.raw")
input_uuid=$(blkid -s UUID -o value "$out/input.raw")
evidence_uuid=$(blkid -s UUID -o value "$out/evidence.raw")
printf '\nUUID=%s /var/lib/luminor-observability ext4 defaults 0 2\n' "$journal_uuid" >>"$tree/etc/fstab"
printf 'UUID=%s /mnt/luminor-proof-input ext4 ro,nosuid,nodev,noexec 0 2\n' "$input_uuid" >>"$tree/etc/fstab"
printf 'UUID=%s /mnt/luminor-proof-evidence ext4 defaults,nosuid,nodev 0 2\n' "$evidence_uuid" >>"$tree/etc/fstab"

units=$tree/etc/systemd/system
mkdir -p "$units/multi-user.target.wants"
cat >"$units/luminor-proof-loopback.service" <<'UNIT'
[Unit]
Description=Luminor isolated QEMU test loopback
DefaultDependencies=no
After=local-fs.target
Before=network-online.target luminor-sbc-media.service luminor-sbc-signaling.service

[Service]
Type=oneshot
ExecStart=/usr/sbin/ip link set lo up
ExecStart=/usr/sbin/ip address replace 192.168.56.10/32 dev lo
ExecStart=/usr/sbin/ip address replace 192.168.56.20/32 dev lo
ExecStart=/usr/sbin/ip address replace 192.168.56.30/32 dev lo
ExecStart=/usr/sbin/ip address replace 192.168.56.31/32 dev lo
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
UNIT
cat >"$units/luminor-w2-reboot-proof.service" <<'UNIT'
[Unit]
Description=Luminor W2 persistent reboot proof
Requires=luminor-proof-loopback.service
After=luminor-proof-loopback.service
RequiresMountsFor=/mnt/luminor-proof-input /mnt/luminor-proof-evidence /var/lib/luminor-observability

[Service]
Type=oneshot
ExecStart=/bin/bash /mnt/luminor-proof-input/lab/run-p7-w2-deferred-reboot-guest.sh
TimeoutStartSec=900
StandardOutput=journal+console
StandardError=journal+console

[Install]
WantedBy=multi-user.target
UNIT
ln -s ../luminor-proof-loopback.service "$units/multi-user.target.wants/"
ln -s ../luminor-w2-reboot-proof.service "$units/multi-user.target.wants/"
truncate -s 4G "$out/root.raw"
mke2fs -q -F -t ext4 -L w2root -d "$tree" "$out/root.raw"
blkid "$out/"*.raw >"$out/filesystems.txt"
(cd "$out" && sha256sum input.raw >input-disk.sha256)
printf 'W2_REBOOT_DISKS=READY\n'
