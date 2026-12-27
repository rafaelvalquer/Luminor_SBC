#!/usr/bin/env bash
# Exercise the installed P5 TLS profile and leave the cloned guest powered off.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ $EUID == 0 && $(systemd-detect-virt --vm) == qemu &&
   $(cat /proc/1/comm) == systemd && $(ls /sys/class/net) == lo ]]
input=/mnt/luminor-proof-input
out=/mnt/luminor-proof-evidence
mountpoint -q "$input"
mountpoint -q "$out"
exec >>"$out/proof.log" 2>&1
finish() {
    local status=$?
    trap - EXIT
    printf '%s\n' "$status" >"$out/proof.status"
    sync
    printf 'P5 TLS INSTALLED STATUS=%s\n' "$status" >/dev/ttyS0
    systemctl poweroff --no-block
    exit "$status"
}
trap finish EXIT
trap 'exit 143' TERM
(cd "$input" && sha256sum --strict --quiet -c SHA256SUMS)
[[ $(cat /opt/luminor/sbc/alpha/current/COMMIT) == 76eb3a72d45375b636ea1a273e9bb04d2e07af98 ]]
source "$input/lab/check-p7-routing-ng-selection.sh"
[[ $ng_selection == 1 && $w2_selection == 1 ]]
test -z "$(dpkg --audit)"
dpkg-query -W opensips opensips-tls-module opensips-tlsmgm-module opensips-tls-openssl-module \
    luminor-sbc-opensips-modules luminor-sbc-rtpengine >"$out/packages.txt"
for service in signaling media cdr-spool sip-trace rtcp-capture rtcp-admission api agent; do
    systemctl start "luminor-sbc-$service.service"
done
ip address replace 192.168.56.31/32 dev lo
env_file=/etc/luminor/sbc/sip-trace.env
until=$(date -u -d '+45 min' '+%FT%TZ')
sed -i "/^LUMINOR_SIP_TRACE_DIAGNOSTIC_UNTIL=/s/=.*/=$until/" "$env_file"
systemctl restart luminor-sbc-sip-trace.service
export LUMINOR_LAB_INSTALLED_OFFLINE=1 LUMINOR_LAB_SIP_TRANSPORT=tls
export LUMINOR_LAB_CAPTURE_TLS_FIXTURE_SIP=1 LUMINOR_LAB_CALL_TIMEOUT_SECONDS=55
python3 -B "$input/lab/verify-p5-tls-installed.py" "$input/profile.json" "$out"
echo P5_TLS_INSTALLED=PASS
