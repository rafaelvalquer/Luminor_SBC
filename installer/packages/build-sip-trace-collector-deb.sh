#!/usr/bin/env bash
# Package a prebuilt Linux amd64 collector and its opt-in systemd unit.
set -euo pipefail
[[ $# == 3 && $2 =~ ^[0-9][0-9a-z.+:~\-]*$ ]] || {
    echo 'Usage: build-sip-trace-deb.sh LINUX_AMD64_BINARY VERSION OUTPUT_DIRECTORY' >&2
    exit 2
}
binary=$(realpath -e -- "$1")
version=$2
out=$(realpath -e -- "$3")
repo=$(cd -- "$(dirname -- "$0")/../.." && pwd)
LC_ALL=C readelf -h "$binary" | grep -Eq 'Machine:[[:space:]]+Advanced Micro Devices X86-64'
stage=$(mktemp -d)
chmod 0755 "$stage"
trap 'rm -rf -- "$stage"' EXIT
install -d -m0755 "$stage/DEBIAN"
cat >"$stage/DEBIAN/control" <<EOF
Package: luminor-sbc-sip-trace
Version: $version
Architecture: amd64
Maintainer: Luminor SBC
Depends: systemd
Description: Luminor SBC private SIP Ladder metadata collector
EOF
install -Dm0755 "$binary" "$stage/opt/luminor/sbc/bin/luminor-sip-trace-collector"
install -Dm0644 "$repo/infrastructure/systemd/luminor-sbc-sip-trace.service" \
    "$stage/usr/lib/systemd/system/luminor-sbc-sip-trace.service"
install -Dm0644 "$repo/database/migrations/00009_sip_trace.sql" \
    "$stage/usr/share/luminor/sbc/migrations/00009_sip_trace.sql"
dpkg-deb --root-owner-group --build "$stage" "$out/luminor-sbc-sip-trace_${version}_amd64.deb"
