#!/usr/bin/env bash
# Exercise a legacy install, paired upgrade and rollback in a disposable QEMU guest.
set -Eeuo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
umask 077

if (($# != 2 || EUID != 0)) ||
    [[ $(systemd-detect-virt --vm) != qemu || $(ps -p 1 -o comm=) != systemd ||
       $(ip -o link show | wc -l) != 1 || -n $(ip route show table all default) ||
       -n $(ip -6 route show table all default) ]]; then
    echo 'Usage on a disposable Debian QEMU guest with no network card: verify-p7-paired-opensips-package.sh INPUT_DIR NEW_EVIDENCE_DIR' >&2
    exit 2
fi
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $(dpkg --print-architecture) == amd64 && $(dpkg-query -W -f='${Version}' opensips) == 3.6.10-1 ]]

inputs=$(realpath -e -- "$1")
out=$(realpath -m -- "$2")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
sip=luminor-sbc-signaling.service
media=luminor-sbc-media.service
ns=luminor-p7-package
config=/etc/luminor/sbc
lib=/usr/lib/luminor/sbc
runtime=$lib/opensips-runtime.sh
core=$lib/opensips/opensips
modules=$lib/opensips/modules
release_manifest=$lib/opensips-runtime-v1.sha256
installed_manifest=$lib/opensips/runtime-sha256.txt
work_cfg=/run/luminor-sbc-signaling/opensips.cfg

[[ ! -e $config && ! -e /run/netns/$ns ]]
for unit in "$sip" "$media"; do
    [[ $(systemctl show "$unit" -p LoadState --value) == not-found &&
       ! -e /etc/systemd/system/$unit.d ]]
done
mkdir -- "$out"
cleanup() {
    journalctl -u "$sip" -u "$media" --no-pager > "$out/systemd.log" || true
    systemctl stop "$sip" "$media" || true
    if [[ -e /run/netns/$ns ]]; then ip netns del "$ns"; fi
}
trap cleanup EXIT

(
    cd -- "$inputs"
    cmp <(printf '%s\n' legacy/config.deb legacy/modules.deb paired/config.deb paired/modules.deb rtpengine.deb | sort) \
        <(cut -c 67- SHA256SUMS | sort)
    sha256sum --check --strict SHA256SUMS
) > "$out/package-checksums.txt"
for set in legacy paired; do
    [[ $(dpkg-deb -f "$inputs/$set/config.deb" Package) == luminor-sbc-config &&
       $(dpkg-deb -f "$inputs/$set/modules.deb" Package) == luminor-sbc-opensips-modules ]]
done
[[ $(dpkg-deb -f "$inputs/rtpengine.deb" Package) == luminor-sbc-rtpengine ]]
dpkg --compare-versions "$(dpkg-deb -f "$inputs/paired/modules.deb" Version)" gt \
    "$(dpkg-deb -f "$inputs/legacy/modules.deb" Version)"
dpkg --compare-versions "$(dpkg-deb -f "$inputs/paired/config.deb" Version)" gt \
    "$(dpkg-deb -f "$inputs/legacy/config.deb" Version)"

ip -o link show > "$out/host-links-before.txt"
ip address show > "$out/host-addresses-before.txt"
ip route show table all > "$out/host-routes-before.txt"
ip -6 route show table all >> "$out/host-routes-before.txt"
ss -H -lntu | sort > "$out/host-listeners-before.txt"
ip netns add "$ns"
ip -n "$ns" link set lo up
for address in 192.168.56.10 192.168.56.20 192.168.56.30; do ip -n "$ns" addr add "$address/32" dev lo; done
for unit in "$sip" "$media"; do
    dir=/etc/systemd/system/$unit.d
    mkdir -p "$dir"
    printf '[Service]\nNetworkNamespacePath=/run/netns/%s\nRestart=no\n' "$ns" > "$dir/proof.conf"
done

