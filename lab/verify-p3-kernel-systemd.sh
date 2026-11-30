#!/usr/bin/env bash
# Exercise package files on a dedicated Debian lab VM with systemd and RTPengine installed.
set -euo pipefail
[[ $# == 3 && $EUID == 0 ]] || {
    echo 'Usage: verify-p3-kernel-systemd.sh CONFIG_DEB SHA256 NEW_EVIDENCE_DIR' >&2
    exit 2
}
package=$(realpath -e -- "$1")
[[ $2 =~ ^[[:xdigit:]]{64}$ && $(dpkg-deb -f "$package" Package) == luminor-sbc-config ]] || exit 2
printf '%s  %s\n' "$2" "$package" | sha256sum --check --strict
out=$(realpath -m -- "$3")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
media=luminor-sbc-media.service
signaling=luminor-sbc-signaling.service
kernel=/proc/rtpengine/42
for unit in "$signaling" "$media"; do
    [[ $(systemctl show -p ActiveState --value "$unit") == inactive ]]
done
test ! -e "$kernel"
mkdir -- "$out"
work=$(mktemp -d /run/luminor-kernel-test.XXXXXXXX)
ns=${work##*/}
media_dir=/run/systemd/system/$media.d
sig_dir=/run/systemd/system/$signaling.d
unit_override=/run/systemd/system/$media
unit_linked=0
call_pid=
cleanup() {
    if [[ $call_pid ]]; then wait "$call_pid" || true; fi
    systemctl stop "$signaling" "$media" || true
    rm -f -- "$media_dir/98-$ns.conf" "$media_dir/99-$ns.conf" "$sig_dir/99-$ns.conf"
    if ((unit_linked)); then rm -- "$unit_override"; fi
    systemctl daemon-reload
    if [[ -e /run/netns/$ns ]]; then ip netns del "$ns"; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
chmod 0755 "$work"
dpkg-deb -x "$package" "$work/package"
rtp="$work/package/usr/lib/luminor/sbc"
sample="$work/package/usr/share/luminor/sbc/examples/kernel-media.conf"
python3 "$repo/lab/render-p0.py" --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 --out "$work/config"
ip netns add "$ns"
ip -n "$ns" link set lo up
for addr in 192.168.56.10 192.168.56.20 192.168.56.30; do ip -n "$ns" addr add "$addr/32" dev lo; done
[[ $(ip -n "$ns" -o link show | wc -l) == 1 && -z $(ip -n "$ns" route show default) ]]
mkdir -p "$media_dir" "$sig_dir"
install -m 0644 "$sample" "$media_dir/98-$ns.conf"
printf '[Service]\nNetworkNamespacePath=/run/netns/%s\nBindReadOnlyPaths=%s/config:/etc/luminor/sbc\n' \
    "$ns" "$work" > "$sig_dir/99-$ns.conf"
cp "$sig_dir/99-$ns.conf" "$media_dir/99-$ns.conf"
ln -s -- "$work/package/usr/lib/systemd/system/$media" "$unit_override"
unit_linked=1
cat >> "$media_dir/99-$ns.conf" <<EOF
Restart=no
BindReadOnlyPaths=$rtp/rtpengine-runtime.py:/usr/lib/luminor/sbc/rtpengine-runtime.py
BindReadOnlyPaths=$rtp/rtpengine_ng.py:/usr/lib/luminor/sbc/rtpengine_ng.py
EOF
systemctl daemon-reload
if systemctl start "$media"; then
    echo 'KERNEL unexpectedly started without a rule' >&2
    exit 1
fi
journalctl "_SYSTEMD_INVOCATION_ID=$(systemctl show -p InvocationID --value "$media")" --no-pager > "$out/refusal.log"
grep -F 'existing IPv4 RTPengine firewall rule could not be verified' "$out/refusal.log"
test ! -e "$kernel"
ng() { ip netns exec "$ns" python3 "$rtp/rtpengine_ng.py" "$@"; }
verify_call() {
    local mode=$1 pid call
    systemctl start "$signaling"
    pid=$(systemctl show -p MainPID --value "$media")
    [[ $(readlink -f "/proc/$pid/exe") == /usr/lib/luminor/sbc/rtpengine/rtpengine ]]
    [[ $(stat -Lc %i "/proc/$pid/ns/net") == "$(stat -Lc %i "/run/netns/$ns")" ]]
    awk '/^(CapInh|CapPrm|CapEff|CapAmb):/ { if ($2 !~ /^0+$/) exit 1; count++ }
        /^NoNewPrivs:/ { nnp=$2 } /^Uid:/ { uid=$2 } END { if (count != 4 || nnp != 1 || !uid) exit 1 }' \
        "/proc/$pid/status"
    grep -E '^(Uid|Groups|CapInh|CapPrm|CapEff|CapAmb|NoNewPrivs):' "/proc/$pid/status" > "$out/$mode-privileges.txt"
    ip netns exec "$ns" bash "$repo/lab/sipp/verify-published-call.sh" "$out/$mode-call" 192.168.56.20 > "$out/$mode.log" 2>&1 &
    call_pid=$!
    call=
    for ((i=0; i<32; i++)); do
        ng list > "$out/$mode-sessions-active.json"
        call=$(python3 -c 'import json, sys; print(*json.load(sys.stdin)["calls"])' < "$out/$mode-sessions-active.json")
        [[ -z $call ]] || break
        kill -0 "$call_pid"
        sleep .15
    done
    [[ -n $call ]]
    sleep 3.85
    ng query "$call" > "$out/$mode-streams.json"
    if [[ $mode == KERNEL ]]; then cat "$kernel/list" > "$out/kernel-list-active.txt"; fi
    wait "$call_pid"
    call_pid=
    for peer in uac uas; do
        grep -F "received-$peer.wav: 200 packets, 0 duplicates, 0 missing samples" "$out/$mode.log"
    done
    ng list > "$out/$mode-sessions-after.json"
    python3 - "$mode" "$out" <<'PY'
import json
from pathlib import Path
import re
import sys

mode, directory = sys.argv[1], Path(sys.argv[2])
streams = [stream for stream in json.loads((directory / f"{mode}-streams.json").read_text())["streams"]
           if stream["rtp"]]
assert len(streams) == 2 and all(stream["packets"] > 0 for stream in streams), streams
assert not json.loads((directory / f"{mode}-sessions-after.json").read_text())["calls"]
if mode == "KERNEL":
    assert all(stream["last_kernel_packet"] > 0 for stream in streams), streams
    table = (directory / "kernel-list-active.txt").read_text()
    for stream in streams:
        entry = next(block for block in table.split("local inet4 ")[1:]
                     if block.partition("\n")[0].endswith(f":{stream['local_port']}"))
        assert re.search(r"RTP payload type\s+8:\s+\d+ bytes,\s+[1-9]\d* packets", entry), entry
else:
    assert all(stream["forwarding"] == "USERSPACE" for stream in streams), streams
print(f"PASS: {mode} forwarded PCMA in both directions and released the NG session")
PY
    if [[ $mode == KERNEL ]]; then [[ -z $(cat "$kernel/list") ]]; fi
    systemctl stop "$signaling" "$media"
    test ! -e "$kernel"
}
printf 'Environment=LUMINOR_MEDIA_MODE=AUTO\n' >> "$media_dir/99-$ns.conf"
systemctl daemon-reload
verify_call AUTO
opts=(--config-file="$work/config/rtpengine.conf" --table=42 --nftables-chain=luminor_rtpengine
      --nftables-base-chain=INPUT --nftables-family=ip)
ip netns exec "$ns" /usr/lib/luminor/sbc/rtpengine/rtpengine "${opts[@]}" --nftables-start
ip netns exec "$ns" nft list ruleset > "$out/rules-before.txt"
sed -i '$d' "$media_dir/99-$ns.conf"
systemctl daemon-reload
verify_call KERNEL
ip netns exec "$ns" nft list ruleset > "$out/rules-after.txt"
diff -u <(sed -E 's/counter packets [0-9]+ bytes [0-9]+/counter/g' "$out/rules-before.txt") \
    <(sed -E 's/counter packets [0-9]+ bytes [0-9]+/counter/g' "$out/rules-after.txt")
