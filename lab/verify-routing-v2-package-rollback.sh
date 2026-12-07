#!/usr/bin/env bash
# Exercise the exact Debian package transition in an offline disposable container.
set -euo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
umask 077
if (( $# != 6 || EUID != 0 )); then
    echo 'Usage: bash lab/verify-routing-v2-package-rollback.sh BASE_DEB_DIR CANDIDATE_DEB_DIR LEGACY_CFG RETRY_CFG APPROVED_SHA256_LIST NEW_EVIDENCE_DIR' >&2
    exit 2
fi
[[ -f /.dockerenv && $(ps -p 1 -o comm=) != systemd &&
   $(ip -o link show | wc -l) == 1 && -z $(ip route show default) && -z $(ip -6 route show default) ]]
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
unset LUMINOR_PATCHED_MODULE_DIR LUMINOR_MODULES_MANIFEST
active=/etc/luminor/sbc/opensips.cfg
validator=/usr/lib/luminor/sbc/opensips-runtime.sh
manifest=/usr/lib/luminor/sbc/retry-caller-id-v1.sha256
packages=(luminor-sbc-config luminor-sbc-opensips-modules luminor-sbc-rtpengine)
for package in "${packages[@]}"; do
    [[ $(dpkg-query -W -f='${db:Status-Abbrev}' "$package" 2>/dev/null || true) != 'ii ' ]]
done
[[ ! -e $active ]]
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

apt_local=(apt-get -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=- --no-remove --no-install-recommends)
"${apt_local[@]}" -y install "${base_debs[@]}" > "$out/base-install.log" 2>&1
require_installed "$base_version" > "$out/base-versions.txt"
install -Dm0644 "$legacy" "$active"
"$validator" --check "$active" > "$out/base-validate.log" 2>&1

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
printf 'PASS: %s to %s and back, exact APT dependencies, active configuration preserved\n' "$base_version" "$trial_version"
