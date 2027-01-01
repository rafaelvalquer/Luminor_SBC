#!/usr/bin/env bash
# Package a prebuilt Linux amd64 CDR spool and its opt-in systemd unit.
set -euo pipefail
[[ $# == 3 && $2 =~ ^[0-9][0-9a-z.+:~\-]*$ ]] || {
    echo 'Usage: build-cdr-spool-deb.sh LINUX_AMD64_BINARY VERSION OUTPUT_DIRECTORY' >&2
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
Package: luminor-sbc-cdr-spool
Version: $version
Architecture: amd64
Maintainer: Luminor SBC
Depends: systemd
Description: Luminor SBC durable CDR collector and private metrics socket
EOF
if formats=$(timeout 3s "$binary" routing-journal-formats 2>/dev/null) && [[ $formats == 'r1 r2' ]]; then
    sed -i '/^Description:/i X-Luminor-Routing-Journal: r2' "$stage/DEBIAN/control"
    if evaluation=$(timeout 3s "$binary" routing-evaluation-format 2>/dev/null) && [[ $evaluation == r3 ]]; then
        sed -i '/^Description:/i X-Luminor-Routing-Evaluation: r3' "$stage/DEBIAN/control"
    fi
fi
if affinity=$(timeout 3s "$binary" routing-relay-affinity-format 2>/dev/null) && [[ $affinity == r4 ]]; then
    sed -i '/^Description:/i X-Luminor-Routing-Relay-Affinity: r4' "$stage/DEBIAN/control"
fi
if media=$(timeout 3s "$binary" media-observation-format 2>/dev/null) && [[ $media == m3 ]]; then
    sed -i '/^Description:/i X-Luminor-Media-Observation: m3' "$stage/DEBIAN/control"
fi
if refusal=$(timeout 3s "$binary" media-offer-refusal-format 2>/dev/null) && [[ $refusal == mf1 ]]; then
    sed -i '/^Description:/i X-Luminor-Media-Offer-Refusal: mf1' "$stage/DEBIAN/control"
fi
if numbers=$(timeout 3s "$binary" cdr-number-format 2>/dev/null) && [[ $numbers == v1 ]]; then
    sed -i '/^Description:/i X-Luminor-CDR-Numbers: v1' "$stage/DEBIAN/control"
fi
install -Dm0755 "$binary" "$stage/opt/luminor/sbc/bin/luminor-cdr-spool"
install -Dm0644 "$repo/infrastructure/systemd/luminor-sbc-cdr-spool.service" \
    "$stage/usr/lib/systemd/system/luminor-sbc-cdr-spool.service"
for unit in luminor-sbc-rtcp-admission.service luminor-sbc-rtcp-capture.service; do
    install -Dm0644 "$repo/infrastructure/systemd/$unit" "$stage/usr/lib/systemd/system/$unit"
done
install -Dm0644 "$repo/infrastructure/sysusers/luminor-sbc-cdr.conf" \
    "$stage/usr/lib/sysusers.d/luminor-sbc-cdr.conf"
install -Dm0644 "$repo/infrastructure/systemd/luminor-sbc-cdr-metrics.conf" \
    "$stage/usr/share/luminor/sbc/luminor-sbc-cdr-metrics.conf"
install -Dm0644 "$repo/database/migrations/00008_cdr_spool.sql" \
    "$stage/usr/share/luminor/sbc/migrations/00008_cdr_spool.sql"
notice=$stage/usr/share/doc/luminor-sbc-cdr-spool/copyright
install -Dm0644 "$repo/installer/packages/luminor-own-copyright.txt" "$notice"
python3 "$repo/installer/packages/write-go-license-notices.py" "$binary" >>"$notice"
cat >"$stage/DEBIAN/postinst" <<'POSTINST'
#!/bin/sh
set -eu
if [ "$1" = configure ]; then
    systemd-sysusers /usr/lib/sysusers.d/luminor-sbc-cdr.conf
fi
POSTINST
chmod 0755 "$stage/DEBIAN/postinst"
dpkg-deb --root-owner-group --build "$stage" "$out/luminor-sbc-cdr-spool_${version}_amd64.deb"
