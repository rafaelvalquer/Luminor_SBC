#!/usr/bin/env bash
# Check the installed pair before either engine starts.
set -euo pipefail
export LC_ALL=C

die() { printf 'RTCP W2 deferred runtime: %s\n' "$*" >&2; exit 69; }

root=/usr/lib/luminor/sbc
manifest=$root/rtcp-w2-deferred-pair-v1.manifest
[[ -f $manifest && $(realpath -e -- "$manifest") == "$manifest" ]] ||
    die 'missing or invalid installed pair manifest'

version=$(dpkg-query -W -f='${Version}' luminor-sbc-config) ||
    die 'missing Luminor configuration package'
[[ $version == *+w2deferred[12345] ]] || die 'unexpected installed configuration version'
affinity=
if [[ $version == *+w2deferred5 ]]; then affinity=w2-standard-affinity-v1; fi
for package in luminor-sbc-config luminor-sbc-opensips-modules luminor-sbc-rtpengine; do
    installed=$(dpkg-query -W -f='${db:Status-Status} ${db:Status-Eflag} ${Version}' "$package") ||
        die "missing installed package $package"
    [[ $installed == "installed ok $version" ]] ||
        die "installed package $package does not match the approved pair"
    codec=$(dpkg-query -W -f='${X-Luminor-W2-Fixed-Codecs}' "$package") ||
        die "missing installed codec capability for $package"
    case "$version:$codec" in
        *+w2deferred1:|*+w2deferred1:negotiated-v[12]|*+w2deferred2:negotiated-v3|*+w2deferred3:negotiated-v4|*+w2deferred[45]:negotiated-v5) ;;
        *) die "installed codec capability for $package does not match the release version" ;;
    esac
    installed_affinity=$(dpkg-query -W -f='${X-Luminor-W2-Media-Affinity}' "$package") ||
        die "could not read media affinity for $package"
    [[ $installed_affinity == "$affinity" ]] || die "installed media affinity for $package does not match the pair version"
done

mapfile -t header < <(head -n 5 "$manifest")
[[ ${#header[@]} == 5 &&
   ${header[0]} == schema=sip-ng-receipts-v1 &&
   ${header[1]} == "opensips_version=$version" &&
   ${header[2]} == "rtpengine_version=$version" &&
   ${header[3]} =~ ^opensips_deb_sha256=[0-9a-f]{64}$ &&
   ${header[4]} =~ ^rtpengine_deb_sha256=[0-9a-f]{64}$ ]] ||
    die 'invalid installed pair manifest header'

artifacts=(opensips/opensips opensips/modules/tm.so opensips/modules/b2b_entities.so
    opensips/modules/b2b_logic.so opensips/modules/rtp_relay.so opensips/modules/rtpengine.so
    rtpengine/rtpengine)
for artifact in "${artifacts[@]}"; do
    path=$root/$artifact
    [[ -f $path && $(realpath -e -- "$path") == "$path" ]] ||
        die "invalid installed artifact path: $artifact"
done
[[ -x $root/opensips/opensips && -x $root/rtpengine/rtpengine ]] ||
    die 'the approved engines must be executable'
if ! {
    printf '%s\n' "${header[@]}"
    cd -- "$root" && sha256sum -- "${artifacts[@]}"
} | cmp -s -- "$manifest" -; then
    die 'installed engine hashes do not match the approved pair'
fi
