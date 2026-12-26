#!/usr/bin/env bash
# Build new ext4 disks for a persistent observability fixture.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ ( $# == 3 || $# == 4 || $# == 5 ) && $EUID == 0 ]]
mode=${4:---w2-deferred}
[[ $mode == --w2-deferred || $mode == --routing-r2 ]]
root_tar=$(realpath -e -- "$1")
release=$(realpath -e -- "$2")
out=$(realpath -m -- "$3")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
[[ -f $root_tar ]]
if [[ $mode == --routing-r2 ]]; then
    [[ $# == 5 ]]
    legacy=$(realpath -e -- "$5")
    [[ -f $release/SHA256SUMS && -f $release/packages/SHA256SUMS ]]
    (cd "$release" && sha256sum --check --strict --quiet SHA256SUMS)
    (cd "$release/packages" && sha256sum --check --strict --quiet SHA256SUMS)
    (cd "$legacy" && sha256sum --check --strict --quiet SHA256SUMS)
    (cd "$legacy/packages" && sha256sum --check --strict --quiet SHA256SUMS)
    legacy_debs=("$legacy/packages/"luminor-sbc-cdr-spool_*.deb)
    [[ ${#legacy_debs[@]} == 1 && -f ${legacy_debs[0]} ]]
    modules_debs=("$release/packages/"luminor-sbc-opensips-modules_*.deb)
    config_debs=("$release/packages/"luminor-sbc-config_*.deb)
    [[ ${#modules_debs[@]} == 1 && ${#config_debs[@]} == 1 && -f ${modules_debs[0]} && -f ${config_debs[0]} ]]
    identity=$(dpkg-deb -f "${modules_debs[0]}" X-Luminor-B2B-NG-Identity)
    [[ $identity == "$(dpkg-deb -f "${config_debs[0]}" X-Luminor-B2B-NG-Identity)" && ( ! $identity || $identity == v1 ) ]]
    w2_activation=$(dpkg-deb -f "${config_debs[0]}" X-Luminor-RTCP-W2-Activation)
    [[ ! $w2_activation || $w2_activation == paired-codec-defer-v1 ]]
    fixture_name=r2
    guest=run-p7-routing-r2-reboot-guest.sh
    scripts=("$guest" verify-p7-routing-r2-persistent.sh verify-systemd-native-credentials.sh
        verify-p7-routing-r2-persistent-downgrade.sh check-cdr-evi-failure.py
        check-p2-deferred-reinvite-sip.py rtpengine_ng.py sip_cancel.py check-p7-routing-ng-selection.sh
        check-p7-routing-media.py check-p7-media-concurrent-fixture.py)
    shell_scripts=("$guest" verify-p7-routing-r2-persistent.sh verify-systemd-native-credentials.sh
        verify-p7-routing-r2-persistent-downgrade.sh check-p7-routing-ng-selection.sh)
else
    [[ $# == 3 || $# == 4 ]]
    [[ -d $release/bundle && -f $release/profile.json && -f $release/rtpengine.conf ]]
    fixture_name=w2
    guest=run-p7-w2-deferred-reboot-guest.sh
    scripts=("$guest" verify-p7-w2-deferred-reboot.sh verify-installed-rtcp-w2-deferred.sh
        check-p2-deferred-reinvite-sip.py check-p7-media-concurrent-fixture.py
        check-p7-w2-deferred-sip-journal.py check-p7-rtcp-window-journal.py
        check-p7-media-call-correlation.py check-p7-rtcp-hep.py rtpengine_ng.py sip_cancel.py)
    shell_scripts=("$guest" verify-p7-w2-deferred-reboot.sh verify-installed-rtcp-w2-deferred.sh)
fi
mkdir -m 0700 -- "$out"
printf '%s\n' "$mode" >"$out/fixture-mode"
if [[ $mode == --routing-r2 ]]; then
    sha256sum "$root_tar" >"$out/source-root.sha256"
fi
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
printf 'luminor-%s-reboot\n' "$fixture_name" >"$tree/etc/hostname"
: >"$tree/etc/machine-id"

if [[ $mode == --routing-r2 ]]; then
    cp -a "$release" "$input/bundle"
    install -m 0644 "${legacy_debs[0]}" "$input/legacy-spool.deb"
    python3 "$repo/lab/check-sip-ladder-native.py" profile "$repo" "$input/profile.json" failover
    python3 - "$input/profile.json" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
profile = json.loads(path.read_text())
profile["observability"] = {"level": "standard", "routing_journal_format": "r2", "sip_ladder_trunks": ["pbx"]}
path.write_text(json.dumps(profile))
PY
    cat >"$input/rtpengine.conf" <<'MEDIA'
[rtpengine]
interface = 192.168.56.20
listen-ng = 127.0.0.1:2223
port-min = 20000
port-max = 20199
MEDIA
    if [[ ! $identity ]]; then printf '%s\n' 'delete-delay = 0' >>"$input/rtpengine.conf"; fi
    if [[ $w2_activation ]]; then printf '%s\n' 'codec-direction-limits = 2,2,1,1' >>"$input/rtpengine.conf"; fi
else
    cp -a "$release/bundle" "$release/profile.json" "$release/rtpengine.conf" "$input/"
fi
# The wrapper is part of the fixture source; the package manifest remains unchanged.
install -m 0644 "$repo/installer/install-v0.1.sh" "$input/bundle/installer/install-v0.1.sh"
mkdir "$input/lab"
for script in "${scripts[@]}"; do
    install -m 0644 "$repo/lab/$script" "$input/lab/$script"
done
(cd "$input" && find . -type f -print0 | sort -z | xargs -0 sha256sum) >"$out/input.sha256"
cp "$out/input.sha256" "$input/SHA256SUMS"
for script in "${shell_scripts[@]}"; do
    bash -n "$input/lab/$script"
done

truncate -s 128M "$out/journal.raw"
truncate -s 256M "$out/input.raw"
truncate -s 256M "$out/evidence.raw"
mke2fs -q -F -t ext4 -L "${fixture_name}journal" "$out/journal.raw"
mke2fs -q -F -t ext4 -L "${fixture_name}input" -d "$input" "$out/input.raw"
mke2fs -q -F -t ext4 -L "${fixture_name}evidence" "$out/evidence.raw"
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
cat >"$units/luminor-${fixture_name}-reboot-proof.service" <<UNIT
[Unit]
Description=Luminor ${fixture_name} persistent reboot proof
Requires=luminor-proof-loopback.service dbus.service
After=luminor-proof-loopback.service dbus.service
RequiresMountsFor=/mnt/luminor-proof-input /mnt/luminor-proof-evidence /var/lib/luminor-observability

[Service]
Type=oneshot
ExecStart=/bin/bash /mnt/luminor-proof-input/lab/$guest
TimeoutStartSec=900
StandardOutput=journal+console
StandardError=journal+console

[Install]
WantedBy=multi-user.target
UNIT
ln -s ../luminor-proof-loopback.service "$units/multi-user.target.wants/"
ln -s "../luminor-${fixture_name}-reboot-proof.service" "$units/multi-user.target.wants/"
truncate -s 4G "$out/root.raw"
mke2fs -q -F -t ext4 -L "${fixture_name}root" -d "$tree" "$out/root.raw"
blkid "$out/"*.raw >"$out/filesystems.txt"
(cd "$out" && sha256sum input.raw >input-disk.sha256)
if [[ $mode == --routing-r2 ]]; then
    sha256sum --check --strict "$out/source-root.sha256"
fi
printf '%s_REBOOT_DISKS=READY\n' "${fixture_name^^}"
