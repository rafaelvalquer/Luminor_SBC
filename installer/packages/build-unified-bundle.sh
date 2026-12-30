#!/usr/bin/env bash
# Assemble a distribution directory from the Alpha archive and pinned packages.
set -euo pipefail
umask 077
export LC_ALL=C
[[ $# == 3 ]] || { echo 'Usage: build-unified-bundle.sh ALPHA_TAR_GZ PACKAGE_DIR OUTPUT_DIR' >&2; exit 2; }
alpha=$(realpath -e -- "$1")
packages=$(realpath -e -- "$2")
output=$(realpath -m -- "$3")
repo=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
[[ -f $alpha && -d $packages && ! -e $output && ! -L $output ]]
deb_files=("$packages/"*.deb)
declare -A diagnostics=()
declare -A found=()
core=(opensips opensips-auth-modules luminor-sbc-config luminor-sbc-opensips-modules luminor-sbc-rtpengine luminor-sbc-cdr-spool luminor-sbc-sip-trace)
tls=(opensips-tls-module opensips-tls-openssl-module opensips-tlsmgm-module)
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
postgres_count=0
if [[ ${found[opensips-postgres-module]+seen} != ${found[postgresql-client]+seen} ]]; then
    printf 'OpenSIPS PostgreSQL packages must include both the driver and the PostgreSQL client metapackage\n' >&2
    exit 1
fi
if [[ ${found[opensips-postgres-module]+seen} ]]; then
    postgres_client_deb=${found[postgresql-client]}
    [[ $(dpkg-deb -f "$postgres_client_deb" Version) == 17+278+deb13u1 &&
       $(dpkg-deb -f "$postgres_client_deb" Architecture) == all &&
       $(dpkg-deb -f "$postgres_client_deb" Depends) == postgresql-client-17 ]] || {
        printf 'PostgreSQL client metapackage must match the Debian 13 PostgreSQL 17 release\n' >&2
        exit 1
    }
    postgres_deb=${found[opensips-postgres-module]}
    opensips_version=$(dpkg-deb -f "${found[opensips]}" Version)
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
    postgres_count=2
fi
if ((${#found[@]} != ${#core[@]} + ${#diagnostics[@]} + tls_count + postgres_count)); then
    printf 'Unexpected Debian package inventory\n' >&2
    exit 1
fi
for name in "${!diagnostics[@]}"; do
    if [[ ! ${found[$name]+seen} ]]; then
        printf 'Missing Debian diagnostic package: %s\n' "$name" >&2
        exit 1
    fi
done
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
(cd "$output/packages" && sha256sum -- *.deb >SHA256SUMS)
(cd "$output" && sha256sum -- alpha.tar.gz packages/SHA256SUMS installer/install.sh \
    installer/install-telemetry.sh installer/preflight.sh installer/diagnostics-packages.txt lab/install-alpha-console.sh >SHA256SUMS)
sha256sum -- "$output/SHA256SUMS"
