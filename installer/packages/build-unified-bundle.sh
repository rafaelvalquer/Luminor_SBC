#!/usr/bin/env bash
# Assemble a distribution directory from the Alpha archive and pinned packages.
set -euo pipefail
umask 077
export LC_ALL=C
with_support=1
if [[ ${1:-} == --without-support-ssh ]]; then
    with_support=0
    shift
fi
[[ $# == 3 || $# == 4 ]] || {
    echo 'Usage: build-unified-bundle.sh [--without-support-ssh] ALPHA_TAR_GZ PACKAGE_DIR OUTPUT_DIR [REGISTRANT_SOURCE_TAR_GZ]' >&2
    exit 2
}
alpha=$(realpath -e -- "$1")
packages=$(realpath -e -- "$2")
output=$(realpath -m -- "$3")
registrant_source=${4:-}
repo=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
[[ -f $alpha && -d $packages && ! -e $output && ! -L $output ]]
deb_files=("$packages/"*.deb)
declare -A diagnostics=()
declare -A found=()
core=(opensips opensips-auth-modules luminor-sbc-config luminor-sbc-opensips-modules luminor-sbc-rtpengine luminor-sbc-cdr-spool luminor-sbc-sip-trace)
tls=(opensips-tls-module opensips-tls-openssl-module opensips-tlsmgm-module)
support_packages=()
support_artifacts=()
support_dir=installer/support-ssh
if ((with_support)); then
    support_packages=(openssh-server openssh-client openssh-sftp-server libedit2 libfido2-1 libcbor0.10
        libwrap0 libwtmpdb0 lsb-base runit-helper libtext-charwidth-perl libtext-wrapi18n-perl sensible-utils
        ucf libpam0g libpam-modules libpam-modules-bin libpam-runtime)
    support_artifacts=("$support_dir/SHA256SUMS" "$support_dir/install-host.sh")
    [[ -f $repo/$support_dir/install-host.sh && ! -L $repo/$support_dir/install-host.sh ]]
fi
catalog=$(tr -d '\r' <"$repo/installer/diagnostics-packages.txt")
while IFS= read -r entry; do
    [[ $entry =~ ^([a-z0-9][a-z0-9+.-]+)\ [a-zA-Z0-9][a-zA-Z0-9+._-]+$ ]]
    name=${BASH_REMATCH[1]}
    [[ ! ${diagnostics[$name]+seen} ]]
    diagnostics[$name]=1
done <<<"$catalog"
for package in "${deb_files[@]}"; do
    [[ -f $package && ! -L $package ]]
    name=$(dpkg-deb -f "$package" Package)
    if [[ ! $name =~ ^[a-z0-9][a-z0-9+.-]+$ || ${found[$name]+seen} ]]; then
        printf 'Invalid or duplicate Debian package: %s\n' "$name" >&2
        exit 1
    fi
    if [[ ${diagnostics[$name]+seen} ]]; then
        arch=$(dpkg-deb -f "$package" Architecture)
        if [[ ${package##*/} != "${name}_"*_"${arch}.deb" ||
              ( $arch != amd64 && $arch != all ) ]]; then
            printf 'Invalid or duplicate diagnostic package: %s\n' "$name" >&2
            exit 1
        fi
    fi
    found[$name]=$package
done
for name in "${core[@]}"; do
    if [[ ! ${found[$name]+seen} ]]; then
        printf 'Missing SBC package: %s\n' "$name" >&2
        exit 1
    fi
done
tls_count=0
for name in "${tls[@]}"; do
    if [[ ${found[$name]+seen} ]]; then tls_count=$((tls_count + 1)); fi
done
if ((tls_count != 0 && tls_count != ${#tls[@]})); then
    printf 'OpenSIPS TLS packages must be supplied as a complete set\n' >&2
    exit 1
fi
registrant_packages=(opensips-postgres-module postgresql-client libnss-systemd)
registrant_artifacts=()
postgres_count=0
for name in "${registrant_packages[@]}"; do
    if [[ ${found[$name]+seen} ]]; then postgres_count=$((postgres_count + 1)); fi
done
if ((postgres_count || $# == 4)); then
    if ((postgres_count != ${#registrant_packages[@]})) || [[ ! -f $registrant_source || -L $registrant_source ]]; then
        printf 'REGISTER distribution requires the driver, PostgreSQL client, libnss-systemd and upstream source tarball\n' >&2
        exit 1
    fi
    if [[ ! -s $repo/installer/registrant.py || ! -f $repo/installer/registrant.py || -L $repo/installer/registrant.py ]]; then
        printf 'REGISTER distribution requires a regular installer/registrant.py\n' >&2
        exit 1
    fi
    opensips_version=$(dpkg-deb -f "${found[opensips]}" Version)
    case "$opensips_version" in
        3.6.10-1) expected_source_digest=3c1efc45ba181eda6a4e65cb9fb74eb9d9b12872f29ef95ffa615b05dd83dbce ;;
        3.6.11-1) expected_source_digest=03eef82f12fabb906306380df54772562c7c58aa7c7a8d4f2be68f9778d26ee3 ;;
        *)
            printf 'REGISTER schemas require OpenSIPS 3.6.10-1 or 3.6.11-1\n' >&2
            exit 1
            ;;
    esac
    source_digest=$(sha256sum <"$registrant_source")
    if [[ ${source_digest%% *} != "$expected_source_digest" ]]; then
        printf 'REGISTER requires the verified source tarball for OpenSIPS %s\n' "$opensips_version" >&2
        exit 1
    fi
    registrant_artifacts=(installer/registrant.py installer/registrant/standard-create.sql installer/registrant/registrant-create.sql)
    nss_deb=${found[libnss-systemd]}
    nss_version=$(dpkg-deb -f "$nss_deb" Version)
    nss_dependencies=$(dpkg-deb -f "$nss_deb" Depends | tr ',' '\n' |
        sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
    if [[ $(dpkg-deb -f "$nss_deb" Architecture) != amd64 ||
          $(grep -Fxc -- "systemd (= $nss_version)" <<< "$nss_dependencies") != 1 ]] ||
       ! dpkg-deb -c "$nss_deb" | awk '
           $6 == "./usr/lib/x86_64-linux-gnu/libnss_systemd.so.2" {
               if ($1 !~ /^-/ || $3 <= 0 || NF != 6) invalid = 1
               entries++
           }
           END {exit (invalid || entries != 1)}
       '; then
        printf 'REGISTER libnss-systemd must be amd64, pin systemd exactly and contain libnss_systemd.so.2\n' >&2
        exit 1
    fi
    postgres_client_deb=${found[postgresql-client]}
    [[ $(dpkg-deb -f "$postgres_client_deb" Version) == 17+278+deb13u1 &&
       $(dpkg-deb -f "$postgres_client_deb" Architecture) == all &&
       $(dpkg-deb -f "$postgres_client_deb" Depends) == postgresql-client-17 ]] || {
        printf 'PostgreSQL client metapackage must match the Debian 13 PostgreSQL 17 release\n' >&2
        exit 1
    }
    postgres_deb=${found[opensips-postgres-module]}
    dependencies=$(dpkg-deb -f "$postgres_deb" Depends | tr ',' '\n' |
        sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
    if [[ $(dpkg-deb -f "$postgres_deb" Version) != "$opensips_version" ||
          $(dpkg-deb -f "$postgres_deb" Architecture) != amd64 ||
          $(grep -Fxc -- "opensips (= $opensips_version)" <<< "$dependencies") != 1 ]] ||
       ! dpkg-deb -c "$postgres_deb" | awk '
           $6 == "./usr/lib/x86_64-linux-gnu/opensips/modules/db_postgres.so" {
               if ($1 !~ /^-/ || $3 <= 0 || NF != 6) invalid = 1
               entries++
           }
           END {exit (invalid || entries != 1)}
       '; then
        printf 'OpenSIPS PostgreSQL package must match the amd64 core and contain db_postgres.so\n' >&2
        exit 1
    fi
fi
for name in "${support_packages[@]}"; do
    if [[ ! ${found[$name]+seen} ]]; then
        printf 'Missing Debian support SSH package: %s\n' "$name" >&2
        exit 1
    fi
    package=${found[$name]}
    arch=$(dpkg-deb -f "$package" Architecture)
    case $name in
        lsb-base|runit-helper|libtext-wrapi18n-perl|sensible-utils|ucf|libpam-runtime) expected_arch=all ;;
        *) expected_arch=amd64 ;;
    esac
    if [[ $arch != "$expected_arch" || ${package##*/} != "${name}_"*_"${arch}.deb" ]]; then
        printf 'Invalid Debian support SSH package: %s\n' "$name" >&2
        exit 1
    fi
done
if ((with_support)); then
    ssh_version=$(dpkg-deb -f "${found[openssh-server]}" Version)
    for name in openssh-client openssh-sftp-server; do
        [[ $(dpkg-deb -f "${found[$name]}" Version) == "$ssh_version" ]] ||
            { echo 'OpenSSH server, client and SFTP versions must match' >&2; exit 1; }
    done
    pam_version=$(dpkg-deb -f "${found[libpam0g]}" Version)
    for name in libpam-modules libpam-modules-bin libpam-runtime; do
        [[ $(dpkg-deb -f "${found[$name]}" Version) == "$pam_version" ]] ||
            { echo 'PAM package versions must match' >&2; exit 1; }
    done
fi
if ((${#found[@]} != ${#core[@]} + ${#diagnostics[@]} + tls_count + postgres_count + ${#support_packages[@]})); then
    printf 'Unexpected Debian package inventory\n' >&2
    exit 1
fi
for name in "${!diagnostics[@]}"; do
    if [[ ! ${found[$name]+seen} ]]; then
        printf 'Missing Debian diagnostic package: %s\n' "$name" >&2
        exit 1
    fi
done
if ((with_support)); then
    build_support=$(mktemp -d)
    trap 'rm -rf -- "$build_support"' EXIT
    bash "$repo/$support_dir/build-debian.sh" "$build_support"
fi
mkdir -m 0700 -- "$output"
install -d "$output/packages" "$output/installer" "$output/lab"
install -m 0600 -- "$alpha" "$output/alpha.tar.gz"
for package in "${deb_files[@]}"; do
    install -m 0600 -- "$package" "$output/packages/"
done
install -m 0755 -- "$repo/installer/install-v0.1.sh" "$repo/installer/install-telemetry.sh" \
    "$repo/installer/install.sh" "$repo/installer/preflight.sh" "$output/installer/"
printf '%s\n' "$catalog" >"$output/installer/diagnostics-packages.txt"
install -m 0755 -- "$repo/lab/install-alpha-console.sh" "$output/lab/"
if ((with_support)); then
    install -d -m 0700 "$output/$support_dir"
    install -m 0755 -- "$build_support/luminor-support-ssh" "$repo/$support_dir/install-host.sh" "$output/$support_dir/"
    install -m 0600 -- "$build_support/"{SHA256SUMS,pam_luminor_support.so,luminor-support-sshd,sshd_config.example,authority.pem} \
        "$output/$support_dir/"
fi
if ((postgres_count)); then
    install -d -m 0700 "$output/installer/registrant"
    install -m 0600 -- "$repo/installer/registrant.py" "$output/installer/"
    for schema in standard-create.sql registrant-create.sql; do
        tar -xOzf "$registrant_source" -- "opensips-${opensips_version%-*}/scripts/postgres/$schema" >"$output/installer/registrant/$schema"
    done
fi
(cd "$output/packages" && sha256sum -- *.deb >SHA256SUMS)
(cd "$output" && sha256sum -- alpha.tar.gz packages/SHA256SUMS installer/install.sh \
    installer/install-telemetry.sh installer/preflight.sh installer/diagnostics-packages.txt lab/install-alpha-console.sh \
    "${registrant_artifacts[@]}" "${support_artifacts[@]}" >SHA256SUMS)
sha256sum -- "$output/SHA256SUMS"
