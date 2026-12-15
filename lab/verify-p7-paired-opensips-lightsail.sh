#!/usr/bin/env bash
# Run under the operator's exclusive Lightsail suite lock. Package extraction only.
set -Eeuo pipefail
export LC_ALL=C
umask 077

if (($# != 2 || EUID != 0)); then
    echo 'Usage under the Lightsail suite lock: verify-p7-paired-opensips-lightsail.sh INPUT_DIR NEW_EVIDENCE_DIR' >&2
    exit 2
fi
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $(dpkg --print-architecture) == amd64 && $(dpkg-query -W -f='${Version}' opensips) == 3.6.10-1 ]]
[[ $(ps -p 1 -o comm=) == systemd ]]

inputs=$(realpath -e -- "$1")
out=$(realpath -m -- "$2")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
lib=/usr/lib/luminor/sbc
runtime=$lib/opensips-runtime.sh
stock=/usr/sbin/opensips
candidate=$lib/opensips/opensips
module_dir=$lib/opensips/modules
[[ -d $lib && ! -L $lib ]]
mkdir -- "$out"
work=$(mktemp -d /var/lib/luminor-p7-pair.XXXXXXXX)
chmod 0755 "$work"
ns=${work##*/}
ns=${ns//./-}
fault=$ns-fault.service
media=$ns-media.service
units=("$ns-legacy.service" "$ns-paired.service" "$ns-rollback.service" "$fault" "$media")
production=(ssh.service luminor-sbc-alpha.target luminor-sbc-api.service luminor-sbc-agent.service
    postgresql@17-main.service luminor-sbc-signaling.service luminor-sbc-media.service)
netns_created=0

snapshot() {
    local phase=$1
    ip -o link show > "$out/$phase-links.txt"
    ip -o addr show | sed -E 's/(valid_lft|preferred_lft) [0-9]+sec/\1 <lifetime>/g' > "$out/$phase-addresses.txt"
    { ip -4 route show table all; ip -6 route show table all; } |
        sed -E 's/ expires [0-9]+sec//g' > "$out/$phase-routes.txt"
    { ip -4 route show default; ip -6 route show default; } |
        sed -E 's/ expires [0-9]+sec//g' > "$out/$phase-default-routes.txt"
    ss -H -lntu | awk '{ print $1, $2, $5, $6 }' | sort > "$out/$phase-listeners.txt"
    ip netns list | awk '{print $1}' | sort > "$out/$phase-netns.txt"
    systemctl show "${production[@]}" -p Id -p ActiveState -p SubState -p MainPID > "$out/$phase-production.txt"
    sha256sum /etc/luminor/sbc/{opensips.cfg,rtpengine.conf} "$stock" /var/lib/dpkg/status \
        > "$out/$phase-host-checksums.txt"
    curl --fail --silent --max-time 3 --output /dev/null --write-out '%{http_code}\n' \
        http://127.0.0.1:8080/ > "$out/$phase-alpha-http.txt"
    grep -Fxq '200' "$out/$phase-alpha-http.txt"
    if command -v nft >/dev/null; then
        nft -j list ruleset | python3 -c '
import json, sys
data = json.load(sys.stdin)

def stable(value, field=""):
    if isinstance(value, dict):
        volatile = {"expires"}
        if field == "counter":
            volatile.update(("packets", "bytes"))
        return {key: stable(item, key) for key, item in value.items() if key not in volatile}
    if isinstance(value, list):
        return [stable(item, field) for item in value]
    return value

json.dump(stable(data), sys.stdout, sort_keys=True, separators=(",", ":"))
' | sha256sum > "$out/$phase-firewall.sha256"
    elif command -v iptables-save >/dev/null; then
        iptables-save | sed '/^#/d' | sha256sum > "$out/$phase-firewall.sha256"
    else
        echo 'Firewall inventory tooling unavailable' > "$out/$phase-firewall.sha256"
    fi
}
cleanup() {
    local status=$? unit
    trap - EXIT
    local -a journal_units=()
    for unit in "${units[@]}"; do journal_units+=(-u "$unit"); done
    journalctl "${journal_units[@]}" --no-pager > "$out/transient-journal.log" || status=1
    for unit in "${units[@]}"; do
        systemctl stop "$unit" 2>/dev/null || true
        if systemctl is-active --quiet "$unit"; then status=1; fi
        systemctl reset-failed "$unit" 2>/dev/null || true
    done
    if ((netns_created)); then
        [[ -z $(ip netns pids "$ns") ]] || status=1
        ip netns del "$ns" || status=1
    fi
    [[ ! -e /run/netns/$ns ]] || status=1
    [[ $work =~ ^/var/lib/luminor-p7-pair\.[A-Za-z0-9]+$ ]] && rm -rf -- "$work" || status=1
    if [[ -f $out/before-alpha-http.txt ]]; then
        snapshot after || status=1
        for item in links addresses routes default-routes listeners netns production host-checksums alpha-http; do
            diff -u "$out/before-$item.txt" "$out/after-$item.txt" >> "$out/invariants.diff" || status=1
        done
        diff -u "$out/before-firewall.sha256" "$out/after-firewall.sha256" >> "$out/invariants.diff" || status=1
    else
        status=1
    fi
    if ((status == 0)); then printf '%s\n' 'P7 PAIRED OPENSIPS LIGHTSAIL PASS' | tee "$out/status.txt"; fi
    exit "$status"
}
trap cleanup EXIT
trap 'printf "FAIL: line %s\n" "$LINENO" >&2' ERR
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

snapshot before
scratch_mount=$(findmnt -n -o OPTIONS --target "$work")
printf '%s\n' "$scratch_mount" > "$out/scratch-mount-options.txt"
[[ ,$scratch_mount, != *,noexec,* ]]
(
    cd -- "$inputs"
    cmp <(printf '%s\n' legacy/config.deb legacy/modules.deb paired/config.deb paired/modules.deb rtpengine.deb | sort) \
        <(cut -c 67- SHA256SUMS | sort)
    sha256sum --check --strict SHA256SUMS
) > "$out/package-checksums.txt"
[[ $(dpkg-deb -f "$inputs/rtpengine.deb" Package) == luminor-sbc-rtpengine ]]
dpkg-deb -x "$inputs/rtpengine.deb" "$work/media"
media_version=$(dpkg-deb -f "$inputs/rtpengine.deb" Version)
for phase in legacy paired; do
    modules_package=$inputs/$phase/modules.deb
    config_package=$inputs/$phase/config.deb
    [[ $(dpkg-deb -f "$modules_package" Package) == luminor-sbc-opensips-modules &&
       $(dpkg-deb -f "$config_package" Package) == luminor-sbc-config ]]
    modules_version=$(dpkg-deb -f "$modules_package" Version)
    depends=$(dpkg-deb -f "$config_package" Depends)
    [[ $depends == *"luminor-sbc-opensips-modules (= $modules_version)"* &&
       $depends == *"luminor-sbc-rtpengine (= $media_version)"* ]]
    dpkg-deb -x "$modules_package" "$work/$phase"
    dpkg-deb -x "$config_package" "$work/$phase"
    (cd "$work/$phase$module_dir" && sha256sum --check --strict module-sha256.txt) > "$out/$phase-module-checksums.txt"
done
paired=$work/paired$lib
cmp "$paired/opensips/runtime-sha256.txt" "$paired/opensips-runtime-v1.sha256"
(cd "$paired/opensips" && sha256sum --check --strict runtime-sha256.txt) > "$out/paired-runtime-checksums.txt"
cp -a -- "$paired/." "$work/media$lib/"
# cp above adds the media launcher and modules while retaining the binary from the RTPengine package.
profile=$work/paired/usr/share/luminor/sbc/examples
ip netns add "$ns"
netns_created=1
ip -n "$ns" link set lo up
for address in 192.168.56.10 192.168.56.20 192.168.56.30; do ip -n "$ns" addr add "$address/32" dev lo; done
[[ $(ip -n "$ns" -o link show | wc -l) == 1 && -z $(ip -n "$ns" route show default) &&
   -z $(ip -n "$ns" -6 route show default) ]]
ip -n "$ns" addr show > "$out/isolated-addresses.txt"

isolation=(--property="NetworkNamespacePath=/run/netns/$ns" --property=DynamicUser=yes
    --property=NoNewPrivileges=yes --property=CapabilityBoundingSet=
    --property=ProtectSystem=strict --property=ProtectHome=yes --property=PrivateTmp=yes
    --property=PrivateDevices=yes '--property=RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK'
    --property=UMask=0077 --property=TimeoutStartSec=30s --property=TimeoutStopSec=15s)
systemd-run --quiet --unit="$media" --service-type=exec "${isolation[@]}" --collect \
    --property="BindReadOnlyPaths=$work/media$lib:$lib" --setenv=LUMINOR_MEDIA_MODE=USERSPACE \
    --property="ExecStartPost=/usr/bin/python3 -B $lib/rtpengine_ng.py --wait 15 ping" \
    /usr/bin/python3 -B "$lib/rtpengine-runtime.py" "$profile/rtpengine.conf" > "$out/media-start.log" 2>&1
media_pid=$(systemctl show "$media" -p MainPID --value)
[[ "/proc/$media_pid/exe" -ef "$work/media$lib/rtpengine/rtpengine" &&
   $(stat -Lc %i "/proc/$media_pid/ns/net") == "$(stat -Lc %i "/run/netns/$ns")" ]]

start_signaling() {
    local phase=$1 unit=$2 runtime_dir=$3 launch_config=/run/$3/opensips.cfg
    local -a command=("$stock" -F -f "$launch_config")
    if [[ $phase == paired ]]; then command=("$runtime" --start "$profile/opensips.cfg" "$launch_config"); fi
    systemd-run --quiet --unit="$unit" --service-type=exec "${isolation[@]}" \
        --property="BindReadOnlyPaths=$work/$phase$lib:$lib" --property="RuntimeDirectory=$runtime_dir" \
        --property=RuntimeDirectoryMode=0700 \
        --property="ExecStartPre=$runtime --prepare $profile/opensips.cfg $launch_config" \
        "${command[@]}"
}
prove() {
    local phase=$1 name=$2 expected=$stock physical=$stock pid= module inode
    local sip=$ns-$name.service
    if [[ $phase == paired ]]; then
        expected=$candidate
        physical=$work/$phase$candidate
    fi
    start_signaling "$phase" "$sip" "$ns-$name" > "$out/$name-start.log" 2>&1
    for _ in {1..60}; do
        pid=$(systemctl show "$sip" -p MainPID --value)
        if ((pid > 0)) && [[ "/proc/$pid/exe" -ef "$physical" ]] &&
            ip netns exec "$ns" ss -H -lun 'sport = :5060' | grep -q '192.168.56.20:5060'; then break; fi
        sleep .2
    done
    systemctl is-active --quiet "$sip"
    [[ "/proc/$pid/exe" -ef "$physical" &&
       $(stat -Lc %i "/proc/$pid/ns/net") == "$(stat -Lc %i "/run/netns/$ns")" &&
       $(stat -Lc %i "/proc/$pid/ns/mnt") != "$(stat -Lc %i /proc/1/ns/mnt)" &&
       "/proc/$pid/root$expected" -ef "$physical" ]]
    nsenter -t "$pid" -m -- readlink "/proc/$pid/exe" > "$out/$name-executable.txt"
    for module in tm b2b_entities b2b_logic rtp_relay rtpengine; do
        inode=$(stat -Lc %i "$work/$phase$module_dir/$module.so")
        nsenter -t "$pid" -m -- awk -v inode="$inode" -v path="$module_dir/$module.so" \
            '$5==inode && $NF==path {print; found=1} END {exit !found}' "/proc/$pid/maps" \
            > "$out/$name-$module-maps.txt"
    done
    ip netns exec "$ns" bash "$repo/lab/sipp/verify-published-call.sh" "$out/$name-call" 192.168.56.20 \
        > "$out/$name-sip.log" 2>&1
    ip netns exec "$ns" python3 -B "$repo/lab/rtpengine_ng.py" list |
        tee "$out/$name-ng.json" | python3 -c 'import json,sys; assert json.load(sys.stdin)["calls"] == []'
    systemctl stop "$sip"
    [[ ! -e /proc/$pid && -z $(ip netns exec "$ns" ss -H -lun 'sport = :5060') ]]
}

prove legacy legacy
mv -- "$work/paired$candidate" "$work/core.saved"
negative_status=0
start_signaling paired "$fault" "$ns-fault" > "$out/reject-start.log" 2>&1 || negative_status=$?
((negative_status > 0))
systemctl show "$fault" -p ExecStartPre --value > "$out/reject-preflight.txt"
grep -Fq 'status=69' "$out/reject-preflight.txt"
journalctl -u "$fault" --no-pager > "$out/reject-journal.txt"
grep -Fq 'requires the exact OpenSIPS core and modules' "$out/reject-journal.txt"
[[ -z $(ip netns exec "$ns" ss -H -lun 'sport = :5060') ]]
printf 'systemctl_start=%s\nexec_start_pre_status=69\n' "$negative_status" > "$out/reject-status.txt"
mv -- "$work/core.saved" "$work/paired$candidate"
prove paired paired
prove legacy rollback
