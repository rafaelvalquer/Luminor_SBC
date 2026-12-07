#!/usr/bin/env bash
# Exercise the exact Debian package transition in an offline disposable container.
set -euo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
umask 077
if (( ( $# != 6 && $# != 7 ) || EUID != 0 )); then
    echo 'Usage: bash lab/verify-routing-v2-package-rollback.sh BASE_DEB_DIR CANDIDATE_DEB_DIR LEGACY_CFG RETRY_CFG APPROVED_SHA256_LIST NEW_EVIDENCE_DIR [RETRY_DECISION_JSON]' >&2
    exit 2
fi
decision=
if (( $# == 7 )); then
    [[ $(ps -p 1 -o comm=) == systemd && $(cat /run/systemd/container) == systemd-nspawn ]]
    decision=$(realpath -e -- "$7")
else
    [[ -f /.dockerenv && $(ps -p 1 -o comm=) != systemd ]]
fi
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) && -z $(ip -6 route show default) ]]
ip -o link show dev lo >/dev/null
policy=0
/usr/sbin/policy-rc.d luminor-sbc-signaling start || policy=$?
[[ $policy == 101 ]]
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $(dpkg --print-architecture) == amd64 && $(dpkg-query -W -f='${Version}' opensips) == 3.6.10-1 ]]
[[ $(dpkg-query -W -f='${Version}' rtpengine-daemon) == 12.5.1.31-1 ]]
legacy=$(realpath -e -- "$3")
retry=$(realpath -e -- "$4")
approved=$(realpath -e -- "$5")
out=$(realpath -m -- "$6")
grep -Fxq '# luminor-requires: retry-caller-id-v1' "$retry"
if [[ $decision ]]; then
    python3 - "$retry" "$decision" <<'PY'
from hashlib import sha256
import json
from pathlib import Path
import sys

artifact, decision = map(Path, sys.argv[1:])
if sha256(artifact.read_bytes()).hexdigest() != json.loads(decision.read_text())["artifact_sha256"]:
    raise SystemExit("The simulator decision must identify the exact retry artifact")
PY
fi
unset LUMINOR_PATCHED_MODULE_DIR LUMINOR_MODULES_MANIFEST
active=/etc/luminor/sbc/opensips.cfg
active_media=/etc/luminor/sbc/rtpengine.conf
validator=/usr/lib/luminor/sbc/opensips-runtime.sh
manifest=/usr/lib/luminor/sbc/retry-caller-id-v1.sha256
lab=$(cd -- "$(dirname -- "$0")" && pwd -P)
packages=(luminor-sbc-config luminor-sbc-opensips-modules luminor-sbc-rtpengine)
for package in "${packages[@]}"; do
    [[ $(dpkg-query -W -f='${db:Status-Abbrev}' "$package" 2>/dev/null || true) != 'ii ' ]]
done
[[ ! -e $active && ! -e $active_media ]]
mkdir -- "$out"

