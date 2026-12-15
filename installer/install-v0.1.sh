#!/usr/bin/env bash
# Install the complete SBC on a fresh Debian 13 amd64 systemd host.
set -euo pipefail
umask 077
export LC_ALL=C DEBIAN_FRONTEND=noninteractive

die() { printf 'FAIL %s\n' "$*" >&2; exit 1; }
usage() {
    printf '%s\n' 'Usage: install-v0.1.sh --release-dir DIR --manifest-sha256 HEX' \
        '       --profile FILE --media FILE --private-ip IPv4 --node NAME' \
        '       [--sip-ladder-trunk NAME] [--observability-storage MOUNT] [--offline] [--validate-input]'
}

bundle='' digest='' profile='' media='' private_ip='' node='' observability_storage=''
offline=0 validate_only=0
trunks=()
while (($#)); do
    case $1 in
        --help|-h) usage; exit 0 ;;
        --offline) offline=1; shift ;;
        --validate-input) validate_only=1; shift ;;
        --release-dir|--manifest-sha256|--profile|--media|--private-ip|--node|--sip-ladder-trunk|--observability-storage)
            (($# >= 2)) || die "missing value for $1"
            case $1 in
                --release-dir) bundle=$2 ;; --manifest-sha256) digest=$2 ;;
                --profile) profile=$2 ;; --media) media=$2 ;; --private-ip) private_ip=$2 ;;
                --node) node=$2 ;; --sip-ladder-trunk) trunks+=(--sip-ladder-trunk "$2") ;;
                --observability-storage) observability_storage=$2 ;;
            esac
            shift 2 ;;
        *) usage >&2; die "unknown argument: $1" ;;
    esac
done
((EUID == 0)) || die 'run the installer as root'
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 && $(dpkg --print-architecture) == amd64 ]] ||
    die 'Debian 13 amd64 is required'
[[ -d $bundle && -f $profile && -f $media && $digest =~ ^[a-fA-F0-9]{64}$ &&
   $private_ip =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ && $node =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$ ]] || die 'invalid or missing input'
