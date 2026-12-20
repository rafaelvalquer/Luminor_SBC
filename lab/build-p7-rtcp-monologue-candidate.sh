#!/usr/bin/env bash
# Build the isolated P7 candidate from the verified vendor source.
set -Eeuo pipefail
umask 077
if [[ $# -lt 2 || $# -gt 3 || ( $# == 3 && $3 != --sanitizers && $3 != --ubsan ) ]]; then
    echo "Usage: $0 SOURCE_ARCHIVE NEW_OUTPUT [--sanitizers|--ubsan]" >&2
    exit 2
fi
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
archive=$(realpath -e -- "$1")
out=$(realpath -m -- "$2")
printf '%s  %s\n' c9f867e2211b34737621d029d187c6cddec030e36dddc5276d575a18b3221d4f "$archive" |
    sha256sum -c --strict
mkdir -- "$out"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
tar -xzf "$archive" -C "$work" --no-same-owner --strip-components=1
cd -- "$work"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-observe-rtcp-monologues.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-rtcp-lifecycle-receipts.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-rtcp-media-epochs.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-homer-unix-datagrams.patch"
makefiles=()
transcoding=yes
if [[ $# == 3 ]]; then
    export DEB_BUILD_MAINT_OPTIONS=optimize=-lto
    sanitizers=undefined
    link_mode=
    if [[ $3 == --sanitizers ]]; then
        # The relay profile exercises the changed paths without the FFmpeg loader graph.
        transcoding=no
        sanitizers=address,undefined
        link_mode=-no-pie
    fi
    cat > "$work/sanitize.mk" <<MAKE
rtcp.o homer.o main.o call_interfaces.strhash.o: CFLAGS += -fsanitize=$sanitizers -fno-sanitize-recover=all -fno-omit-frame-pointer
LDFLAGS += -fsanitize=$sanitizers $link_mode
MAKE
    makefiles=(-f Makefile -f "$work/sanitize.mk")
fi
if ! make -C daemon "${makefiles[@]}" -j2 RTPENGINE_VERSION=12.5.1.31 with_transcoding="$transcoding" rtpengine \
        > "$out/build.log" 2>&1; then
    tail -n 30 "$out/build.log" >&2
    exit 1
fi
install -m 0755 daemon/rtpengine "$out/rtpengine"
(cd "$out" && sha256sum rtpengine) | tee "$out/SHA256SUMS"
