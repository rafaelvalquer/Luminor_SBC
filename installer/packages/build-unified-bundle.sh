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
for package in "${deb_files[@]}"; do
    [[ -f $package && ! -L $package ]]
    name=$(dpkg-deb -f "$package" Package)
    case $name in
        htop|sngrep)
            if [[ ${diagnostics[$name]+seen} || ${package##*/} != "${name}_"*_amd64.deb ||
                  $(dpkg-deb -f "$package" Architecture) != amd64 ]]; then
                printf 'Invalid or duplicate AMD64 diagnostic package: %s\n' "$name" >&2
                exit 1
            fi
            diagnostics[$name]=1
            ;;
    esac
done
for name in htop sngrep; do
    if [[ ! ${diagnostics[$name]+seen} ]]; then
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
install -m 0755 -- "$repo/lab/install-alpha-console.sh" "$output/lab/"
(cd "$output/packages" && sha256sum -- *.deb >SHA256SUMS)
(cd "$output" && sha256sum -- alpha.tar.gz packages/SHA256SUMS installer/install.sh \
    installer/install-telemetry.sh installer/preflight.sh lab/install-alpha-console.sh >SHA256SUMS)
sha256sum -- "$output/SHA256SUMS"
