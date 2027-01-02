#!/usr/bin/env bash
# Install the complete SBC on a fresh Debian 13 amd64 systemd host.
set -euo pipefail
umask 077
export LC_ALL=C DEBIAN_FRONTEND=noninteractive

die() { printf 'FAIL %s\n' "$*" >&2; exit 1; }
usage() {
    printf '%s\n' 'Usage: install-v0.1.sh --release-dir DIR --manifest-sha256 HEX' \
        '       --profile FILE --media FILE --private-ip IPv4 --node NAME' \
        '       [--media-ip IPv4] [--sip-ladder-trunk NAME] [--observability-storage MOUNT] [--rtcp-w2-capture-id ID]' \
        '       [--rtcp-w2-deferred] [--rtcp-w2-standard-config FILE] [--offline] [--validate-input]' \
        '       [--registrant-config FILE [--registrant-expected-bindings FILE]]'
}

bundle='' digest='' profile='' media='' private_ip='' media_ip='' node='' observability_storage=''
offline=0 validate_only=0 w2_deferred=0 w2_capture_id='' w2_journal=''
standard_affinity=0 standard_media='' registrant_source='' registrant_expected_bindings=''
trunks=()
while (($#)); do
    case $1 in
        --help|-h) usage; exit 0 ;;
        --offline) offline=1; shift ;;
        --validate-input) validate_only=1; shift ;;
        --rtcp-w2-deferred) w2_deferred=1; shift ;;
        --release-dir|--manifest-sha256|--profile|--media|--private-ip|--media-ip|--node|--sip-ladder-trunk|--observability-storage|--rtcp-w2-capture-id|--rtcp-w2-standard-config|--registrant-config|--registrant-expected-bindings)
            (($# >= 2)) || die "missing value for $1"
            case $1 in
                --release-dir) bundle=$2 ;; --manifest-sha256) digest=$2 ;;
                --profile) profile=$2 ;; --media) media=$2 ;; --private-ip) private_ip=$2 ;;
                --media-ip) media_ip=$2 ;;
                --node) node=$2 ;; --sip-ladder-trunk) trunks+=(--sip-ladder-trunk "$2") ;;
                --observability-storage) observability_storage=$2 ;;
                --registrant-config)
                    [[ ! $registrant_source && $2 ]] || die 'specify one REGISTER input file'
                    registrant_source=$2
                    ;;
                --registrant-expected-bindings)
                    [[ ! $registrant_expected_bindings && $2 ]] || die 'specify one expected REGISTER endpoint contract'
                    registrant_expected_bindings=$2
                    ;;
                --rtcp-w2-standard-config)
                    ((standard_affinity == 0)) || die 'specify one Standard RTPengine configuration'
                    standard_affinity=1
                    standard_media=$2
                    ;;
                --rtcp-w2-capture-id)
                    [[ $2 =~ ^[1-9][0-9]{0,9}$ ]] && (( $2 <= 2147483647 )) ||
                        die 'RTCP W2 requires a positive signed 32-bit capture ID'
                    w2_capture_id=$2
                    ;;
            esac
            shift 2 ;;
        *) usage >&2; die "unknown argument: $1" ;;
    esac
done
((EUID == 0)) || die 'run the installer as root'
if [[ $registrant_expected_bindings ]]; then
    [[ $registrant_source && -f $registrant_expected_bindings && ! -L $registrant_expected_bindings &&
       $(stat -c '%u:%g:%a:%h' -- "$registrant_expected_bindings") == 0:0:600:1 ]] ||
        die 'REGISTER recovery requires its configuration and a protected endpoint contract'
fi
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 && $(dpkg --print-architecture) == amd64 ]] ||
    die 'Debian 13 amd64 is required'
[[ -d $bundle && -f $profile && -f $media && $digest =~ ^[a-fA-F0-9]{64}$ &&
   $private_ip =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ && $node =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$ ]] || die 'invalid or missing input'
