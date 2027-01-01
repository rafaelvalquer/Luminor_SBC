#!/usr/bin/env bash
# Package the Luminor daemon separately from the vendor-owned RTPengine files.
set -euo pipefail
export LC_ALL=C
umask 022

if [[ $# != 3 && ( $# != 4 || ( $4 != --rtcp-w2 && $4 != --rtcp-w2-deferred && $4 != --rtcp-w2-standard && $4 != --rtcp-w2-standard-pcma && $4 != --rtcp-w2-standard-pcma-ports ) ) ]] ||
   [[ ! ${1:-} =~ ^[0-9][A-Za-z0-9.+~-]*$ ]]; then
    printf 'Usage: bash %s DEBIAN_VERSION DEBIAN_SECURITY_DSC NEW_OUTPUT_DIR [--rtcp-w2|--rtcp-w2-deferred|--rtcp-w2-standard|--rtcp-w2-standard-pcma|--rtcp-w2-standard-pcma-ports]\n' "$0" >&2
    exit 2
fi
if [[ ${LUMINOR_LAB_FIXED_G722:-0} != 0 ]]; then
    echo 'Experimental fixed G.722 builds are for the isolated lab only.' >&2
    exit 2
fi
version=$1
if [[ $version == *+w2deferred* || $version == *+w2pcma* ]]; then
    echo 'Pass a base Debian version outside the reserved W2 package suffixes.' >&2
    exit 2
fi
capability=negotiated-v2
build_mode=${4:-}
standard_affinity=0
pcma_bridge=0
pcma_remote_ports=0
case $build_mode in
    --rtcp-w2-standard-pcma) pcma_bridge=1; version+=+w2pcma1 ;;
    --rtcp-w2-standard-pcma-ports) pcma_bridge=1; pcma_remote_ports=1; version+=+w2pcma2 ;;
esac
if [[ $build_mode == --rtcp-w2-standard || $pcma_bridge == 1 ]]; then
    if [[ ${LUMINOR_RTPENGINE_NEGOTIATED_V5:-0} != 1 ]]; then
        echo 'Standard/W2 affinity requires negotiated-v5.' >&2
        exit 2
    fi
    standard_affinity=1
    build_mode=--rtcp-w2-deferred
fi
if [[ $build_mode == --rtcp-w2-deferred ]]; then
    if ((standard_affinity)); then
        version+=+w2deferred5
        capability=negotiated-v5
    elif [[ ${LUMINOR_RTPENGINE_NEGOTIATED_V5:-0} == 1 ]]; then
        version+=+w2deferred4
        capability=negotiated-v5
    elif [[ ${LUMINOR_RTPENGINE_NEGOTIATED_V4:-0} == 1 ]]; then
        version+=+w2deferred3
        capability=negotiated-v4
    elif [[ ${LUMINOR_RTPENGINE_NEGOTIATED_V3:-0} == 1 ]]; then
        version+=+w2deferred2
        capability=negotiated-v3
    else
        version+=+w2deferred1
    fi
fi
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
archive=$(realpath -e -- "$2")
[[ $archive == *.dsc ]] ||
    { echo 'Packaging requires the authenticated RTPengine Debian security .dsc' >&2; exit 2; }
mkdir -- "$3"
output=$(cd -- "$3" && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

build_args=()
if [[ $build_mode ]]; then build_args+=("$build_mode"); fi
LUMINOR_RTPENGINE_W2_PCMA_BRIDGE="$pcma_bridge" \
    LUMINOR_RTPENGINE_W2_PCMA_REMOTE_PORTS="$pcma_remote_ports" \
    bash "$root/lab/build-p2-rtpengine-candidate.sh" "$archive" "$work/build" "${build_args[@]}"
stage=$work/package
binary=$stage/usr/lib/luminor/sbc/rtpengine/rtpengine
doc=$stage/usr/share/doc/luminor-sbc-rtpengine
install -d -m 0755 "$stage/DEBIAN" "$doc"
install -Dm0755 "$work/build/rtpengine" "$binary"
install -m 0644 "$work/build/SHA256SUMS" "${binary%/*}/SHA256SUMS"
install -m 0644 "$work/build/source/LICENSE" "$doc/LICENSE"
debian_source=$doc/debian-source
install -d -m 0755 "$debian_source"
install -m 0644 "$archive" "$debian_source/rtpengine_12.5.1.31-1+deb13u1.dsc"
install -m 0644 "$work/build/source/debian/"{changelog,copyright} "$debian_source/"
cp -a -- "$work/build/source/debian/patches" "$debian_source/"
for source_patch in "$root/engines/rtpengine/patches/12.5.1.31-"*.patch; do
    if [[ $source_patch == */12.5.1.31-project-pcma-bridge.patch && $pcma_bridge == 0 ]]; then
        continue
    fi
    if [[ $capability != negotiated-v5 && ( $source_patch == */12.5.1.31-order-w2-timed-rtp-output.patch ||
        $source_patch == */12.5.1.31-preserve-rtcp-mux-on-deferred-sdp.patch ) ]]; then
        continue
    fi
    install -m 0644 "$source_patch" "$doc/"
done
if ((pcma_remote_ports)); then
    install -m 0644 "$root/lab/patches/12.5.1.31-w2-pcma-remote-ports-lab.patch" "$doc/"
fi

cd -- "$work"
mkdir debian
printf 'Source: luminor-sbc-rtpengine\n\nPackage: luminor-sbc-rtpengine\nArchitecture: amd64\n' > debian/control
libraries=$(dpkg-shlibdeps -O -e"$binary" | sed -n 's/^shlibs:Depends=//p')
[[ -n $libraries ]] || { echo 'RTPengine library dependency list is empty' >&2; exit 1; }
cat > "$stage/DEBIAN/control" <<CONTROL
Package: luminor-sbc-rtpengine
Version: $version
Architecture: amd64
Section: net
Priority: optional
Maintainer: Luminor Software <maintainer@luminor.invalid>
Depends: rtpengine-daemon (= 12.5.1.31-1+deb13u1), $libraries
Description: RTPengine daemon with negotiated payload filtering for Luminor SBC
 The daemon and patches are installed separately from the Debian RTPengine.
CONTROL

if [[ $build_mode == --rtcp-w2 || $build_mode == --rtcp-w2-deferred ]]; then
    sed -i '/^Description:/i X-Luminor-RTCP-W2: unix-monologues-v1' "$stage/DEBIAN/control"
fi
if [[ $build_mode == --rtcp-w2-deferred ]]; then
    sed -i '/^Description:/i X-Luminor-RTCP-W2-Deferred: sip-ng-receipts-v1' "$stage/DEBIAN/control"
    sed -i "/^Description:/i X-Luminor-W2-Fixed-Codecs: $capability" "$stage/DEBIAN/control"
fi
if ((standard_affinity)); then
    sed -i '/^Description:/i X-Luminor-W2-Media-Affinity: w2-standard-affinity-v1' "$stage/DEBIAN/control"
fi

package="luminor-sbc-rtpengine_${version}_amd64.deb"
dpkg-deb --root-owner-group --build "$stage" "$output/$package"
(cd -- "$output" && sha256sum -- "$package" > SHA256SUMS)
