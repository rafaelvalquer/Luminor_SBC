#!/usr/bin/env bash
# Qualify a config-only Debian upgrade without changing the validated binaries.
set -euo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
umask 077
[[ $# == 4 && $EUID == 0 && -f /.dockerenv ]]
[[ $(ps -p 1 -o comm=) != systemd && $(ip -o link show | wc -l) == 1 && -z $(ip route show default) ]]
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $(dpkg --print-architecture) == amd64 && $(dpkg-query -W -f='${Version}' opensips) == 3.6.10-1 ]]
policy=0
/usr/sbin/policy-rc.d luminor-sbc-signaling start || policy=$?
[[ $policy == 101 ]]

inputs=$(realpath -e -- "$1")
release=$(realpath -e -- "$2")
mixed=$(realpath -e -- "$3")
out=$(realpath -m -- "$4")
base=0.1.0-lab18.1
alternate=0.1.0-lab26
base_config="$inputs/luminor-sbc-config_${base}_all.deb"
base_modules="$inputs/luminor-sbc-opensips-modules_${base}_amd64.deb"
base_media="$inputs/luminor-sbc-rtpengine_${base}_amd64.deb"
alt_modules="$inputs/luminor-sbc-opensips-modules_${alternate}_amd64.deb"
active=/etc/luminor/sbc
runtime=/usr/lib/luminor/sbc/opensips-runtime.sh
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)

export LUMINOR_SBC_SIP_METRICS=0
for package in luminor-sbc-config luminor-sbc-opensips-modules luminor-sbc-rtpengine; do
    [[ $(dpkg-query -W -f='${db:Status-Abbrev}' "$package" 2>/dev/null || true) != 'ii ' ]]
done
[[ ! -e $active ]]
mkdir -- "$out"
cmp <(printf '%s\n' "${base_config##*/}" "${base_modules##*/}" "${base_media##*/}" "${alt_modules##*/}" | sort) \
    <(cut -c 67- "$inputs/ENGINE-INPUTS.sha256" | sort)
(cd "$inputs" && sha256sum --check --strict ENGINE-INPUTS.sha256) > "$out/engine-inputs.txt"
for config in "$release" "$mixed"; do
    [[ $(dpkg-deb -f "$config" Package) == luminor-sbc-config ]]
    sha256sum -- "$config"
done > "$out/config-inputs.sha256"
release_version=$(dpkg-deb -f "$release" Version)
mixed_version=$(dpkg-deb -f "$mixed" Version)
dpkg --compare-versions "$release_version" gt "$base"
dpkg --compare-versions "$mixed_version" gt "$release_version"

apt_local=(apt-get -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=- --no-remove --no-install-recommends)
install_debs() { "${apt_local[@]}" -qy install "$@"; }

check_versions() {
    local config_version=$1 modules_version=$2
    [[ $(dpkg-query -W -f='${db:Status-Abbrev}${Version}' luminor-sbc-config) == "ii $config_version" ]]
    [[ $(dpkg-query -W -f='${db:Status-Abbrev}${Version}' luminor-sbc-opensips-modules) == "ii $modules_version" ]]
    [[ $(dpkg-query -W -f='${db:Status-Abbrev}${Version}' luminor-sbc-rtpengine) == "ii $base" ]]
    [[ -z $(dpkg --audit) ]]
}

manifest() {
    sha256sum -- "$active/opensips.cfg" "$active/rtpengine.conf" \
        /usr/lib/luminor/sbc/opensips/modules/*.so /usr/lib/luminor/sbc/rtpengine/rtpengine
}

install_debs "$base_config" "$base_modules" "$base_media" > "$out/baseline-install.log" 2>&1
check_versions "$base" "$base"
python3 -B "$root/lab/render-p0.py" --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 \
    --out "$out/fixture" > "$out/fixture.log"
install -d -m 0755 "$active"
install -m 0644 "$out/fixture/"{opensips.cfg,rtpengine.conf} "$active/"
manifest > "$out/before.sha256"
"$runtime" --prepare "$active/opensips.cfg" "$out/baseline-runtime.cfg" > "$out/baseline-parser.log" 2>&1

if "${apt_local[@]}" -s install "$mixed" > "$out/reject-wrong-modules.log" 2>&1; then
    echo 'APT accepted the wrong installed engine package' >&2
    exit 1
fi

install_debs "$release" > "$out/config-upgrade.log" 2>&1
check_versions "$release_version" "$base"
manifest > "$out/after.sha256"
cmp "$out/before.sha256" "$out/after.sha256"
"$runtime" --prepare "$active/opensips.cfg" "$out/candidate-runtime.cfg" > "$out/candidate-parser.log" 2>&1
cmp "$out/baseline-runtime.cfg" "$out/candidate-runtime.cfg"

install_debs "$mixed" "$alt_modules" > "$out/mixed-upgrade.log" 2>&1
check_versions "$mixed_version" "$alternate"
"$runtime" --check "$active/opensips.cfg" > "$out/mixed-parser.log" 2>&1
sha256sum -- "$active/opensips.cfg" "$active/rtpengine.conf" > "$out/mixed-profiles.sha256"
cmp <(head -n 2 "$out/before.sha256") "$out/mixed-profiles.sha256"

install_debs --allow-downgrades "$base_config" "$base_modules" > "$out/downgrade.log" 2>&1
check_versions "$base" "$base"
manifest > "$out/restored.sha256"
cmp "$out/before.sha256" "$out/restored.sha256"

# Reinstall the config package through the product installer using the staged
# profile, while keeping both installed engine packages pinned as before.
dpkg --remove luminor-sbc-config > "$out/config-remove.log" 2>&1
install -d -m 0755 "$out/installer-bin"
cat > "$out/installer-bin/systemctl" <<'EOF'
#!/usr/bin/env bash
[[ $# == 1 && $1 == daemon-reload ]] || exit 1
printf '%s\n' "$1"
EOF
chmod 0755 "$out/installer-bin/systemctl"
for config in "$mixed" "$release"; do
    checksum=$(sha256sum < "$config")
    args=(--package "$config" --sha256 "${checksum%% *}" --config-dir "$out/fixture" --private-ip 192.168.56.20)
    if [[ $config == "$mixed" ]]; then
        if PATH="$out/installer-bin:$PATH" bash "$root/installer/install.sh" "${args[@]}" > "$out/installer-rejected.log" 2>&1; then
            echo 'Installer accepted a configuration package with the wrong OpenSIPS modules' >&2
            exit 1
        fi
        grep -F 'luminor-sbc-opensips-modules' "$out/installer-rejected.log"
    else
        PATH="$out/installer-bin:$PATH" bash "$root/installer/install.sh" "${args[@]}" > "$out/installer-accepted.log" 2>&1
    fi
done
grep -Fxq daemon-reload "$out/installer-accepted.log"
check_versions "$release_version" "$base"
manifest > "$out/reinstalled.sha256"
cmp "$out/before.sha256" "$out/reinstalled.sha256"
printf 'PASS: configuration-only APT upgrade, independent engine pins, rollback and installer\n'