media_ip=${media_ip:-$private_ip}
[[ $media_ip =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || die '--media-ip requires an IPv4 address'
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
    ((8#$mode & 0011)) || die 'observability mount must allow traversal by unprivileged services'
    ((${#trunks[@]} == 0)) || die 'declare SIP Ladder trunks inside the observability profile'
fi
if [[ $w2_capture_id ]]; then
    [[ $observability_storage ]] || die 'RTCP W2 requires --observability-storage'
    w2_journal=$observability_storage/rtcp-window/events.log
fi
if ((w2_deferred)) && [[ ! $w2_capture_id ]]; then die 'RTCP W2 deferred selection requires --rtcp-w2-capture-id'; fi
if ((standard_affinity)); then
    ((w2_deferred)) && [[ -f $standard_media && ! -L $standard_media ]] ||
        die 'Standard/W2 requires --rtcp-w2-deferred and a regular Standard configuration file'
fi
bundle=$(realpath -e -- "$bundle")
installer=$(cd -- "$(dirname -- "$0")" && pwd -P)
helper=$installer/../lab/install-alpha-console.sh
[[ -f $helper && -f $installer/install.sh && -f $installer/install-telemetry.sh ]] || die 'installer helpers are missing'
exec 9>/run/lock/luminor-sbc-unified.lock
flock -n 9 || die 'another unified installation is in progress'
work=$(mktemp -d /var/tmp/luminor-unified.XXXXXXXX)
policy=/usr/sbin/policy-rc.d
saved_policy=''
policy_active=0
registrant_activation=0
restore_policy() {
    if ((policy_active)); then
        if [[ $saved_policy ]]; then mv -Tf -- "$saved_policy" "$policy"; else rm -f -- "$policy"; fi
        policy_active=0
    fi
}
cleanup() {
    local result=$?
    if ((result != 0 && registrant_activation)); then
        systemctl stop luminor-sbc-signaling.service ||
            printf 'FAIL could not stop signaling after incomplete REGISTER installation\n' >&2
        printf 'REGISTER activation is incomplete. Inspect the systemd unit and the protected PostgreSQL store before starting signaling.\n' >&2
    fi
    restore_policy
    rm -rf -- "$work"
}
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
has_exact_dependency() {
    local file=$1 package=$2 version=$3 dependencies
    dependencies=$(dpkg-deb -f "$file" Depends | tr ',' '\n' |
        sed 's/^[[:space:]]*//;s/[[:space:]]*$//') || return 1
    [[ $(grep -Fxc -- "$package (= $version)" <<< "$dependencies") == 1 ]]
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
registrant_artifacts=(installer/registrant.py installer/registrant/standard-create.sql installer/registrant/registrant-create.sql)
registrant_bundle=0
registrant_artifact_count=0
for file in "${registrant_artifacts[@]}"; do
    if grep -Fxq "$file" <(cut -c67- "$work/SHA256SUMS"); then
        registrant_artifact_count=$((registrant_artifact_count + 1))
    fi
done
if ((registrant_artifact_count)); then
    ((registrant_artifact_count == ${#registrant_artifacts[@]})) || die 'incomplete REGISTER artifact set in the release manifest'
    [[ $(realpath -e -- "$bundle/installer/registrant") == "$bundle/installer/registrant" ]] ||
        die 'invalid REGISTER schema directory'
    registrant_bundle=1
    release_helpers+=("${registrant_artifacts[@]}")
fi
support_dir=installer/support-ssh
support_bundle=0
support_artifacts=(luminor-support-ssh pam_luminor_support.so luminor-support-sshd sshd_config.example authority.pem)
if grep -Fxq "$support_dir/SHA256SUMS" <(cut -c67- "$work/SHA256SUMS"); then
    [[ $(realpath -e -- "$bundle/$support_dir") == "$bundle/$support_dir" ]] ||
        die 'invalid support SSH artifact directory'
    support_bundle=1
    release_helpers+=("$support_dir/SHA256SUMS" "$support_dir/install-host.sh")
fi
contains_only "$work/SHA256SUMS" alpha.tar.gz packages/SHA256SUMS "${release_helpers[@]}"
[[ ! -L $bundle/packages ]] || die 'release package directory is a symlink'
copy_regular "$bundle/alpha.tar.gz" "$work/alpha.tar.gz"
copy_regular "$bundle/packages/SHA256SUMS" "$work/packages/SHA256SUMS"
mkdir "$work/installer" "$work/lab"
if ((registrant_bundle)); then mkdir "$work/installer/registrant"; fi
if ((support_bundle)); then mkdir "$work/$support_dir"; fi
for script in "${release_helpers[@]}"; do
    copy_regular "$bundle/$script" "$work/$script"
done
(cd "$work" && sha256sum --strict --check --quiet SHA256SUMS) || die 'release artifact digest mismatch'
if ((support_bundle)); then
    contains_only "$work/$support_dir/SHA256SUMS" "${support_artifacts[@]}"
    for file in "${support_artifacts[@]}"; do
        copy_regular "$bundle/$support_dir/$file" "$work/$support_dir/$file"
    done
    (cd "$work/$support_dir" && sha256sum --strict --check --quiet SHA256SUMS) ||
        die 'support SSH artifact digest mismatch'
    support_management=${LUMINOR_SUPPORT_SSH_MANAGEMENT_ADDRESS:-}
    support_source=${LUMINOR_SUPPORT_SSH_ALLOWED_SOURCE:-}
    [[ $support_management && $support_source ]] ||
        die 'support SSH requires LUMINOR_SUPPORT_SSH_MANAGEMENT_ADDRESS and LUMINOR_SUPPORT_SSH_ALLOWED_SOURCE'
    support_action=start
    if [[ $(dpkg-query -W -f='${db:Status-Status}' openssh-server 2>/dev/null || true) == installed ]]; then
        support_action=reload
    fi
    bash "$work/$support_dir/install-host.sh" check "$work/$support_dir" \
        "$support_management" "$support_source" "$support_action"
fi
declare -A package_filenames=()
while IFS= read -r entry; do
    [[ $entry =~ ^[a-f0-9]{64}[[:space:]][[:space:]]([A-Za-z0-9][A-Za-z0-9._+%:~\-]*\.deb)$ ]] || die 'invalid package manifest entry'
    filename=${BASH_REMATCH[1]}
    [[ ! ${package_filenames[$filename]+seen} ]] || die "duplicated package manifest entry: $filename"
    package_filenames[$filename]=1
    copy_regular "$bundle/packages/$filename" "$work/packages/$filename"
done <"$work/packages/SHA256SUMS"
(cd "$work/packages" && sha256sum --strict --check --quiet SHA256SUMS) || die 'package digest mismatch'

declare -A packages=()
for file in "$work/packages/"*.deb; do
    package=$(dpkg-deb -f "$file" Package)
    arch=$(dpkg-deb -f "$file" Architecture)
    [[ $package =~ ^[a-z0-9][a-z0-9+.-]+$ && ! ${packages[$package]+seen} && ( $arch == all || $arch == amd64 ) ]] ||
        die 'invalid, duplicated or incompatible Debian package'
    packages[$package]=$file
done
required=(opensips opensips-auth-modules luminor-sbc-config luminor-sbc-opensips-modules luminor-sbc-rtpengine luminor-sbc-cdr-spool luminor-sbc-sip-trace)
support_packages=()
if ((support_bundle)); then
    support_packages=(openssh-server openssh-client openssh-sftp-server libedit2 libfido2-1 libcbor0.10
        libwrap0 libwtmpdb0 lsb-base runit-helper libtext-charwidth-perl libtext-wrapi18n-perl
        sensible-utils ucf libpam0g libpam-modules libpam-modules-bin libpam-runtime)
    for package in "${support_packages[@]}"; do
        [[ ${packages[$package]+seen} ]] || die "support SSH release lacks the Debian 13 package $package"
    done
fi
for package in "${required[@]}"; do [[ ${packages[$package]+seen} ]] || die "release lacks $package"; done
registrant_packages=(opensips-postgres-module postgresql-client libnss-systemd)
registrant_package_count=0
for package in "${registrant_packages[@]}"; do
    if [[ ${packages[$package]+seen} ]]; then registrant_package_count=$((registrant_package_count + 1)); fi
done
((registrant_package_count == registrant_bundle * ${#registrant_packages[@]})) ||
    die 'REGISTER packages and artifacts must be supplied as a complete set'
if ((registrant_bundle)); then
    required+=(opensips-postgres-module postgresql-client)
fi
declare -A tls_modules=(
    [opensips-tls-module]=proto_tls.so
    [opensips-tls-openssl-module]=tls_openssl.so
    [opensips-tlsmgm-module]=tls_mgm.so
)
tls_count=0
for package in "${!tls_modules[@]}"; do
    if [[ ${packages[$package]+seen} ]]; then tls_count=$((tls_count + 1)); fi
done
((tls_count == 0 || tls_count == ${#tls_modules[@]})) || die 'OpenSIPS TLS packages must be supplied as a complete set'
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
bundled_diagnostics=0
for package in "${diagnostics[@]}"; do
    if [[ ${packages[$package]+seen} ]]; then
        file=${packages[$package]}
        arch=$(dpkg-deb -f "$file" Architecture)
        [[ ${file##*/} == "${package}_"*_"${arch}.deb" && ( $arch == amd64 || ( $toolkit == 1 && $arch == all ) ) ]] || die "invalid diagnostic package $package"
        bundled_diagnostics=$((bundled_diagnostics + 1))
    fi
done
((bundled_diagnostics == 0 || bundled_diagnostics == ${#diagnostics[@]})) || die 'release must include the complete diagnostics set'
((${#packages[@]} == ${#required[@]} + tls_count + bundled_diagnostics + registrant_bundle + ${#support_packages[@]})) || die 'unexpected Debian package inventory'
ng_identity_modules=$(dpkg-deb -f "${packages[luminor-sbc-opensips-modules]}" X-Luminor-B2B-NG-Identity)
ng_identity_config=$(dpkg-deb -f "${packages[luminor-sbc-config]}" X-Luminor-B2B-NG-Identity)
ng_context_identity=0
ng_identity_env=/etc/luminor/sbc/ng-context-identity.env
ng_identity_manifest=b2b-ng-context-identity-v1.sha256
if [[ $ng_identity_modules == v1 && $ng_identity_config == v1 ]]; then
    ng_context_identity=1
    has_exact_dependency "${packages[luminor-sbc-config]}" luminor-sbc-opensips-modules \
        "$(dpkg-deb -f "${packages[luminor-sbc-opensips-modules]}" Version)" ||
        die 'B2B NG identity requires the exact OpenSIPS modules dependency'
    dpkg-deb -x "${packages[luminor-sbc-opensips-modules]}" "$work/ng-sip"
    dpkg-deb -x "${packages[luminor-sbc-config]}" "$work/ng-config"
    ng_runtime="$work/ng-config/usr/lib/luminor/sbc"
    ng_modules_dir="$work/ng-sip/usr/lib/luminor/sbc/opensips/modules"
    [[ $(realpath -e -- "$ng_runtime") == "$ng_runtime" &&
       $(realpath -e -- "$ng_modules_dir") == "$ng_modules_dir" ]] || die 'invalid B2B NG identity package paths'
    for module in tm.so b2b_entities.so b2b_logic.so rtp_relay.so rtpengine.so; do
        [[ -f $ng_modules_dir/$module && ! -L $ng_modules_dir/$module ]] || die 'invalid B2B NG identity module artifact'
    done
    [[ -f $ng_runtime/$ng_identity_manifest && ! -L $ng_runtime/$ng_identity_manifest &&
       -f $ng_runtime/opensips-runtime.sh && ! -L $ng_runtime/opensips-runtime.sh ]] &&
       (cd "$ng_modules_dir" && sha256sum -- tm.so b2b_entities.so b2b_logic.so rtp_relay.so rtpengine.so) |
           cmp -s -- "$ng_runtime/$ng_identity_manifest" - || die 'B2B NG identity package manifest differs from selected modules'
elif [[ $ng_identity_modules || $ng_identity_config ]]; then
    die 'B2B NG identity requires matching v1 module and configuration capabilities'
elif dpkg-deb -c "${packages[luminor-sbc-config]}" | grep -F "/$ng_identity_manifest" >/dev/null; then
    die 'B2B NG identity manifest requires package capability metadata'
fi
if [[ -e $ng_identity_env || -L $ng_identity_env ]]; then
    [[ $ng_context_identity == 1 && -f $ng_identity_env && ! -L $ng_identity_env &&
       $(stat -c '%u:%g:%a:%h' -- "$ng_identity_env") == 0:0:600:1 ]] &&
       printf '%s\n' 'LUMINOR_B2B_NG_CONTEXT_IDENTITY=1' | cmp -s -- "$ng_identity_env" - ||
       die 'existing B2B NG identity selection requires a coordinated package transition'
fi
deferred_pair=0
deferred_packages=(luminor-sbc-opensips-modules luminor-sbc-rtpengine luminor-sbc-config)
declare -A deferred_markers=() fixed_codec_markers=() affinity_markers=() release_versions=()
for package in "${deferred_packages[@]}"; do
    deferred_capability=$(dpkg-deb -f "${packages[$package]}" X-Luminor-RTCP-W2-Deferred)
    release_version=$(dpkg-deb -f "${packages[$package]}" Version)
    deferred_markers[$package]=$deferred_capability
    fixed_codec_markers[$package]=$(dpkg-deb -f "${packages[$package]}" X-Luminor-W2-Fixed-Codecs)
    affinity_markers[$package]=$(dpkg-deb -f "${packages[$package]}" X-Luminor-W2-Media-Affinity)
    release_versions[$package]=$release_version
    if [[ $deferred_capability || ${fixed_codec_markers[$package]} || ${affinity_markers[$package]} ||
          $release_version == *+w2deferred* ]]; then deferred_pair=1; fi
done
if ((deferred_pair)); then
    [[ $w2_capture_id ]] || die 'candidate packages require explicit RTCP W2 capture'
    pair_version=${release_versions[luminor-sbc-config]}
    fixed_codec_capability=${fixed_codec_markers[luminor-sbc-config]}
    affinity_capability=
    if [[ $pair_version == *+w2deferred5 ]]; then affinity_capability=w2-standard-affinity-v1; fi
    case "$pair_version:$fixed_codec_capability" in
        *+w2deferred1:|*+w2deferred1:negotiated-v[12]|*+w2deferred2:negotiated-v3|*+w2deferred3:negotiated-v4|*+w2deferred[45]:negotiated-v5) ;;
        *) die 'unsupported W2 fixed codec capability or pair version' ;;
    esac
    for package in "${deferred_packages[@]}"; do
        [[ ${deferred_markers[$package]} == sip-ng-receipts-v1 &&
           ${release_versions[$package]} == "$pair_version" ]] ||
            die "RTCP W2 deferred pair marker or version mismatch for $package"
        [[ ${fixed_codec_markers[$package]} == "$fixed_codec_capability" ]] ||
            die "W2 fixed codec capability mismatch for $package"
        [[ ${affinity_markers[$package]} == "$affinity_capability" ]] ||
            die "W2 media affinity capability mismatch for $package"
    done
    ((validate_only || w2_deferred)) || die 'installation of the candidate pair requires --rtcp-w2-deferred'
elif ((w2_deferred)); then
    die 'RTCP W2 deferred selection requires the candidate package pair'
fi
if ((standard_affinity)); then
    [[ $affinity_capability == w2-standard-affinity-v1 && $ng_context_identity == 1 ]] ||
        die 'Standard/W2 requires the verified affinity pair with B2B NG identity'
fi
opensips_version=$(dpkg-deb -f "${packages[opensips]}" Version)
[[ $opensips_version == "$(dpkg-deb -f "${packages[opensips-auth-modules]}" Version)" ]] || die 'OpenSIPS modules version mismatch'
dpkg --compare-versions "$opensips_version" ge 3.6 && dpkg --compare-versions "$opensips_version" lt '3.7~' || die 'OpenSIPS 3.6 LTS is required'
sip_inventory_capability=$(dpkg-deb -f "${packages[luminor-sbc-opensips-modules]}" X-Luminor-SIP-Inventory)
case "$sip_inventory_capability" in
    '') ;;
    read-only-v1)
        dpkg-deb -x "${packages[luminor-sbc-opensips-modules]}" "$work/sip-inventory-package"
        inventory_runtime=$work/sip-inventory-package/usr/lib/luminor/sbc/opensips
        inventory_manifest=$inventory_runtime/sip-inventory-v1.sha256
        [[ -f $inventory_manifest && ! -L $inventory_manifest ]] &&
            (cd -- "$inventory_runtime/modules" && sha256sum -- b2b_entities.so b2b_logic.so mi_datagram.so) |
            cmp -s -- "$inventory_manifest" - || die 'SIP inventory module manifest mismatch'
        ;;
    *) die 'unsupported SIP inventory capability' ;;
esac
if ((tls_count)); then
    for package in "${!tls_modules[@]}"; do
        tls_deb=${packages[$package]}
        [[ $(dpkg-deb -f "$tls_deb" Version) == "$opensips_version" &&
           $(dpkg-deb -f "$tls_deb" Architecture) == amd64 ]] &&
            has_exact_dependency "$tls_deb" opensips "$opensips_version" ||
            die "OpenSIPS TLS package $package must match the amd64 core version"
        dpkg-deb -x "$tls_deb" "$work/$package"
        module=$work/$package/usr/lib/x86_64-linux-gnu/opensips/modules/${tls_modules[$package]}
        [[ -s $module && -f $module && $(realpath -e -- "$module") == "$module" ]] ||
            die "OpenSIPS TLS package $package lacks its runtime module"
    done
fi
if ((registrant_bundle)); then
    [[ $opensips_version == 3.6.10-1 || $opensips_version == 3.6.11-1 ]] ||
        die 'REGISTER schemas require OpenSIPS 3.6.10-1 or 3.6.11-1'
    # The verified 3.6.10 and 3.6.11 sources carry identical PostgreSQL schemas.
    (cd "$work/installer/registrant" && sha256sum --strict --check --status <<'SCHEMAS'
536a24242d037b9c98fde86ecc1a570f3a22c5f1e8689967abf12c95e330c6d8  standard-create.sql
1295df26fdc88f06355613d71d2c1e6d39cf167d197d6ce72230e9b3a8445f4e  registrant-create.sql
SCHEMAS
    ) || die "REGISTER schemas must match the verified OpenSIPS $opensips_version source"
    nss_deb=${packages[libnss-systemd]}
    nss_version=$(dpkg-deb -f "$nss_deb" Version)
    systemd_state=$(dpkg-query -W -f='${db:Status-Status}:${Architecture}:${Version}' systemd 2>/dev/null) ||
        die 'REGISTER requires an installed amd64 systemd'
    [[ $systemd_state == "installed:amd64:$nss_version" && $(dpkg-deb -f "$nss_deb" Architecture) == amd64 ]] &&
        has_exact_dependency "$nss_deb" systemd "$nss_version" ||
        die 'REGISTER libnss-systemd must match the installed amd64 systemd version exactly'
    dpkg-deb -x "$nss_deb" "$work/libnss-systemd"
    module=$work/libnss-systemd/usr/lib/x86_64-linux-gnu/libnss_systemd.so.2
    [[ -s $module && -f $module && $(realpath -e -- "$module") == "$module" ]] ||
        die 'REGISTER libnss-systemd lacks its runtime module'
    postgres_client_deb=${packages[postgresql-client]}
    [[ $(dpkg-deb -f "$postgres_client_deb" Version) == 17+278+deb13u1 &&
       $(dpkg-deb -f "$postgres_client_deb" Architecture) == all &&
       $(dpkg-deb -f "$postgres_client_deb" Depends) == postgresql-client-17 ]] ||
        die 'PostgreSQL client metapackage must match the Debian 13 PostgreSQL 17 release'
    postgres_deb=${packages[opensips-postgres-module]}
    [[ $(dpkg-deb -f "$postgres_deb" Version) == "$opensips_version" &&
       $(dpkg-deb -f "$postgres_deb" Architecture) == amd64 ]] &&
        has_exact_dependency "$postgres_deb" opensips "$opensips_version" ||
        die 'OpenSIPS PostgreSQL package must match the amd64 core version'
    dpkg-deb -x "$postgres_deb" "$work/opensips-postgres-module"
    module=$work/opensips-postgres-module/usr/lib/x86_64-linux-gnu/opensips/modules/db_postgres.so
    [[ -s $module && -f $module && $(realpath -e -- "$module") == "$module" ]] ||
        die 'OpenSIPS PostgreSQL package lacks its runtime module'
fi
rtpengine_dep=$(dpkg-deb -f "${packages[luminor-sbc-rtpengine]}" Depends)
rtpengine_pin_pattern='(^|,)[[:space:]]*rtpengine-daemon[[:space:]]*\(=[[:space:]]*([0-9A-Za-z.+:~_-]+)\)([[:space:]]*,|$)'
[[ $rtpengine_dep =~ $rtpengine_pin_pattern ]] || die 'RTPengine must pin its Debian daemon version'
rtpengine_version=${BASH_REMATCH[2]}
dpkg --validate-version "$rtpengine_version" || die 'invalid RTPengine daemon version'

if [[ $w2_capture_id ]]; then
    [[ $(dpkg-deb -f "${packages[luminor-sbc-opensips-modules]}" X-Luminor-RTCP-Windows) == w2 &&
       $(dpkg-deb -f "${packages[luminor-sbc-rtpengine]}" X-Luminor-RTCP-W2) == unix-monologues-v1 &&
       $(dpkg-deb -f "${packages[luminor-sbc-config]}" X-Luminor-RTCP-W2-Runtime) == w2 ]] ||
        die 'RTCP W2 requires a verified bundle with all three W2 package capabilities'
    dpkg-deb -x "${packages[luminor-sbc-cdr-spool]}" "$work/w2-spool"
    for kind in admission capture; do
        [[ -f $work/w2-spool/usr/lib/systemd/system/luminor-sbc-rtcp-$kind.service ]] ||
            die 'RTCP W2 requires both RTCP spool units'
    done
fi
if ((deferred_pair)); then
    sip_deb=${packages[luminor-sbc-opensips-modules]}
    rtp_deb=${packages[luminor-sbc-rtpengine]}
    config_deb=${packages[luminor-sbc-config]}
    if ((w2_deferred)) && [[ $(dpkg-deb -f "$config_deb" X-Luminor-RTCP-W2-Activation) != paired-codec-defer-v1 ]]; then
        die 'RTCP W2 deferred selection requires an activation-capable configuration package'
    fi
    [[ $(dpkg-deb -f "$sip_deb" Architecture) == amd64 &&
       $(dpkg-deb -f "$rtp_deb" Architecture) == amd64 &&
       $(dpkg-deb -f "$config_deb" Architecture) == all &&
       $(dpkg-deb -f "$sip_deb" X-Luminor-OpenSIPS-Runtime) == ordered-media-shutdown-v1 ]] ||
        die 'invalid RTCP W2 deferred package runtime or architecture'
    has_exact_dependency "$sip_deb" opensips "$opensips_version" ||
        die 'RTCP W2 deferred modules require their exact Debian OpenSIPS version'
    for package in luminor-sbc-opensips-modules luminor-sbc-rtpengine; do
        has_exact_dependency "$config_deb" "$package" "$pair_version" ||
            die "RTCP W2 deferred configuration lacks the exact $package dependency"
    done
    dpkg-deb -x "$config_deb" "$work/w2-config"
    config_runtime="$work/w2-config/usr/lib/luminor/sbc"
    pair_manifest="$config_runtime/rtcp-w2-deferred-pair-v1.manifest"
    for artifact in "$pair_manifest" "$config_runtime/opensips-runtime.sh" "$config_runtime/rtpengine-runtime.py"; do
        [[ -f $artifact && $(realpath -e -- "$artifact") == "$artifact" ]] ||
            die 'invalid RTCP W2 deferred configuration artifact path'
    done
    fixed_codec_selector=$(sed -n '/^fixed_codec_deferred_release=/p' "$config_runtime/opensips-runtime.sh")
    if [[ $fixed_codec_capability ]]; then
        [[ $fixed_codec_selector == "fixed_codec_deferred_release=${fixed_codec_capability#negotiated-v}" ]] ||
            die 'W2 fixed codec launcher selector does not match the package capability'
    else
        [[ -z $fixed_codec_selector || $fixed_codec_selector == fixed_codec_deferred_release=0 ]] ||
            die 'W2 fixed codec launcher requires matching package capabilities'
    fi
    if ((standard_affinity)); then
        units_root=$work/w2-config/usr/lib/systemd/system
        [[ $(grep -Fxc 'standard_affinity_release=1' "$config_runtime/opensips-runtime.sh") == 1 &&
           -f $units_root/luminor-sbc-media-standard.service &&
           -f $units_root/luminor-sbc-media.service.d/20-ng-owner.conf &&
           -f $units_root/luminor-sbc-signaling.service.d/20-require-primary-media.conf ]] ||
            die 'Standard/W2 requires the paired launcher and readiness units'
        printf '[Unit]\nRequires=luminor-sbc-media.service\n' |
            cmp -s -- "$units_root/luminor-sbc-signaling.service.d/20-require-primary-media.conf" - ||
            die 'unexpected packaged W2 signaling dependency'
    fi
    sip_sha=$(sha256sum < "$sip_deb")
    rtp_sha=$(sha256sum < "$rtp_deb")
    printf '%s\n' 'schema=sip-ng-receipts-v1' \
        "opensips_version=$pair_version" "rtpengine_version=$pair_version" \
        "opensips_deb_sha256=${sip_sha%% *}" "rtpengine_deb_sha256=${rtp_sha%% *}" > "$work/w2-pair.expected"
    cmp -s "$work/w2-pair.expected" <(head -n 5 "$pair_manifest") ||
        die 'RTCP W2 deferred manifest does not identify the supplied package pair'
    dpkg-deb -x "$sip_deb" "$work/w2-sip"
    dpkg-deb -x "$rtp_deb" "$work/w2-media"
    sip_root="$work/w2-sip/usr/lib/luminor/sbc"
    rtp_root="$work/w2-media/usr/lib/luminor/sbc"
    sip_artifacts=(opensips/opensips opensips/modules/tm.so opensips/modules/b2b_entities.so
        opensips/modules/b2b_logic.so opensips/modules/rtp_relay.so opensips/modules/rtpengine.so)
    for artifact in "${sip_artifacts[@]}"; do
        [[ -f $sip_root/$artifact && $(realpath -e -- "$sip_root/$artifact") == "$sip_root/$artifact" ]] ||
            die 'invalid RTCP W2 deferred OpenSIPS artifact path'
    done
    artifact="$rtp_root/rtpengine/rtpengine"
    [[ -f $artifact && $(realpath -e -- "$artifact") == "$artifact" &&
       $(stat -c %a -- "$sip_root/opensips/opensips") == 755 &&
       $(stat -c %a -- "$artifact") == 755 ]] ||
        die 'invalid RTCP W2 deferred engine executable'
    (cd -- "$sip_root" && sha256sum -- "${sip_artifacts[@]}") >> "$work/w2-pair.expected"
    (cd -- "$rtp_root" && sha256sum -- rtpengine/rtpengine) >> "$work/w2-pair.expected"
    cmp -s "$work/w2-pair.expected" "$pair_manifest" ||
        die 'RTCP W2 deferred manifest does not match the packaged runtime'
    if [[ $fixed_codec_capability == negotiated-v5 ]]; then
        g722_manifest="$config_runtime/b2b-fixed-g722-v5.sha256"
        [[ -f $g722_manifest && $(realpath -e -- "$g722_manifest") == "$g722_manifest" ]] &&
            cmp -s "$g722_manifest" "$sip_root/opensips/runtime-sha256.txt" ||
            die 'Fixed G.722 manifest does not match the packaged OpenSIPS runtime'
    fi
fi
if ((!validate_only)); then
    [[ $(cat /proc/1/comm) == systemd ]] || die 'systemd must be PID 1'
    for path in /etc/luminor/sbc /opt/luminor/sbc/alpha /etc/postgresql/17/main \
        /opt/luminor/sbc/bin/luminorctl /opt/luminor/sbc/bin/luminor-config-deploy \
        /etc/systemd/system/luminor-sbc-deploy.service /etc/systemd/system/luminor-sbc-deploy-recover@.service \
        /etc/systemd/system/luminor-sbc-signaling.service.d/20-require-primary-media.conf \
        /etc/systemd/system/luminor-sbc-agent.service.d/w2-standard-affinity.conf \
        /etc/systemd/system/luminor-sbc-agent.service.d/w2-standard-health.conf; do
        [[ ! -e $path && ! -L $path ]] || die "existing installation at $path; use the upgrade or restore workflow"
    done
    for package in "${required[@]}" rtpengine-daemon postgresql-17; do
        state=$(dpkg-query -W -f='${db:Status-Abbrev}' "$package" 2>/dev/null || true)
        [[ $state != 'ii ' ]] || die "existing package $package; this installer requires a fresh system"
    done
fi
install -m 0600 -- "$profile" "$work/profile.json"
install -m 0600 -- "$media" "$work/config/rtpengine.conf"
if ((standard_affinity)); then
    install -m 0600 -- "$standard_media" "$work/config/rtpengine-standard.conf"
fi

apt_options=(--yes --no-install-recommends)
dependencies=(postgresql-17 postgresql-client-17 python3 util-linux "rtpengine-daemon=$rtpengine_version")
if ((!toolkit)); then dependencies+=(iproute2 curl openssl); fi
local_packages=()
for package in "${required[@]}"; do local_packages+=("${packages[$package]}"); done
if ((registrant_bundle)); then local_packages+=("${packages[libnss-systemd]}"); fi
for package in "${support_packages[@]}"; do
    installed=$(dpkg-query -W -f='${db:Status-Status}:${Version}' "$package" 2>/dev/null || true)
    bundled_version=$(dpkg-deb -f "${packages[$package]}" Version)
    if [[ $installed == installed:* ]] && dpkg --compare-versions "${installed#installed:}" ge "$bundled_version"; then
        continue
    fi
    local_packages+=("${packages[$package]}")
done
if ((tls_count)); then
    for package in "${!tls_modules[@]}"; do local_packages+=("${packages[$package]}"); done
fi
if ((bundled_diagnostics)); then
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
    ((!validate_only && !w2_deferred)) && [[ -z $sip_inventory_capability ]] ||
        die 'input verification requires python3 before APT'
    "${apt_runner[@]}" apt-get install "${apt_options[@]}" python3
fi
if ((!validate_only)) && command -v ip >/dev/null &&
   grep -Fxq '# luminor-capability: management-preflight-v1' "$work/lab/install-alpha-console.sh"; then
    bash "$work/lab/install-alpha-console.sh" --validate-management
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
if grep -Fxq '# luminor-capability: first-access-https-v2' "$work/lab/install-alpha-console.sh"; then
    [[ -f $work/alpha/installer/first-access-https-v2 ]] &&
        grep -Fxq 'first-access-https-v2' "$work/alpha/installer/first-access-https-v2" &&
        grep -Fxq 'installer/first-access-https-v2' <(cut -c67- "$work/alpha/SHA256SUMS") ||
        die 'management installer and Alpha first-access capabilities differ'
elif [[ -e $work/alpha/installer/first-access-https-v2 ]]; then
    die 'management installer and Alpha first-access capabilities differ'
fi
banner_dir=$work/alpha/login-banner
if [[ -d $banner_dir ]]; then
    for file in 99-luminor-banner.sh banner.conf; do
        [[ -f $banner_dir/$file ]] &&
            grep -Fxq "login-banner/$file" <(cut -c67- "$work/alpha/SHA256SUMS") ||
            die 'login banner artifact missing from the Alpha manifest'
    done
    [[ -x $work/alpha/bin/luminorctl ]] || die 'login banner requires luminorctl'
fi
release=$(cat "$work/alpha/COMMIT")
[[ $release =~ ^[a-f0-9]{40}$ ]] || die 'invalid Alpha revision'
if [[ $sip_inventory_capability == read-only-v1 ]]; then
    [[ $(timeout 5 "$work/alpha/bin/luminor-node-agent" --sip-inventory-version) == "$sip_inventory_capability" ]] ||
        die 'SIP inventory requires a compatible Node Agent'
fi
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
if [[ $sip_inventory_capability == read-only-v1 ]]; then compile+=(--sip-inventory); fi
if [[ $registrant_source ]]; then
    ((registrant_bundle)) || die 'REGISTER requires the optional release package and schema set'
    registrant_check=()
    if [[ $registrant_expected_bindings ]]; then registrant_check+=(--bindings "$registrant_expected_bindings"); fi
    python3 -IB "$work/installer/registrant.py" "${registrant_check[@]}" \
        check -- "$registrant_source" "$work/profile.json" >"$work/registrant-bindings.json"
    chown root:root -- "$work/registrant-bindings.json"
    compile+=(--register-unix --registrant-bindings "$work/registrant-bindings.json")
fi
if ((ng_context_identity)); then compile+=(--ng-context-identity); fi
if ((standard_affinity)); then
    python3 -B "$config_runtime/rtpengine-runtime.py" --check-standard-pair "$work/config/rtpengine-standard.conf" \
        "$work/config/rtpengine.conf" >"$work/dual-media-input.json"
    python3 - "$work/dual-media-input.json" >"$work/rtp-interface-names" <<'PY'
import json
import sys
from pathlib import Path

for interface in json.loads(Path(sys.argv[1]).read_text()).get("media_interfaces", ()):
    print(interface["name"])
PY
    while IFS= read -r interface; do
        compile+=(--rtp-interface "$interface")
    done <"$work/rtp-interface-names"
fi
if ((w2_deferred)); then
    case "$fixed_codec_capability" in
        negotiated-v[34]) compile+=(--negotiated-v3) ;;
        negotiated-v5) compile+=(--negotiated-v5) ;;
    esac
fi
if [[ $w2_capture_id ]]; then
    ((declared)) || die 'RTCP W2 requires standard observability'
    media_mode=--rc2-draft
    if ((standard_affinity)); then media_mode=--w2-standard-affinity; fi
    compile+=("$media_mode" --media-observations)
    for migration in 00019 00020; do
        compgen -G "$work/alpha/migrations/${migration}_*.sql" >/dev/null ||
            die 'RTCP W2 requires the Alpha database migrations through 00020'
    done
fi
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

if grep -Fq '# luminor-requires: nap-rtp-interface-v1 ' "$work/config/opensips.cfg"; then
    ((standard_affinity)) && [[ $pair_version == *+naprtp1+* ]] ||
        die 'NAP RTP interface selection requires the named-interface deferred OpenSIPS package'
fi

if grep -Fxq '# luminor-cdr-search-numbers-v1' "$work/config/opensips.cfg"; then
    [[ $(dpkg-deb -f "${packages[luminor-sbc-cdr-spool]}" X-Luminor-CDR-Numbers) == v1 ]] &&
        compgen -G "$work/alpha/migrations/00025_*.sql" >/dev/null ||
        die 'a pesquisa de números do CDR requer o coletor v1 e a migração 25 no mesmo pacote de instalação'
fi

if grep -Eq '^loadmodule "(proto_tls|tls_mgm|tls_openssl)\.so"$' "$work/config/opensips.cfg"; then
    ((tls_count)) || die 'TLS profile requires the OpenSIPS TLS package set in the release'
fi
if [[ $registrant_source ]]; then
    grep -Fqx '# luminor-requires: registrant-unix-v1' -- "$work/config/opensips.cfg" ||
        die 'REGISTER requires a compatible Alpha compiler'
fi

if ((ng_context_identity)); then
    LUMINOR_B2B_NG_CONTEXT_IDENTITY=1 bash "$ng_runtime/opensips-runtime.sh" --check-ng-identity-artifact "$work/config/opensips.cfg" ||
       die 'B2B NG identity compiler artifact rejected'
elif grep -Eq '^# luminor-requires: b2b-ng-context-identity|^[[:space:]]*modparam[[:space:]]*\([[:space:]]*[^,]+,[[:space:]]*"b2b_ng_context_identity"' "$work/config/opensips.cfg"; then
    die 'legacy packages cannot activate a B2B NG identity artifact'
fi
routing_r2=0
routing_format=r2
if grep -Fqx '# luminor-requires: routing-admission-a1' -- "$work/config/opensips.cfg"; then
    [[ $(dpkg-deb -f "${packages[luminor-sbc-config]}" X-Luminor-Routing-Admission) == a1 ]] ||
        die 'routing admission requires a compatible configuration package'
fi
if grep -Fqx '# luminor-requires: routing-provenance-v2' -- "$work/config/opensips.cfg"; then
    routing_r2=1
    [[ $observability_storage &&
       $(dpkg-deb -f "${packages[luminor-sbc-cdr-spool]}" X-Luminor-Routing-Journal) == r2 &&
       $(dpkg-deb -f "${packages[luminor-sbc-config]}" X-Luminor-Routing-Journal) == r2 ]] ||
        die 'routing provenance r2 requires a dedicated journal and compatible spool and configuration packages'
fi
if grep -Fqx '# luminor-requires: routing-evaluation-v3' -- "$work/config/opensips.cfg"; then
    routing_format=r3
    [[ $routing_r2 == 1 &&
       $(dpkg-deb -f "${packages[luminor-sbc-cdr-spool]}" X-Luminor-Routing-Evaluation) == r3 &&
       $(dpkg-deb -f "${packages[luminor-sbc-config]}" X-Luminor-Routing-Evaluation) == r3 ]] ||
        die 'routing evaluation r3 requires compatible spool and configuration packages'
fi
media_codec_history=0
if grep -Fqx '# luminor-requires: media-observation-m3' -- "$work/config/opensips.cfg"; then
    media_codec_history=1
    [[ $observability_storage &&
       $(dpkg-deb -f "${packages[luminor-sbc-cdr-spool]}" X-Luminor-Media-Observation) == m3 &&
       $(dpkg-deb -f "${packages[luminor-sbc-config]}" X-Luminor-Media-Observation) == m3 &&
       $(dpkg-deb -f "${packages[luminor-sbc-opensips-modules]}" X-Luminor-Media-Observation) == m3 ]] ||
        die 'media codec m3 requires compatible OpenSIPS, spool and configuration packages'
fi
media_offer_refusal_history=0
if grep -Fqx '# luminor-requires: media-offer-refusal-mf1' -- "$work/config/opensips.cfg"; then
    media_offer_refusal_history=1
    [[ $observability_storage &&
       $(dpkg-deb -f "${packages[luminor-sbc-cdr-spool]}" X-Luminor-Media-Offer-Refusal) == mf1 &&
       $(dpkg-deb -f "${packages[luminor-sbc-config]}" X-Luminor-Media-Offer-Refusal) == mf1 &&
       $(dpkg-deb -f "${packages[luminor-sbc-opensips-modules]}" X-Luminor-Media-Offer-Refusal) == mf1 ]] ||
        die 'media refusal mf1 requires compatible OpenSIPS, spool and configuration packages'
fi
if ((standard_affinity)); then
    grep -Fqx '# luminor-requires: routing-relay-affinity-v1' -- "$work/config/opensips.cfg" &&
        [[ $(dpkg-deb -f "${packages[luminor-sbc-cdr-spool]}" X-Luminor-Routing-Relay-Affinity) == r4 ]] ||
        die 'Standard/W2 with routing affinity requires an r4-capable spool package'
fi

if [[ $w2_journal ]]; then
    if ((!deferred_pair)); then dpkg-deb -x "${packages[luminor-sbc-config]}" "$work/w2-config"; fi
    LUMINOR_W2_STANDARD_AFFINITY="$standard_affinity" LUMINOR_B2B_NG_CONTEXT_IDENTITY="$ng_context_identity" \
    LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL="$w2_journal" LUMINOR_RTCP_W2_DEFERRED="$w2_deferred" \
        bash "$work/w2-config/usr/lib/luminor/sbc/opensips-runtime.sh" --check-w2-artifact "$work/config/opensips.cfg"
    python3 - "$work/config/rtpengine.conf" "$w2_deferred" "$work/w2-config/usr/lib/luminor/sbc/rtpengine-runtime.py" <<'PY'
from configparser import ConfigParser
import runpy
import sys

settings = ConfigParser(interpolation=None)
with open(sys.argv[1], encoding="utf-8") as source:
    settings.read_file(source)
section = settings["rtpengine"]
if any(key == "homer" or key.startswith("homer-") for key in section):
    sys.exit("RTCP W2 capture owns all Homer options in the media service")
if any(section.get(key, "").strip() for key in ("listen-udp", "listen-tcp", "listen-http", "listen-https")):
    sys.exit("RTCP W2 requires exclusive local NG media control")
if sys.argv[2] == "1":
    try:
        validators = runpy.run_path(sys.argv[3])
        validators["validate_media_policy"](section)
        validators["validate_deferred_media"](section)
    except ValueError as error:
        sys.exit(str(error))
PY
fi
if ((standard_affinity)); then
    python3 -B "$config_runtime/rtpengine-runtime.py" --check-standard-pair "$work/config/rtpengine-standard.conf" \
        --signaling-config "$work/config/opensips.cfg" "$work/config/rtpengine.conf" >"$work/dual-media-resources.json"
fi
validate_bindings() {
    python3 - "$work/config/rtpengine.conf" "$work/config/opensips.cfg" "$private_ip" "$media_ip" "${1:-$validate_only}" "$work/dual-media-resources.json" <<'PY'
import configparser
import ipaddress
import json
import re
import subprocess
import sys
from pathlib import Path

media, signaling, private, media_address, validate_only, pair = sys.argv[1:]
try:
    address = str(ipaddress.IPv4Address(private))
    media_address = ipaddress.IPv4Address(media_address)
except ipaddress.AddressValueError:
    sys.exit("--private-ip and --media-ip must be IPv4 addresses")
if (media_address.packed[0] == 0 or media_address.is_loopback or media_address.is_link_local
        or media_address.is_multicast or media_address.is_reserved):
    sys.exit("--media-ip requires unicast IPv4 outside loopback and link-local")
settings = configparser.ConfigParser(interpolation=None)
with open(media, encoding="utf-8") as stream:
    settings.read_file(stream)
pair_inventory = Path(pair)
inventory = json.loads(pair_inventory.read_text()) if pair_inventory.is_file() else {}
interfaces = inventory.get("media_interfaces")
if interfaces:
    media_binds = {item["bind"] for item in interfaces}
    media_bind = inventory["media_bind"]
else:
    media_bind, separator, media_advertised = settings["rtpengine"].get("interface", "").partition("!")
    media_binds = {media_bind}
    if separator:
        try:
            advertised_ip = ipaddress.IPv4Address(media_advertised)
        except ipaddress.AddressValueError:
            sys.exit("media advertised address must be an IPv4 address")
        if (advertised_ip.packed[0] == 0 or advertised_ip.is_loopback or advertised_ip.is_link_local
                or advertised_ip.is_multicast or advertised_ip.is_reserved):
            sys.exit("media advertised address must be IPv4 unicast outside loopback and link-local")
if media_bind != str(media_address):
    sys.exit("media interface does not match the selected RTPengine bind address")
if settings["rtpengine"].get("listen-ng") != "127.0.0.1:2223":
    sys.exit("NG must use the local control socket")
local = None
if validate_only == "0":
    interfaces = json.loads(subprocess.check_output(["ip", "-j", "-4", "address", "show"]))
    local = {item["local"] for link in interfaces for item in link.get("addr_info", [])}
    if address not in local:
        sys.exit("private IP must already be configured")
    if missing := media_binds - local:
        sys.exit("media IP must already be configured: " + ", ".join(sorted(missing)))
bindings = []
advertised = []
for line in Path(signaling).read_text().splitlines():
    match = re.match(r"^socket=(?:udp|tcp|tls):(.+?:[0-9]+)(?:\s|$)", line)
    if match:
        bind, port = match[1].rsplit(":", 1)
        bind = str(ipaddress.IPv4Address(bind))
        if not 1 <= int(port) <= 65535:
            sys.exit("invalid SIP socket port")
        if local is not None and bind not in local:
            sys.exit(f"SIP socket IP must already be configured: {bind}")
        bindings.append(f"{bind}:{port}")
        alias = re.search(r"\s+as\s+([0-9]+(?:\.[0-9]+){3}:[0-9]+)$", line)
        if alias:
            advertised.append(alias[1])
if not any(item.rsplit(":", 1)[0] == address for item in bindings):
    sys.exit("no SIP socket uses --private-ip")
print(",".join(dict.fromkeys(bindings + advertised)))
PY
}
if ((w2_deferred || validate_only)); then
    listeners=$(validate_bindings)
else
    # Validate the files before APT, even when iproute2 is not installed yet.
    validate_bindings 1 >/dev/null
fi
if ((validate_only)); then
    if ((ng_context_identity)); then printf '%s\n' 'B2B NG identity capability and marked profile verified'; fi
    if ((standard_affinity)); then
        printf '%s\n' 'Standard/W2 affinity, package pair and media bindings verified'
        cat -- "$work/dual-media-resources.json"
    elif ((w2_deferred)); then
        printf '%s\n' 'RTCP W2 deferred package pair and selected input verified'
    elif ((deferred_pair)); then
        printf '%s\n' 'RTCP W2 deferred package pair and base input verified; activation remains disabled'
    elif [[ $w2_journal ]]; then
        printf '%s\n' 'RTCP W2 release artifacts and input profile verified'
    elif ((routing_r2)); then
        printf '%s\n' 'Routing provenance r2 release artifacts and input profile verified'
    else
        printf '%s\n' 'Release artifacts and input profile verified'
    fi
    exit 0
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
if ((support_bundle)) && [[ $support_action == start ]]; then
    # APT has configured the package, but policy-rc.d has blocked its startup.
    systemctl disable ssh.service ssh.socket
fi
if ((bundled_diagnostics)); then apt-mark manual "${diagnostics[@]}"; fi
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
if ((!w2_deferred)); then listeners=$(validate_bindings); fi
framed_cdr=0
if grep -Fqx '# luminor-requires: cdr-journal-frame-v2' -- "$work/config/opensips.cfg"; then
    framed_cdr=1
fi
runtime_check=--check
if [[ $registrant_source ]]; then runtime_check=--check-registrant-artifact; fi
LUMINOR_B2B_NG_CONTEXT_IDENTITY="$ng_context_identity" \
LUMINOR_W2_STANDARD_AFFINITY="$standard_affinity" \
LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL="$w2_journal" LUMINOR_RTCP_W2_DEFERRED="$w2_deferred" \
    /usr/lib/luminor/sbc/opensips-runtime.sh "$runtime_check" "$work/config/opensips.cfg"
if [[ ! -d /etc/postgresql/17/main ]]; then pg_createcluster 17 main; fi
shared_postgres=0
if [[ $registrant_source ]]; then shared_postgres=1; fi
LUMINOR_B2B_NG_CONTEXT_IDENTITY="$ng_context_identity" LUMINOR_ALPHA_SHARED_POSTGRES="$shared_postgres" \
    bash "$work/lab/install-alpha-console.sh" "$release" "$work/alpha"
ladder=0
if ((declared || ${#trunks[@]})); then ladder=1; fi
telemetry=("$node" "$listeners" "$ladder")
if ((declared)); then telemetry+=("$observability_storage" "$seed"); fi
if [[ $w2_capture_id ]]; then telemetry+=("$w2_capture_id"); fi
if ((w2_deferred)); then telemetry+=(--rtcp-w2-deferred); fi
LUMINOR_B2B_NG_CONTEXT_IDENTITY="$ng_context_identity" LUMINOR_W2_STANDARD_AFFINITY="$standard_affinity" \
    bash "$work/installer/install-telemetry.sh" "${telemetry[@]}"
if [[ $registrant_source ]]; then
    registrant_marker=/etc/luminor/sbc/registrant.enabled
    registrant_bindings=/etc/luminor/sbc/registrant-bindings.json
    registrant_profile=/etc/luminor/sbc/registrant-profile.json
    registrant_dropin=/etc/systemd/system/luminor-sbc-signaling.service.d/registrant.conf
    [[ ! -e $registrant_marker && ! -L $registrant_marker &&
       ! -e $registrant_bindings && ! -L $registrant_bindings &&
       ! -e $registrant_profile && ! -L $registrant_profile &&
       ! -e $registrant_dropin && ! -L $registrant_dropin ]] || die 'existing REGISTER activation requires recovery'
    registrant_user=$(systemctl show -P User luminor-sbc-signaling.service)
    registrant_dynamic=$(systemctl show -P DynamicUser luminor-sbc-signaling.service)
    [[ $registrant_user == opensips && $registrant_dynamic == no ]] ||
        die 'the integrated signaling unit must use its static OpenSIPS identity'
    python3 -IB "$work/installer/registrant.py" --service-user "$registrant_user" --bindings "$work/registrant-bindings.json" \
        provision -- "$registrant_source" "$work/profile.json"
    install -o root -g root -m 0600 -- "$work/installer/registrant.py" /usr/lib/luminor/sbc/registrant.py
    registrant_activation=1
    install -d -m 0755 -- "${registrant_dropin%/*}"
    printf '[Unit]\nWants=postgresql@17-main.service\nAfter=postgresql@17-main.service\n' >"$work/registrant.conf"
    install -o root -g root -m 0644 -- "$work/registrant.conf" "$registrant_dropin"
    printf 'registrant-unix-v1\n' >"$work/registrant.enabled"
    install -o root -g root -m 0644 -- "$work/registrant-bindings.json" "$registrant_bindings"
    install -o root -g root -m 0600 -- "$work/profile.json" "$registrant_profile"
    install -o root -g root -m 0644 -- "$work/registrant.enabled" "$registrant_marker"
    systemctl daemon-reload
fi
install -m 0644 -- "$work/config/opensips.cfg" "$work/config/rtpengine.conf" /etc/luminor/sbc/
if ((standard_affinity)); then
    install -m 0644 -- "$work/config/rtpengine-standard.conf" /etc/luminor/sbc/
fi
config_package=${packages[luminor-sbc-config]}
config_hash=$(sha256sum "$config_package" | cut -d ' ' -f1)
bash "$work/installer/install.sh" --package "$config_package" --sha256 "$config_hash" \
    --config-dir "$work/config" --private-ip "$private_ip" --non-interactive --start
systemctl enable luminor-sbc-signaling.service
units=(luminor-sbc-signaling luminor-sbc-media luminor-sbc-api luminor-sbc-agent luminor-sbc-cdr-spool postgresql@17-main)
if ((standard_affinity)); then units+=(luminor-sbc-media-standard); fi
if ((ladder)); then units+=(luminor-sbc-sip-trace); fi
if [[ $w2_capture_id ]]; then units+=(luminor-sbc-rtcp-capture luminor-sbc-rtcp-admission); fi
installed_ready() {
    local unit
    for unit in "${units[@]}"; do systemctl is-active --quiet "$unit" || return 1; done
    if [[ $sip_inventory_capability == read-only-v1 ]]; then
        curl -fs --max-time 1 -o /dev/null --unix-socket /run/luminor-sbc-agent/control.sock \
            'http://localhost/v1/sip/sessions?limit=1' || return 1
    fi
    if ((standard_affinity)); then
        grep -Fqx "    subscribe_event(\"E_LUMINOR_ROUTING_ATTEMPT\", \"flatstore:$observability_storage/routing/events.log\");" \
            /run/luminor-sbc-signaling/opensips.cfg &&
            /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-routing-r4 "$observability_storage/routing/events.log" || return 1
    fi
    if ((ng_context_identity)); then
        grep -Fqx '# luminor-requires: b2b-ng-context-identity-v1' /run/luminor-sbc-signaling/opensips.cfg &&
        grep -Fqx 'modparam("rtp_relay", "b2b_ng_context_identity", 1)' /run/luminor-sbc-signaling/opensips.cfg || return 1
    fi
    if ((framed_cdr)); then
        grep -Fqx "    subscribe_event(\"E_LUMINOR_CDR_JOURNAL\", \"flatstore:$observability_storage/cdr/events.log\");" \
            /run/luminor-sbc-signaling/opensips.cfg &&
            /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-journal-v2 "$observability_storage/cdr/events.log" || return 1
    fi
    if ((routing_r2)); then
        grep -Fqx "    subscribe_event(\"E_LUMINOR_ROUTING_ATTEMPT\", \"flatstore:$observability_storage/routing/events.log\");" \
            /run/luminor-sbc-signaling/opensips.cfg &&
            /opt/luminor/sbc/bin/luminor-cdr-spool "verify-active-routing-$routing_format" "$observability_storage/routing/events.log" || return 1
        if [[ $routing_format == r3 ]]; then
            grep -Fqx '# luminor-requires: routing-evaluation-v3' /run/luminor-sbc-signaling/opensips.cfg || return 1
        fi
    fi
    if ((media_codec_history)); then
        grep -Fqx 'modparam("rtp_relay", "media_audio_codec", 1)' /run/luminor-sbc-signaling/opensips.cfg &&
        grep -Fqx "    subscribe_event(\"E_LUMINOR_MEDIA_OBSERVATION\", \"flatstore:$observability_storage/routing/events.log\");" \
            /run/luminor-sbc-signaling/opensips.cfg &&
        /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-media-m3 "$observability_storage/routing/events.log" || return 1
    fi
    if ((media_offer_refusal_history)); then
        grep -Fqx 'modparam("rtp_relay", "media_offer_refusal", 1)' /run/luminor-sbc-signaling/opensips.cfg &&
        grep -Fqx "    subscribe_event(\"E_LUMINOR_MEDIA_OBSERVATION\", \"flatstore:$observability_storage/routing/events.log\");" \
            /run/luminor-sbc-signaling/opensips.cfg &&
        /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-media-mf1 "$observability_storage/routing/events.log" || return 1
    fi
    if [[ $w2_journal ]]; then
        [[ -S /run/luminor-rtcp-ingress/hep.sock && -S /run/luminor-rtcp-admission/rtcp.sock ]] &&
            grep -Fqx "    subscribe_event(\"E_LUMINOR_RTCP_WINDOW\", \"flatstore:$w2_journal\");" \
                /run/luminor-sbc-signaling/opensips.cfg || return 1
    fi
    if ((w2_deferred)); then
        grep -Fqx 'modparam("rtp_relay", "codec_transactions", 1)' /run/luminor-sbc-signaling/opensips.cfg &&
            grep -Fqx 'modparam("rtp_relay", "codec_deferred_reoffers", 1)' /run/luminor-sbc-signaling/opensips.cfg || return 1
        if [[ $fixed_codec_capability == negotiated-v[2345] ]]; then
            grep -Fqx 'modparam("b2b_entities", "passthru_prack", 1)' /run/luminor-sbc-signaling/opensips.cfg &&
                grep -Fqx 'modparam("rtp_relay", "codec_reliable_reoffers", 1)' /run/luminor-sbc-signaling/opensips.cfg || return 1
        fi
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
if [[ $registrant_source ]]; then
    registrant_ready=''
    registrant_expected='t'
    if grep -Fxq '{}' -- "$work/registrant-bindings.json"; then registrant_expected='f'; fi
    for _ in {1..20}; do
        if registrant_ready=$(runuser -u "$registrant_user" -- env -i PATH=/usr/bin:/bin \
            psql -XAtqw -h /var/run/postgresql -p 5432 -U luminor_registrant -d luminor_registrant \
            -c 'SELECT EXISTS (SELECT 1 FROM public.registrant)' 2>/dev/null) && [[ $registrant_ready == "$registrant_expected" ]]; then
            break
        fi
        sleep .25
    done
    [[ $registrant_ready == "$registrant_expected" ]] || die 'SIP signaling identity cannot read its local REGISTER store'
fi
if [[ $w2_journal || $registrant_source ]] || ((routing_r2 || ng_context_identity || media_codec_history || media_offer_refusal_history)); then
    curl -fsS --max-time 5 --unix-socket /run/luminor-sbc-agent/control.sock \
        --data-binary @"$work/profile.json" http://localhost/v1/config/compile >"$work/recompiled.cfg" &&
        cmp -s -- "$work/config/opensips.cfg" "$work/recompiled.cfg" ||
        die 'Node Agent did not preserve the required capabilities when recompiling the installed profile'
fi
cli_directory=/opt/luminor/sbc/bin
if [[ -f $work/alpha/bin/luminorctl ]]; then
    install -d -m 0755 -- "$cli_directory"
    ln -sT -- ../alpha/current/bin/luminorctl "$cli_directory/luminorctl"
    "$cli_directory/luminorctl" version
fi
if [[ -f $work/alpha/frontend.env ]]; then
    ln -sT -- ../alpha/current/bin/luminor-config-deploy "$cli_directory/luminor-config-deploy"
fi
if ((support_bundle)); then
    bash "$work/$support_dir/install-host.sh" install "$work/$support_dir" \
        "$support_management" "$support_source" "$support_action"
fi
if [[ -d $banner_dir ]]; then
    banner_config=/etc/luminor/sbc/banner.conf
    banner_profile=/etc/profile.d/99-luminor-banner.sh
    if [[ ! -e $banner_config && ! -L $banner_config ]]; then
        install -o root -g root -m 0644 -- "$banner_dir/banner.conf" "$banner_config"
    fi
    if [[ ! -e $banner_profile && ! -L $banner_profile ]]; then
        install -o root -g root -m 0644 -- "$banner_dir/99-luminor-banner.sh" "$banner_profile"
    fi
fi
printf 'Luminor SBC v0.1.0 installed (%s).\n' "$release"