install_set() {
    local set=$1 log=$2
    dpkg -i "$inputs/$set/modules.deb" "$inputs/$set/config.deb" > "$out/$log-install.log" 2>&1
    [[ -z $(dpkg --audit) ]]
    systemctl daemon-reload
}
check_service() {
    local phase=$1 expected=$2 pid=
    ip netns exec "$ns" "$runtime" --check "$config/opensips.cfg" > "$out/$phase-check.log" 2>&1
    systemctl start "$sip"
    for _ in {1..60}; do
        pid=$(systemctl show "$sip" -p MainPID --value)
        if ((pid > 0)) && [[ $(readlink "/proc/$pid/exe" 2>/dev/null) == "$expected" ]] &&
            ip netns exec "$ns" ss -H -lun 'sport = :5060' | grep -q '192.168.56.20:5060'; then
            break
        fi
        sleep .2
    done
    systemctl is-active --quiet "$sip"
    systemctl is-active --quiet "$media"
    [[ $(readlink "/proc/$pid/exe") == "$expected" &&
       $(stat -Lc %i "/proc/$pid/ns/net") == "$(stat -Lc %i "/run/netns/$ns")" ]]
    printf '%s\n' "$expected" > "$out/$phase-executable.txt"
    [[ -s $work_cfg ]]
    for module in tm b2b_entities b2b_logic rtp_relay rtpengine; do
        grep -F "$modules/$module.so" "/proc/$pid/maps" > "$out/$phase-$module-maps.txt"
    done
    ip netns exec "$ns" bash "$repo/lab/sipp/verify-published-call.sh" "$out/$phase-call" 192.168.56.20 \
        > "$out/$phase-sip.log" 2>&1
    ip netns exec "$ns" python3 -B "$repo/lab/rtpengine_ng.py" list |
        tee "$out/$phase-ng.json" | python3 -c 'import json,sys; assert json.load(sys.stdin)["calls"] == []'
    systemctl stop "$sip"
    [[ $(systemctl show "$sip" -p Result --value) == success ]] && [[ ! -e /proc/$pid ]]
}
reject_start() {
    local control=$1 status=0
    local target=$out/protected-config
    printf 'existing runtime config\n' > "$target"
    timeout --kill-after=2s 10s ip netns exec "$ns" "$runtime" --start "$config/opensips.cfg" "$target" \
        > "$out/reject-$control.log" 2>&1 || status=$?
    [[ $status == 69 ]]
    grep -Fq 'requires the exact OpenSIPS core and modules' "$out/reject-$control.log"
    cmp <(printf 'existing runtime config\n') "$target"
}

dpkg -i "$inputs/rtpengine.deb" > "$out/media-install.log" 2>&1
install_set legacy legacy
install -d -m 0755 "$config"
install -m 0644 /usr/share/luminor/sbc/examples/{opensips.cfg,rtpengine.conf} "$config/"
sha256sum "$config/"{opensips.cfg,rtpengine.conf} /usr/sbin/opensips > "$out/unchanged.sha256"
check_service legacy /usr/sbin/opensips
systemctl stop "$media"

install_set paired paired
[[ $(stat -c '%u:%g:%a' "$core") == 0:0:755 ]]
cmp "$release_manifest" "$installed_manifest"
(cd -- "$lib/opensips" && sha256sum --check --strict runtime-sha256.txt) > "$out/paired-runtime-checksums.txt"
mv -- "$core" "$core.proof"
reject_start absent-core
mv -- "$release_manifest" "$release_manifest.proof"
mv -- "$installed_manifest" "$installed_manifest.proof"
reject_start absent-all-pair-artifacts
negative_systemctl_status=0
systemctl start "$sip" > "$out/reject-systemd-start.log" 2>&1 || negative_systemctl_status=$?
for _ in {1..60}; do
    if systemctl is-failed --quiet "$sip"; then break; fi
    sleep .2
done
((negative_systemctl_status > 0))
systemctl show "$sip" -p ExecStartPre --value > "$out/reject-systemd-preflight.txt"
grep -Fq 'status=69' "$out/reject-systemd-preflight.txt"
printf 'systemctl_start=%s\nexec_start_pre_status=69\n' "$negative_systemctl_status" > "$out/reject-systemd-status.txt"
journalctl -u "$sip" --no-pager > "$out/reject-systemd-journal.txt"
grep -Fq 'requires the exact OpenSIPS core and modules' "$out/reject-systemd-journal.txt"
[[ -z $(ip netns exec "$ns" ss -H -lun 'sport = :5060') ]]
systemctl reset-failed "$sip"
mv -- "$installed_manifest.proof" "$installed_manifest"
mv -- "$release_manifest.proof" "$release_manifest"
mv -- "$core.proof" "$core"

mv -- "$release_manifest" "$release_manifest.proof"
reject_start absent-release-manifest
mv -- "$release_manifest.proof" "$release_manifest"

mv -- "$modules/rtp_relay.so" "$modules/rtp_relay.so.proof"
cp -- "$modules/rtp_relay.so.proof" "$modules/rtp_relay.so"
printf '\0' >> "$modules/rtp_relay.so"
(cd -- "$lib/opensips" && sha256sum -- opensips modules/{tm,b2b_entities,b2b_logic,rtp_relay,rtpengine}.so) > "$installed_manifest"
reject_start changed-module-with-new-engine-manifest
mv -- "$modules/rtp_relay.so.proof" "$modules/rtp_relay.so"
cp -- "$release_manifest" "$installed_manifest"

check_service paired "$core"
systemctl stop "$media"
install_set legacy rollback
[[ ! -e $core && ! -e $release_manifest && ! -e $installed_manifest ]]
check_service rollback /usr/sbin/opensips
systemctl stop "$media"
sha256sum --check --strict "$out/unchanged.sha256" > "$out/rollback-checksums.txt"
ip netns del "$ns"
[[ ! -e /run/netns/$ns ]]
ip -o link show | cmp "$out/host-links-before.txt" -
ip address show | cmp "$out/host-addresses-before.txt" -
{ ip route show table all; ip -6 route show table all; } | cmp "$out/host-routes-before.txt" -
ss -H -lntu | sort | cmp "$out/host-listeners-before.txt" -
printf '%s\n' 'P7 PAIRED OPENSIPS SYSTEMD PASS' | tee "$out/status.txt"
