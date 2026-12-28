#!/usr/bin/env bash
# Run the managed media matrix in a disposable, loopback-only Debian guest.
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
capturer=
finish() {
    local status=$?
    trap - EXIT
    if [[ $capturer ]]; then kill -INT "$capturer" 2>/dev/null || :; wait "$capturer" || :; fi
    printf '%s\n' "$status" >"$out/proof.status"
    sync
    printf 'P2 INSTALLED MEDIA STATUS=%s\n' "$status" >/dev/ttyS0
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
dpkg-query -W opensips luminor-sbc-{config,opensips-modules,rtpengine} >"$out/packages.txt"
for service in signaling media cdr-spool rtcp-capture rtcp-admission api agent; do
    systemctl start "luminor-sbc-$service.service"
done
ip address replace 192.168.56.31/32 dev lo
tcpdump --immediate-mode -B 4096 -ni lo -U -s0 -w "$out/media.pcap"     'udp port 5060 or udp portrange 20000-20199 or udp port 2223' >"$out/tcpdump.log" 2>&1 &
capturer=$!
for ((i=0; i<30; i++)); do
    if grep -q 'listening on lo' "$out/tcpdump.log"; then break; fi
    kill -0 "$capturer"
    sleep .1
done
grep -q 'listening on lo' "$out/tcpdump.log"
pacing=deadline
if [[ -f $input/rtp-pacing ]]; then pacing=$(cat "$input/rtp-pacing"); fi
pace_options=()
case $pacing in
    deadline) ;;
    min-spacing) pace_options=(--min-spacing) ;;
    *) exit 2 ;;
esac
printf '%s\n' "$pacing" >"$out/rtp-pacing.txt"
python3 -B "$input/lab/verify-p2-installed-media.py" "$input/profile.json" "$input/lab/tones" "$out" "${pace_options[@]}"
kill -INT "$capturer"
wait "$capturer"
capturer=
grep -Fxq '0 packets dropped by kernel' "$out/tcpdump.log"
echo P2_INSTALLED_MEDIA=PASS
