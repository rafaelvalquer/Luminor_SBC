#!/usr/bin/env bash
# Construct and validate a runtime config with the patched modules searched first.
set -euo pipefail
umask 077

mode=${1:-}
config=${2:-}
destination=${3:-}
case "$mode" in
    --check) (( $# == 2 )) || exit 2 ;;
    --prepare) (( $# == 3 )) || exit 2 ;;
    *) echo 'Usage: opensips-runtime.sh --check CONFIG | --prepare CONFIG OUTPUT' >&2; exit 2 ;;
esac

patched=${LUMINOR_PATCHED_MODULE_DIR:-/usr/lib/luminor/sbc/opensips/modules}
manifest=${LUMINOR_MODULES_MANIFEST:-}
if [[ -z $manifest ]]; then
    manifest=$patched/module-sha256.txt
    if [[ ! -e $manifest ]]; then
        manifest=/usr/share/doc/luminor-sbc-opensips-modules/module-sha256.txt
    fi
fi
stock=/usr/lib/x86_64-linux-gnu/opensips/modules
[[ $patched =~ ^/[A-Za-z0-9_./-]+$ ]] || exit 69
[[ -r $patched/tm.so && -r $patched/rtp_relay.so && -r $patched/b2b_logic.so ]] || {
    echo 'The Luminor OpenSIPS modules are required' >&2
    exit 69
}
(cd -- "$patched" && sha256sum --check --strict --status -- "$manifest") || {
    echo 'The Luminor OpenSIPS module checksum did not match' >&2
    exit 69
}

if [[ $mode == --prepare ]]; then
    temporary=$(mktemp -- "$(dirname -- "$destination")/.opensips-runtime.XXXXXXXX")
else
    temporary=$(mktemp)
fi
trap 'rm -f -- "$temporary"' EXIT
{
    printf 'mpath="%s/"\nmpath="%s/"\n' "${patched%/}" "$stock"
    cat -- "$config"
} > "$temporary"

# Recovered configurations may already have an mpath before the artifact.
requirement=$(sed -n '/^# luminor-requires:/p' "$temporary")
case "$requirement" in
    '# luminor-requires: retry-caller-id-v1')
        release_manifest=$(dirname -- "$0")/retry-caller-id-v1.sha256
        if ! (cd -- "$patched" && sha256sum -- tm.so b2b_entities.so b2b_logic.so rtp_relay.so rtpengine.so) |
             cmp -s -- "$release_manifest" -; then
            echo 'Caller ID by retry requires the exact OpenSIPS modules matched to this configuration package' >&2
            exit 69
        fi
        ;;
    '# luminor-requires:'*)
        echo 'Unsupported Luminor OpenSIPS capability' >&2
        exit 69
        ;;
esac
/usr/sbin/opensips -C -f "$temporary"
if [[ $mode == --prepare ]]; then
    mv -fT -- "$temporary" "$destination"
fi
