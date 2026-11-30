#!/usr/bin/env bash
# Dedicated Debian VM only. Install packages and test units in a loopback-only namespace.
set -euo pipefail
umask 077
if (($# != 8 || EUID != 0)); then
    echo 'Usage: sudo bash lab/verify-p3-systemd.sh MODULE_DEB MODULE_SHA RTPENGINE_DEB RTPENGINE_SHA CONFIG_DEB CONFIG_SHA HOST_PRIVATE_IP NEW_EVIDENCE_DIR' >&2
    exit 2
fi
module_deb=$(realpath -- "$1")
module_sha=$2
media_deb=$(realpath -- "$3")
media_sha=$4
deb=$(realpath -- "$5")
sha=$6
sbc=$7
d=$(realpath -m -- "$8")
services_only=${LUMINOR_LAB_P3_SERVICES_ONLY:-0}
[[ $services_only == 0 || $services_only == 1 ]] || exit 2
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd -- "$repo"
for digest in "$module_sha" "$media_sha" "$sha"; do [[ $digest =~ ^[[:xdigit:]]{64}$ ]] || exit 2; done
printf '%s  %s\n' "$module_sha" "$module_deb" "$media_sha" "$media_deb" "$sha" "$deb" | sha256sum --check --strict
[[ $(dpkg-deb -f "$module_deb" Package) == luminor-sbc-opensips-modules ]]
[[ $(dpkg-deb -f "$media_deb" Package) == luminor-sbc-rtpengine ]]
[[ $(dpkg-deb -f "$deb" Package) == luminor-sbc-config ]]
[[ $(dpkg-deb -f "$deb" Version) == "$(dpkg-deb -f "$module_deb" Version)" ]]
[[ $(dpkg-deb -f "$deb" Version) == "$(dpkg-deb -f "$media_deb" Version)" ]]
[[ $(dpkg-deb -f "$module_deb" Architecture) == amd64 ]]
[[ $(dpkg-deb -f "$media_deb" Architecture) == amd64 ]]
for package in luminor-sbc-config luminor-sbc-opensips-modules luminor-sbc-rtpengine; do
    if [[ $(dpkg-query -W -f='${db:Status-Abbrev}' "$package" 2>/dev/null || true) == 'ii ' ]]; then
        if [[ $services_only == 1 && $package != luminor-sbc-config &&
            $(dpkg-query -W -f='${Version}' "$package") == "$(dpkg-deb -f "$deb" Version)" ]]; then continue; fi
        echo "This test expects a fresh VM without $package" >&2
        exit 1
    fi
done
for unit in media signaling; do
    [[ ! -e /etc/systemd/system/luminor-sbc-$unit.service.d ]]
    [[ $(systemctl show "luminor-sbc-$unit.service" -p LoadState --value) == not-found ]]
done
mkdir -- "$d"
python3 lab/render-p0.py --uac 192.168.56.10 --sbc "$sbc" --uas 192.168.56.30 --out "$d/config"
ns=luminor-p3-acceptance
test ! -e /etc/luminor/sbc
test ! -e "/run/netns/$ns"
ip netns add "$ns"
trap 'systemctl stop luminor-sbc-signaling.service luminor-sbc-media.service 2>/dev/null || true; ip netns del "$ns"' EXIT
ip -n "$ns" link set lo up
for addr in 192.168.56.10 "$sbc" 192.168.56.30; do ip -n "$ns" addr add "$addr/32" dev lo; done
test "$(ip -n "$ns" -o link show | wc -l)" -eq 1
test -z "$(ip -n "$ns" route show default)"
for unit in signaling media; do
 path="/etc/systemd/system/luminor-sbc-$unit.service.d"
 mkdir -m 0755 "$path"
 printf '[Service]\nNetworkNamespacePath=/run/netns/%s\n' "$ns" > "$path/90-lab-isolation.conf"
done
systemctl daemon-reload
dpkg -i "$module_deb" | tee "$d/modules-install.log"
dpkg -i "$media_deb" | tee "$d/media-install.log"
args=(--package "$deb" --sha256 "$sha" --config-dir "$d/config" --private-ip "$sbc")
if [[ $services_only == 1 ]]; then
    echo 'Lab services-only mode: direct package installation and namespace-bound service startup' | tee "$d/install.log"
    dpkg -i "$deb" | tee -a "$d/install.log"
    install -d -m 0755 /etc/luminor/sbc
    install -m 0644 "$d/config/opensips.cfg" "$d/config/rtpengine.conf" /etc/luminor/sbc/
    systemctl daemon-reload
else
    bash "$repo/installer/install.sh" "${args[@]}" | tee "$d/install.log"
fi
for unit in signaling media; do
 name="luminor-sbc-$unit.service"
 test "$(systemctl show "$name" -p NetworkNamespacePath --value)" = "/run/netns/$ns"
done
if [[ $services_only == 1 ]]; then
    systemctl start luminor-sbc-signaling.service
    for unit in signaling media; do
        systemctl is-active "luminor-sbc-$unit.service" | tee -a "$d/start.log"
    done
else
    bash "$repo/installer/install.sh" "${args[@]}" --start | tee "$d/reinstall.log"
fi
for unit in signaling media; do
 name="luminor-sbc-$unit.service"
 pid=$(systemctl show "$name" -p MainPID --value)
 test "$(stat -Lc %i "/proc/$pid/ns/net")" = "$(stat -Lc %i "/run/netns/$ns")"
    if [[ $unit == media ]]; then
        test "$(readlink -f "/proc/$pid/exe")" = /usr/lib/luminor/sbc/rtpengine/rtpengine
    fi
 printf '%s %s\n' "$name" "$pid"
done
ip netns exec "$ns" ss -H -lntu | tee "$d/listeners-isolated.txt"
ss -H -lntu >"$d/listeners-host.txt"
if awk '$1 == "udp" || $1 == "tcp" {
    port = $5; sub(/^.*:/, "", port)
    if (port ~ /^(2223|5060|5061)$/ || ($1 == "udp" && port >= 20000 && port <= 20199)) found=1
} END {exit !found}' "$d/listeners-host.txt"; then
    echo 'Unexpected signaling or media listener in the host namespace' >&2
    exit 1
fi
journalctl -u luminor-sbc-media.service -u luminor-sbc-signaling.service -n 80 --no-pager >"$d/journal.txt"
mkdir -- "$d/call"
cd -- "$d/call"
cp "$repo/lab/sipp/p0-uas.xml" uas.xml
cp "$repo/lab/sipp/p0-uac.xml" uac.xml
ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw uac.alaw
ffmpeg -v error -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=4' -ac 1 -f alaw uas.alaw
ip netns exec "$ns" tcpdump --immediate-mode -ni lo -U -s0 -w call.pcap udp > tcpdump.log 2>&1 &
capture=$!
ip netns exec "$ns" sipp -sf uas.xml -i 192.168.56.30 -p 5060 -mi 192.168.56.30 \
    -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -l 1 -trace_msg -timeout 30s -timeout_error > uas.log 2>&1 &
uas=$!
sleep .5
caller_status=0
ip netns exec "$ns" sipp "$sbc:5060" -sf uac.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 \
    -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -timeout 30s -timeout_error > uac.log 2>&1 ||
    caller_status=$?
uas_status=0
wait "$uas" || uas_status=$?
sleep .25
kill -TERM "$capture"
wait "$capture"
[[ $caller_status == 0 && $uas_status == 0 ]]
python3 "$repo/lab/sipp/check-sip-dialogs.py" call.pcap --sbc "$sbc" | tee dialogs.txt
python3 "$repo/lab/sipp/extract-pcma.py" call.pcap received-uac.wav --sbc "$sbc" --endpoint 192.168.56.10 --port 21000
python3 "$repo/lab/sipp/extract-pcma.py" call.pcap received-uas.wav --sbc "$sbc" --endpoint 192.168.56.30 --port 22000
python3 "$repo/lab/sipp/check-pcma-tones.py" received-uac.wav received-uas.wav | tee tones.txt
sha256sum call.pcap > SHA256SUMS