if [[ $observability_storage ]]; then
    [[ $observability_storage =~ ^/([A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+$ ]] || die 'invalid observability mount path'
    [[ -d $observability_storage && $(realpath -e -- "$observability_storage") == "$observability_storage" ]] ||
        die 'observability storage must be a canonical directory'
    mountpoint -q -- "$observability_storage" || die 'observability journals require a dedicated mount'
    storage_device=$(stat -c %d -- "$observability_storage")
    [[ $storage_device != "$(stat -c %d /)" && $storage_device != "$(stat -c %d /var/lib)" ]] ||
        die 'observability journals must use a filesystem separate from /var/lib'
    mode=$(stat -c %a -- "$observability_storage")
    [[ $(stat -c %u -- "$observability_storage") == 0 ]] && (( (8#$mode & 0022) == 0 )) ||
        die 'observability mount must be owned and writable only by root'
    ((${#trunks[@]} == 0)) || die 'declare SIP Ladder trunks inside the observability profile'
fi
bundle=$(realpath -e -- "$bundle")
installer=$(cd -- "$(dirname -- "$0")" && pwd -P)
helper=$installer/../lab/install-alpha-console.sh
[[ -f $helper && -f $installer/install.sh && -f $installer/install-telemetry.sh ]] || die 'installer helpers are missing'
exec 9>/run/lock/luminor-sbc-unified.lock
flock -n 9 || die 'another unified installation is in progress'
work=$(mktemp -d /run/luminor-unified.XXXXXXXX)
policy=/usr/sbin/policy-rc.d
saved_policy=''
policy_active=0
restore_policy() {
    if ((policy_active)); then
        if [[ $saved_policy ]]; then mv -Tf -- "$saved_policy" "$policy"; else rm -f -- "$policy"; fi
        policy_active=0
    fi
}
cleanup() { restore_policy; rm -rf -- "$work"; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

copy_regular() {
    [[ -f $1 && ! -L $1 ]] || die "release contains a missing or nonregular file: $(basename -- "$1")"
    install -m 0600 -- "$1" "$2"
}
contains_only() {
    local manifest=$1; shift
    diff -q <(printf '%s\n' "$@" | LC_ALL=C sort) <(cut -c67- "$manifest" | LC_ALL=C sort) >/dev/null ||
        die "unexpected manifest inventory: $(basename -- "$manifest")"
}
mkdir "$work/packages" "$work/alpha" "$work/config"
copy_regular "$bundle/SHA256SUMS" "$work/SHA256SUMS"
printf '%s  %s\n' "${digest,,}" "$work/SHA256SUMS" | sha256sum --check --status || die 'release manifest digest mismatch'
toolkit_manifest=installer/diagnostics-packages.txt
release_helpers=(installer/install.sh installer/install-telemetry.sh installer/preflight.sh lab/install-alpha-console.sh)
toolkit=0
if grep -Fxq "$toolkit_manifest" <(cut -c67- "$work/SHA256SUMS"); then
    toolkit=1
    release_helpers+=("$toolkit_manifest")
fi
contains_only "$work/SHA256SUMS" alpha.tar.gz packages/SHA256SUMS "${release_helpers[@]}"
[[ ! -L $bundle/packages ]] || die 'release package directory is a symlink'
copy_regular "$bundle/alpha.tar.gz" "$work/alpha.tar.gz"
copy_regular "$bundle/packages/SHA256SUMS" "$work/packages/SHA256SUMS"
mkdir "$work/installer" "$work/lab"
for script in "${release_helpers[@]}"; do
    copy_regular "$bundle/$script" "$work/$script"
done
(cd "$work" && sha256sum --strict --check --quiet SHA256SUMS) || die 'release artifact digest mismatch'
deb_names=()
while IFS= read -r entry; do
    [[ $entry =~ ^[a-f0-9]{64}[[:space:]][[:space:]]([A-Za-z0-9][A-Za-z0-9._+%:~\-]*\.deb)$ ]] || die 'invalid package manifest entry'
    filename=${BASH_REMATCH[1]}
    copy_regular "$bundle/packages/$filename" "$work/packages/$filename"
    deb_names+=("$filename")
done <"$work/packages/SHA256SUMS"
(cd "$work/packages" && sha256sum --strict --check --quiet SHA256SUMS) || die 'package digest mismatch'
contains_only "$work/packages/SHA256SUMS" "${deb_names[@]}"

declare -A packages=()
for file in "$work/packages/"*.deb; do
    package=$(dpkg-deb -f "$file" Package)
    arch=$(dpkg-deb -f "$file" Architecture)
    [[ $package =~ ^[a-z0-9][a-z0-9+.-]+$ && ! ${packages[$package]+seen} && ( $arch == all || $arch == amd64 ) ]] ||
        die 'invalid, duplicated or incompatible Debian package'
    packages[$package]=$file
done
required=(opensips opensips-auth-modules luminor-sbc-config luminor-sbc-opensips-modules luminor-sbc-rtpengine luminor-sbc-cdr-spool luminor-sbc-sip-trace)
diagnostics=(htop sngrep)
declare -A diagnostic_binaries=()
if ((toolkit)); then
    diagnostics=()
    while IFS= read -r entry; do
        [[ $entry =~ ^([a-z0-9][a-z0-9+.-]+)\ ([a-zA-Z0-9][a-zA-Z0-9+._-]+)$ ]] || die 'invalid diagnostic catalog entry'
        package=${BASH_REMATCH[1]}
        [[ ! ${diagnostic_binaries[$package]+seen} && ${packages[$package]+seen} ]] || die "missing or duplicate diagnostic package $package"
        diagnostic_binaries[$package]=${BASH_REMATCH[2]}
        diagnostics+=("$package")
    done <"$work/$toolkit_manifest"
    ((${#diagnostics[@]} == 22)) || die 'unexpected diagnostic catalog inventory'
    for package in htop sngrep iproute2 curl openssl mtr-tiny sysstat tshark tcpdump; do
        [[ ${diagnostic_binaries[$package]+seen} ]] || die "diagnostic catalog lacks $package"
    done
fi
for package in "${required[@]}"; do [[ ${packages[$package]+seen} ]] || die "release lacks $package"; done
bundled_diagnostics=0
for package in "${diagnostics[@]}"; do
    if [[ ${packages[$package]+seen} ]]; then
        file=${packages[$package]}
        arch=$(dpkg-deb -f "$file" Architecture)
        [[ ${file##*/} == "${package}_"*_"${arch}.deb" && ( $arch == amd64 || $toolkit == 1 ) ]] || die "invalid diagnostic package $package"
        bundled_diagnostics=$((bundled_diagnostics + 1))
    fi
done
((bundled_diagnostics == 0 || bundled_diagnostics == ${#diagnostics[@]})) || die 'release must include both diagnostic packages'
((${#packages[@]} == ${#required[@]} + bundled_diagnostics)) || die 'unexpected Debian package inventory'
opensips_version=$(dpkg-deb -f "${packages[opensips]}" Version)
[[ $opensips_version == "$(dpkg-deb -f "${packages[opensips-auth-modules]}" Version)" ]] || die 'OpenSIPS modules version mismatch'
dpkg --compare-versions "$opensips_version" ge 3.6 && dpkg --compare-versions "$opensips_version" lt '3.7~' || die 'OpenSIPS 3.6 LTS is required'
rtpengine_dep=$(dpkg-deb -f "${packages[luminor-sbc-rtpengine]}" Depends)
rtpengine_pin_pattern='(^|,)[[:space:]]*rtpengine-daemon[[:space:]]*\(=[[:space:]]*([0-9A-Za-z.+:~_-]+)\)([[:space:]]*,|$)'
[[ $rtpengine_dep =~ $rtpengine_pin_pattern ]] || die 'RTPengine must pin its Debian daemon version'
rtpengine_version=${BASH_REMATCH[2]}
dpkg --validate-version "$rtpengine_version" || die 'invalid RTPengine daemon version'

if ((validate_only)); then printf 'Release artifacts verified\n'; exit 0; fi
[[ $(cat /proc/1/comm) == systemd ]] || die 'systemd must be PID 1'
for path in /etc/luminor/sbc /opt/luminor/sbc/alpha /etc/postgresql/17/main \
    /opt/luminor/sbc/bin/luminorctl /opt/luminor/sbc/bin/luminor-config-deploy \
    /etc/systemd/system/luminor-sbc-deploy.service /etc/systemd/system/luminor-sbc-deploy-recover@.service; do
    [[ ! -e $path && ! -L $path ]] || die "existing installation at $path; use the upgrade or restore workflow"
done
for package in "${required[@]}" rtpengine-daemon postgresql-17; do
    state=$(dpkg-query -W -f='${db:Status-Abbrev}' "$package" 2>/dev/null || true)
    [[ $state != 'ii ' ]] || die "existing package $package; this installer requires a fresh system"
done
install -m 0600 -- "$profile" "$work/profile.json"
install -m 0600 -- "$media" "$work/config/rtpengine.conf"

apt_options=(--yes --no-install-recommends)
dependencies=(postgresql-17 postgresql-client-17 python3 util-linux "rtpengine-daemon=$rtpengine_version")
if ((!toolkit)); then dependencies+=(iproute2 curl openssl); fi
local_packages=()
for package in "${required[@]}"; do local_packages+=("${packages[$package]}"); done
if ((bundled_diagnostics == 0)); then
    # Existing seven-package bundles resolve the tools from the Debian APT cache or repositories.
    dependencies+=("${diagnostics[@]}")
else
    for package in "${diagnostics[@]}"; do
        installed=$(dpkg-query -W -f='${db:Status-Status}:${Version}' "$package" 2>/dev/null || true)
        bundled_version=$(dpkg-deb -f "${packages[$package]}" Version)
        if [[ $installed == installed:* ]] && dpkg --compare-versions "${installed#installed:}" ge "$bundled_version"; then
            continue
        fi
        local_packages+=("${packages[$package]}")
    done
fi
apt_runner=()
if ((offline)); then
    # Keep normal local-file handling in APT but prohibit network acquisition.
    apt_runner=(unshare --net)
    apt_options+=(-o Acquire::Retries=0)
fi
if ! command -v python3 >/dev/null; then
    "${apt_runner[@]}" apt-get install "${apt_options[@]}" python3
fi
python3 - "$work/alpha.tar.gz" <<'PY'
from pathlib import PurePosixPath
import sys
import tarfile

archive = sys.argv[1]
with tarfile.open(archive) as bundle:
    for member in bundle:
        path = PurePosixPath(member.name)
        assert (member.isfile() or member.isdir()) and not path.is_absolute() and '..' not in path.parts, 'invalid Alpha archive member'
PY
tar -xzf "$work/alpha.tar.gz" --no-same-owner --no-same-permissions -C "$work/alpha"
(cd "$work/alpha" && sha256sum --strict --check --quiet SHA256SUMS) || die 'administrative artifact digest mismatch'
release=$(cat "$work/alpha/COMMIT")
[[ $release =~ ^[a-f0-9]{40}$ ]] || die 'invalid Alpha revision'
declared=$(python3 - "$work/profile.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as source:
    profile = json.load(source)
print(int(isinstance(profile, dict) and "observability" in profile))
PY
)
seed=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
compile=(python3 -B "$work/alpha/opensips/compile-trunks.py" "$work/profile.json" --out "$work/config/opensips.cfg")
if ((declared)); then
    [[ $observability_storage ]] || die 'declared observability requires --observability-storage'
    LUMINOR_OBSERVABILITY_NODE="$node" LUMINOR_OBSERVABILITY_GENERATION="$seed" \
        LUMINOR_OBSERVABILITY_CDR_SOCKET=/run/luminor-sbc-evi/events.sock \
        LUMINOR_OBSERVABILITY_CDR_JOURNAL="$observability_storage/cdr/events.log" \
        LUMINOR_OBSERVABILITY_ROUTING_JOURNAL="$observability_storage/routing/events.log" "${compile[@]}"
else
    [[ ! $observability_storage ]] || die '--observability-storage requires a declared observability profile'
    "${compile[@]}" --cdr-node "$node" --cdr-generation "$seed" \
        --cdr-socket /run/luminor-sbc-evi/events.sock "${trunks[@]}"
fi

if [[ -e $policy || -L $policy ]]; then
    saved_policy=$(mktemp /usr/sbin/.luminor-policy.XXXXXXXX)
    mv -Tf -- "$policy" "$saved_policy"
fi
policy_active=1
printf '#!/bin/sh\nexit 101\n' >"$policy"
chmod 0755 "$policy"
capture_binary_permissions() {
    python3 - "$@" <<'PY'
import errno
import os
import stat
import sys

for path in sys.argv[1:]:
    if not os.path.lexists(path):
        continue
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_gid or info.st_mode & (stat.S_ISUID | stat.S_ISGID):
        raise SystemExit(f"unsafe capture executable: {path}")
    try:
        os.getxattr(path, "security.capability", follow_symlinks=False)
    except OSError as error:
        if error.errno != errno.ENODATA:
            raise
    else:
        raise SystemExit(f"unexpected capabilities on capture executable: {path}")
PY
}
if ((toolkit)); then
    dumpcap=/usr/bin/dumpcap
    mtr_packet=/usr/bin/mtr-packet
    capture_programs=("$dumpcap" /usr/bin/tcpdump /usr/bin/tshark /usr/bin/sngrep /usr/bin/ngrep /usr/sbin/iftop)
    for path in "$dumpcap" "$mtr_packet"; do
        [[ $(dpkg-divert --truename "$path") == "$path" ]] || die "unexpected diversion for $path"
    done
    capture_binary_permissions "${capture_programs[@]}"
    if dpkg-statoverride --list "$dumpcap" >/dev/null; then die 'existing dumpcap mode override requires review'; fi
    [[ ! -L $mtr_packet && ( ! -e $mtr_packet || -f $mtr_packet ) ]] || die 'unexpected mtr-packet executable type'
    mtr_override=$(dpkg-statoverride --list "$mtr_packet" || true)
    if [[ -n $mtr_override && $mtr_override != "root root 750 $mtr_packet" && $mtr_override != "root root 0750 $mtr_packet" ]]; then
        die 'existing mtr-packet mode override requires review'
    fi
    sysstat_units=(sysstat.service sysstat-collect.timer sysstat-rotate.timer sysstat-summary.timer)
    for unit in "${sysstat_units[@]}"; do
        if systemctl is-active --quiet "$unit" || systemctl is-enabled --quiet "$unit"; then
            die "pre-existing enabled monitoring service: $unit"
        fi
    done
    if [[ -e /etc/default/sysstat ]]; then
        setting=$(grep -E '^[[:space:]]*ENABLED=' /etc/default/sysstat || true)
        [[ $setting == ENABLED=false || $setting == 'ENABLED="false"' ]] || die 'existing sysstat configuration must disable background collection'
    fi
    if [[ -z $mtr_override ]]; then
        # Restrict the helper before mtr-tiny's maintainer script grants CAP_NET_RAW or sets setuid.
        dpkg-statoverride --update --add root root 0750 "$mtr_packet"
    fi
    if [[ -e $mtr_packet && ! $(stat -c '%u:%g:%a' "$mtr_packet") =~ ^0:0:4?750$ ]]; then
        die 'existing mtr-packet permissions require review'
    fi
    # Masks keep vendor presets and postinst scripts from enabling background collection.
    systemctl mask "${sysstat_units[@]}"
    printf '%s\n' 'sysstat sysstat/enable boolean false' 'sysstat sysstat/remove_files boolean false' \
        'wireshark-common wireshark-common/install-setuid boolean false' | debconf-set-selections
fi
"${apt_runner[@]}" apt-get install "${apt_options[@]}" "${local_packages[@]}" "${dependencies[@]}"
apt-mark manual "${diagnostics[@]}"
if ((toolkit)); then
    capture_binary_permissions "${capture_programs[@]}"
    [[ ! -L $mtr_packet && $(stat -c '%u:%g:%a' "$mtr_packet") =~ ^0:0:4?750$ ]] || die 'mtr-packet is not restricted to root'
    for package in "${diagnostics[@]}"; do
        command -v "${diagnostic_binaries[$package]}" >/dev/null || die "missing command for $package"
    done
fi
systemctl disable opensips.service rtpengine-daemon.service
restore_policy
[[ -z $(dpkg --audit) ]] || die 'Debian packages are not fully configured'

python3 - "$work/config/rtpengine.conf" "$private_ip" <<'PY'
import configparser
import ipaddress
import subprocess
import sys

media, private = sys.argv[1:]
settings = configparser.ConfigParser(interpolation=None)
with open(media, encoding='utf-8') as stream:
    settings.read_file(stream)
assert settings['rtpengine']['interface'] == private, 'media interface does not match --private-ip'
assert settings['rtpengine']['listen-ng'] == '127.0.0.1:2223', 'NG must use the local control socket'
addresses = __import__('json').loads(subprocess.check_output(['ip', '-j', '-4', 'address', 'show']))
assert any(item['local'] == str(ipaddress.IPv4Address(private)) for link in addresses for item in link.get('addr_info', [])), 'private IP must already be configured'
PY
listeners=$(python3 - "$work/config/opensips.cfg" "$private_ip" <<'PY'
import re
import sys
from pathlib import Path

lines = Path(sys.argv[1]).read_text().splitlines()
bindings = []
for line in lines:
    match = re.match(r'^socket=(?:udp|tcp|tls):(.+?:[0-9]+)(?:\s|$)', line)
    if match:
        bindings.append(match[1])
assert any(item.rsplit(':', 1)[0] == sys.argv[2] for item in bindings), 'no SIP socket uses --private-ip'
print(','.join(dict.fromkeys(bindings)))
PY
)
framed_cdr=0
if grep -Fqx '# luminor-requires: cdr-journal-frame-v2' -- "$work/config/opensips.cfg"; then
    framed_cdr=1
    /usr/lib/luminor/sbc/opensips-runtime.sh --check "$work/config/opensips.cfg"
else
    install -d -m 0750 "$work/opensips"
    /usr/lib/luminor/sbc/opensips-runtime.sh --prepare "$work/config/opensips.cfg" "$work/opensips/opensips.cfg"
    /usr/sbin/opensips -C -f "$work/opensips/opensips.cfg"
fi
if [[ ! -d /etc/postgresql/17/main ]]; then pg_createcluster 17 main; fi
bash "$work/lab/install-alpha-console.sh" "$release" "$work/alpha"
ladder=0
if ((declared || ${#trunks[@]})); then ladder=1; fi
telemetry=("$node" "$listeners" "$ladder")
if ((declared)); then telemetry+=("$observability_storage" "$seed"); fi
bash "$work/installer/install-telemetry.sh" "${telemetry[@]}"
install -m 0644 -- "$work/config/opensips.cfg" "$work/config/rtpengine.conf" /etc/luminor/sbc/
config_package=${packages[luminor-sbc-config]}
config_hash=$(sha256sum "$config_package" | cut -d ' ' -f1)
bash "$work/installer/install.sh" --package "$config_package" --sha256 "$config_hash" \
    --config-dir "$work/config" --private-ip "$private_ip" --non-interactive --start
systemctl enable luminor-sbc-signaling.service
units=(luminor-sbc-signaling luminor-sbc-media luminor-sbc-api luminor-sbc-agent luminor-sbc-cdr-spool postgresql@17-main)
if ((ladder)); then units+=(luminor-sbc-sip-trace); fi
installed_ready() {
    local unit
    for unit in "${units[@]}"; do systemctl is-active --quiet "$unit" || return 1; done
    if ((framed_cdr)); then
        grep -Fqx "    subscribe_event(\"E_LUMINOR_CDR_JOURNAL\", \"flatstore:$observability_storage/cdr/events.log\");" \
            /run/luminor-sbc-signaling/opensips.cfg &&
            /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-journal-v2 "$observability_storage/cdr/events.log" || return 1
    fi
    curl --max-time 1 -fs -o /dev/null http://127.0.0.1:8080/
}
for _ in {1..50}; do
    if installed_ready; then break; fi
    sleep .2
done
if ! installed_ready; then
    systemctl show -p Id -p ActiveState -p SubState "${units[@]}" >&2
    die 'installed services did not become ready'
fi
cli_directory=/opt/luminor/sbc/bin
if [[ -f $work/alpha/bin/luminorctl ]]; then
    install -d -m 0755 -- "$cli_directory"
    ln -sT -- ../alpha/current/bin/luminorctl "$cli_directory/luminorctl"
    "$cli_directory/luminorctl" version
fi
if [[ -f $work/alpha/frontend.env ]]; then
    # The operator provisions the restricted database credential and matching agent.env.
    ln -sT -- ../alpha/current/bin/luminor-config-deploy "$cli_directory/luminor-config-deploy"
    for unit in luminor-sbc-deploy.service luminor-sbc-deploy-recover@.service; do
        install -m 0644 -- "$work/alpha/units/$unit" "/etc/systemd/system/$unit"
    done
    systemctl daemon-reload
    systemd-analyze verify luminor-sbc-deploy.service luminor-sbc-deploy-recover@1.service
fi
printf 'Luminor SBC v0.1.0 installed (%s). Console: http://127.0.0.1:8080/\n' "$release"