read_packages() {
    local directory=$1 package file version expected=
    for package in "${packages[@]}"; do
        local -a matches=("$directory"/"${package}_"*.deb)
        [[ ${#matches[@]} == 1 && -f ${matches[0]} ]] || return 1
        file=${matches[0]}
        [[ $(dpkg-deb -f "$file" Package) == "$package" ]] || return 1
        version=$(dpkg-deb -f "$file" Version) || return 1
        [[ -z $expected || $version == "$expected" ]] || return 1
        expected=$version
        realpath -- "$file"
    done
}

baseline=$(read_packages "$1")
candidate=$(read_packages "$2")
mapfile -t base_debs <<< "$baseline"
mapfile -t trial_debs <<< "$candidate"
base_version=$(dpkg-deb -f "${base_debs[0]}" Version)
trial_version=$(dpkg-deb -f "${trial_debs[0]}" Version)
dpkg --compare-versions "$trial_version" gt "$base_version"
sha256sum -- "${base_debs[@]}" "${trial_debs[@]}" > "$out/input-packages.sha256"
if ! cmp -s -- "$approved" <(cut -d ' ' -f 1 "$out/input-packages.sha256"); then
    echo 'The supplied packages do not match the six approved SHA-256 hashes' >&2
    exit 1
fi

require_installed() {
    local version=$1
    for package in "${packages[@]}"; do
        [[ $(dpkg-query -W -f='${db:Status-Abbrev}${Version}' "$package") == "ii $version" ]] || return 1
    done
    [[ -z $(dpkg --audit) ]]
    dpkg-query -W "${packages[@]}"
    (
        cd /usr/lib/luminor/sbc/rtpengine
        sha256sum --check --strict SHA256SUMS
        ./rtpengine --version
    )
}

ns=luminor-package-transaction
units=(luminor-sbc-signaling.service luminor-sbc-media.service)
isolation_dropins=()
cleanup_live() {
    local status=$?
    systemctl stop "${units[@]}" || status=1
    if (( ${#isolation_dropins[@]} )); then
        rm -f -- "${isolation_dropins[@]}" || status=1
        systemctl daemon-reload || status=1
    fi
    ip netns del "$ns" || status=1
    exit "$status"
}

prepare_live() {
    ip netns add "$ns"
    trap cleanup_live EXIT
    local -a enter=(nsenter "--net=/run/netns/$ns" --)
    "${enter[@]}" ip link set lo up
    local address unit dropin
    for address in 192.168.56.10 192.168.56.20 192.168.56.30 192.168.56.31 192.168.56.32; do
        "${enter[@]}" ip addr add "$address/32" dev lo
    done
    for unit in "${units[@]}"; do
        dropin=/run/systemd/system/$unit.d/90-luminor-package-transaction.conf
        install -d -m 0755 "$(dirname -- "$dropin")"
        [[ ! -e $dropin && ! -L $dropin ]]
        isolation_dropins+=("$dropin")
        printf '[Service]\nNetworkNamespacePath=/run/netns/%s\n' "$ns" > "$dropin"
    done
    python3 "$lab/render-p0.py" --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 --out "$out/topology"
    install -m 0644 "$out/topology/rtpengine.conf" "$active_media"
}

verify_opensips_mappings() {
    local pid=$1 name module inode
    [[ $(readlink -f "/proc/$pid/exe") == /usr/sbin/opensips ]]
    for name in tm b2b_entities b2b_logic rtp_relay rtpengine; do
        module=/usr/lib/luminor/sbc/opensips/modules/$name.so
        inode=$(stat -Lc %i "$module")
        awk -v inode="$inode" -v module="$module" '
            ("i" $5) == ("i" inode) && $6 == module { found = 1 }
            END { exit !found }
        ' "/proc/$pid/maps" || return 1
    done
}

live_call() {
    local stage=$1 unit pid
    local -a enter=(nsenter "--net=/run/netns/$ns" --)
    systemctl daemon-reload
    for unit in "${units[@]}"; do
        [[ $(systemctl show "$unit" -p NetworkNamespacePath --value) == /run/netns/$ns ]]
    done
    systemctl start "${units[0]}"
    for unit in "${units[@]}"; do
        pid=$(systemctl show "$unit" -p MainPID --value)
        [[ $pid != 0 && $(stat -Lc %i "/proc/$pid/ns/net") == "$(stat -Lc %i "/run/netns/$ns")" ]]
        if [[ $unit == "${units[1]}" ]]; then
            [[ $(readlink -f "/proc/$pid/exe") == /usr/lib/luminor/sbc/rtpengine/rtpengine ]]
        else
            verify_opensips_mappings "$pid"
        fi
        printf '%s %s\n' "$unit" "$pid"
    done > "$out/$stage-pids.txt"
    if [[ $stage == candidate ]]; then
        "${enter[@]}" python3 "$lab/sipp/verify-published-retry.py" "$out/$stage" 7000 "$decision"
    else
        "${enter[@]}" bash "$lab/sipp/verify-published-call.sh" "$out/$stage" 192.168.56.20 7000 192.168.56.30
        "${enter[@]}" python3 "$lab/rtpengine_ng.py" list > "$out/$stage/after.json"
        python3 -c 'import json, sys; assert json.load(sys.stdin)["calls"] == []' < "$out/$stage/after.json"
    fi
    systemctl stop "${units[@]}"
}

apt_local=(apt-get -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=- --no-remove --no-install-recommends)
"${apt_local[@]}" -y install "${base_debs[@]}" > "$out/base-install.log" 2>&1
require_installed "$base_version" > "$out/base-versions.txt"
install -Dm0644 "$legacy" "$active"
"$validator" --check "$active" > "$out/base-validate.log" 2>&1
if [[ $decision ]]; then
    prepare_live
    live_call base > "$out/base-call.log" 2>&1
fi

if "${apt_local[@]}" --simulate install "${trial_debs[0]}" "${base_debs[@]:1}" \
    > "$out/mixed-refusal.log" 2>&1; then
    echo 'APT accepted a configuration package with the wrong engine versions' >&2
    exit 1
fi
grep -Fq "luminor-sbc-opensips-modules (= $trial_version)" "$out/mixed-refusal.log"
cmp -- "$legacy" "$active"

"${apt_local[@]}" -y install "${trial_debs[@]}" > "$out/candidate-install.log" 2>&1
require_installed "$trial_version" > "$out/candidate-versions.txt"
[[ -r $manifest ]]
cmp -- "$legacy" "$active"
"$validator" --prepare "$retry" "$out/candidate-runtime.cfg" > "$out/candidate-validate.log" 2>&1
cmp -- "$retry" <(tail -n +3 "$out/candidate-runtime.cfg")
if [[ $decision ]]; then
    install -m 0644 "$retry" "$active"
    live_call candidate > "$out/candidate-call.log" 2>&1
    install -m 0644 "$legacy" "$active"
    live_call pre-rollback > "$out/pre-rollback-call.log" 2>&1
fi

# A release downgrade starts from a configuration already accepted by both versions.
"$validator" --check "$active" > "$out/pre-rollback-validate.log" 2>&1
"${apt_local[@]}" --allow-downgrades -y install \
    "${base_debs[@]}" > "$out/rollback-install.log" 2>&1
require_installed "$base_version" > "$out/rollback-versions.txt"
[[ ! -e $manifest ]]
cmp -- "$legacy" "$active"
"$validator" --check "$active" > "$out/rollback-validate.log" 2>&1
status=0
"$validator" --prepare "$retry" "$active" > "$out/rollback-retry-refusal.log" 2>&1 || status=$?
[[ $status == 69 ]]
cmp -- "$legacy" "$active"
if [[ $decision ]]; then
    cmp -- "$out/topology/rtpengine.conf" "$active_media"
    live_call rollback > "$out/rollback-call.log" 2>&1
fi
printf 'PASS: %s to %s and back, exact APT dependencies, active configuration preserved\n' "$base_version" "$trial_version"
