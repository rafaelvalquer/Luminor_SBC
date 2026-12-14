#!/usr/bin/env bash
# Exercise the unified installer in a fresh guest, then run the integrated call proof.
set -euo pipefail
umask 077
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
input=${1:?read-only release and fixture directory}
evidence=${2:?evidence directory}
digest=${LUMINOR_UNIFIED_DIGEST:?trusted release manifest SHA-256}
[[ $EUID == 0 && $(cat /proc/1/comm) == systemd ]]
if [[ ${LUMINOR_CLEAN_VM:-0} == 1 ]]; then
    [[ $(systemd-detect-virt --vm) == qemu && $(cat /sys/class/dmi/id/sys_vendor) == QEMU ]]
else
    [[ $(cat /run/systemd/container) == systemd-nspawn ]]
fi
[[ $(find /sys/class/net -mindepth 1 -maxdepth 1 -printf '%f\n') == lo ]]
[[ $(findmnt -n -o OPTIONS -T "$input") =~ (^|,)ro(,|$) ]]
[[ ! -e /etc/luminor/sbc && ! -e /opt/luminor/sbc/alpha/current ]]
for package in opensips rtpengine-daemon postgresql-17; do
    if dpkg-query -s "$package" 2>/dev/null | grep -Fxq 'Status: install ok installed'; then exit 1; fi
done
mkdir -p "$evidence"
if ! command -v ip >/dev/null; then
    apt-get install -y --no-download --no-install-recommends iproute2 >"$evidence/test-network-tool.log" 2>&1
fi
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) && -z $(ip -6 route show default) ]]
ip link set lo up
for ip in 192.168.56.{10,20,30}; do ip addr replace "$ip/32" dev lo; done
snapshot() { ip -o link show; ip -4 route show; ip -6 route show; }
snapshot >"$evidence/network-before.txt"
args=(--release-dir "$input" --profile "$input/profile.json" --media "$input/rtpengine.conf"
      --private-ip 192.168.56.20 --node unified-node --sip-ladder-trunk pbx --offline)
if bash "$input/installer/install-v0.1.sh" "${args[@]}" --manifest-sha256 "$(printf '%064d' 0)" >"$evidence/invalid-release.log" 2>&1; then
    exit 1
fi
grep -Fq 'release manifest digest mismatch' "$evidence/invalid-release.log"
[[ ! -e /etc/luminor/sbc && ! -e /etc/postgresql/17/main ]]
bash "$input/installer/install-v0.1.sh" "${args[@]}" --manifest-sha256 "$digest" >"$evidence/unified-install.log" 2>&1
snapshot >"$evidence/network-after.txt"
cmp -s "$evidence/network-before.txt" "$evidence/network-after.txt"
sha256sum /etc/luminor/sbc/opensips.cfg /etc/luminor/sbc/rtpengine.conf >"$evidence/profile-before.sha256"
if bash "$input/installer/install-v0.1.sh" "${args[@]}" --manifest-sha256 "$digest" >"$evidence/reinstall-rejected.log" 2>&1; then
    exit 1
fi
grep -Fq 'existing installation' "$evidence/reinstall-rejected.log"
sha256sum --check --quiet "$evidence/profile-before.sha256"
for unit in luminor-sbc-alpha.target luminor-sbc-signaling.service luminor-sbc-cdr-spool.service luminor-sbc-sip-trace.service; do
    systemctl is-enabled --quiet "$unit"
done
ss -H -ltn 'sport = :8080' | awk '$4 == "127.0.0.1:8080" { found=1 } END { exit !found }'
[[ -z $(ss -H -ltn 'sport = :5432') ]]
apt-get install -y --no-download --no-install-recommends sip-tester tcpdump tshark ffmpeg >"$evidence/test-tools.log" 2>&1
if [[ ${LUMINOR_CLEAN_BACKUP:-} ]]; then
    bash "$input/restore-unified-clean-debian.sh" "$input" "$evidence" "$LUMINOR_CLEAN_BACKUP"
fi
LUMINOR_CLEAN_VERIFY_ONLY=1 bash "$input/verify-integrated-clean-debian.sh" "$input" "$evidence"
