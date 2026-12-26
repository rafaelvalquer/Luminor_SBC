#!/usr/bin/env bash
set -euo pipefail
umask 077

[[ $# == 3 ]] || {
    printf 'Uso: %s RUNTIME_REFERENCIA BUILD_P6 SAIDA_NOVA\n' "$0" >&2
    exit 2
}
base=$(realpath -e -- "$1")
build=$(realpath -e -- "$2")
out=$(realpath -m -- "$3")
[[ -x $base/bin/opensips && -x $build/rtpengine && -d $build/lib ]]
[[ $out != "$base" && $out != "$base/"* && $out != "$build" && $out != "$build/"* ]]
binary_sha=0a02fa75827b4ee926fbe13917c7f76eb2c1aa66ce5be0c65e1e16d927a17c82
manifest_sha=3ffc1422c71750eec1e3e3ee9e0624d9390efcfc4a5b88ac0415e9397559ca84
(
    cd -- "$build"
    printf '%s  %s\n%s  %s\n' "$manifest_sha" manifest.sha256 "$binary_sha" rtpengine |
        sha256sum --check --strict --quiet
    sha256sum --check --strict --quiet manifest.sha256
)
(cd -- "$base" && sha256sum --check --strict --quiet SHA256SUMS)

mkdir -- "$out"
cp -a -- "$base/." "$out/"
cp --remove-destination -- "$build/rtpengine" "$out/bin/rtpengine"
cp -a --remove-destination -- "$build/lib/." "$out/lib/"
sha256sum -- "$base/SHA256SUMS" "$build/manifest.sha256" "$out/bin/opensips" "$out/bin/rtpengine" \
    > "$out/COMPONENTS.sha256"
(
    cd -- "$out"
    find -L bin lib modules engines lab -type f -print0 | LC_ALL=C sort -z |
        xargs -0 sha256sum > SHA256SUMS
    sha256sum --check --strict --quiet SHA256SUMS
    sha256sum -- SHA256SUMS COMPONENTS.sha256
)
