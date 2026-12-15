#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C
umask 022

case $# in
    2|4|5) ;;
    *)
        printf 'Usage: bash %s DEBIAN_VERSION NEW_OUTPUT_DIR [--engine-versions OPENSIPS_MODULES_VERSION RTPENGINE_VERSION | APPROVED_OPENSIPS_MODULES_DEB EXPECTED_SHA256 [RTPENGINE_VERSION]]\n' "$0" >&2
        exit 2
        ;;
esac
version=$1
if [[ ! $version =~ ^[0-9][A-Za-z0-9.+~-]*$ ]]; then
    printf 'Invalid package version\n' >&2
    exit 2
fi

modules_version=$version
rtpengine_version=$version
approved_modules=
if [[ ${3:-} == --engine-versions ]]; then
    if (($# != 5)); then
        printf '%s\n' '--engine-versions requires both engine versions.' >&2
        exit 2
    fi
    modules_version=$4
    rtpengine_version=$5
elif (($# >= 4)); then
    approved_modules=$3
    approved_checksum=$4
    rtpengine_version=${5-$version}
fi
for engine_version in "$modules_version" "$rtpengine_version"; do
    if [[ ! $engine_version =~ ^[0-9][A-Za-z0-9.+:~-]*$ ]] ||
        ! dpkg --validate-version "$engine_version"; then
        printf 'Invalid Debian engine version\n' >&2
        exit 2
    fi
done

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
mkdir -- "$2"
output=$(cd -- "$2" && pwd -P)
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
chmod 0755 "$stage"

if (($# >= 4)) && [[ ${3:-} != --engine-versions ]]; then
    package_copy="$stage/approved-modules.deb"
    cp -- "$approved_modules" "$package_copy"
    actual=$(sha256sum < "$package_copy")
    if [[ ! $approved_checksum =~ ^[0-9a-f]{64}$ || ${actual%% *} != "$approved_checksum" ||
          $(dpkg-deb -f "$package_copy" Package) != luminor-sbc-opensips-modules ||
          $(dpkg-deb -f "$package_copy" Version) != "$version" ||
          $(dpkg-deb -f "$package_copy" Architecture) != amd64 ]]; then
        echo 'The approved OpenSIPS modules package does not match' >&2
        exit 1
    fi
    extracted="$stage/retry-modules"
    dpkg-deb -x "$package_copy" "$extracted"
    runtime="$extracted/usr/lib/luminor/sbc/opensips"
    release="$stage/usr/lib/luminor/sbc"
    install -d -m 0755 "$release"
    runtime_kind=$(dpkg-deb -f "$package_copy" X-Luminor-OpenSIPS-Runtime)
    case "$runtime_kind" in
        '')
            if [[ -e $runtime/opensips || -L $runtime/opensips ||
                  -e $runtime/runtime-sha256.txt || -L $runtime/runtime-sha256.txt ]]; then
                echo 'The approved OpenSIPS package is missing its paired runtime declaration' >&2
                exit 1
            fi
            ;;
        ordered-media-shutdown-v1)
            (
                cd -- "$runtime"
                artifacts=(opensips modules/tm.so modules/b2b_entities.so
                    modules/b2b_logic.so modules/rtp_relay.so modules/rtpengine.so)
                for artifact in "${artifacts[@]}" runtime-sha256.txt; do
                    if [[ ! -f $artifact || -L $artifact ]]; then
                        printf 'Missing or invalid paired OpenSIPS runtime artifact: %s\n' "$artifact" >&2
                        exit 1
                    fi
                done
                if [[ $(stat -c %a opensips) != 755 || -L modules ]]; then
                    echo 'Invalid paired OpenSIPS runtime layout' >&2
                    exit 1
                fi
                sha256sum -- "${artifacts[@]}"
            ) > "$release/opensips-runtime-v1.sha256"
            if ! cmp -s -- "$runtime/runtime-sha256.txt" "$release/opensips-runtime-v1.sha256"; then
                echo 'The approved OpenSIPS package runtime manifest does not match' >&2
                exit 1
            fi
            ;;
        *)
            printf 'Unsupported OpenSIPS package runtime: %s\n' "$runtime_kind" >&2
            exit 1
            ;;
    esac
    (
        cd -- "$runtime/modules"
        sha256sum -- tm.so b2b_entities.so b2b_logic.so rtp_relay.so rtpengine.so
    ) > "$release/retry-caller-id-v1.sha256"
    rm -rf -- "$extracted" "$package_copy"
fi

install -d -m 0755 "$stage/DEBIAN"
install -Dm0755 "$root/installer/preflight.sh" "$stage/usr/lib/luminor/sbc/preflight.sh"
launcher="$stage/usr/lib/luminor/sbc/opensips-runtime.sh"
install -Dm0755 "$root/installer/opensips-runtime.sh" "$launcher"
if [[ -f $stage/usr/lib/luminor/sbc/opensips-runtime-v1.sha256 ]]; then
    if [[ $(grep -Fxc 'paired_release=0' "$launcher") != 1 ]]; then
        echo 'The OpenSIPS launcher is missing its paired release selector' >&2
        exit 1
    fi
    sed -i 's/^paired_release=0$/paired_release=1/' "$launcher"
fi
install -Dm0644 "$root/installer/journal_rotation_recovery.py" "$stage/usr/lib/luminor/sbc/journal_rotation_recovery.py"
install -Dm0755 "$root/installer/journal-maintenance.py" "$stage/usr/lib/luminor/sbc/journal-maintenance"
# Preserve the interpreter argument when packaging from a Windows checkout.
sed -i 's/\r$//' "$stage/usr/lib/luminor/sbc/journal-maintenance"
compiler="$stage/opt/luminor/sbc/lib/opensips"
install -Dm0755 "$root/engines/opensips/compile-trunks.py" "$compiler/compile-trunks.py"
for module in routing_numbers_v2.py routing_plan_v2.py routing_v2_egress_policies.py render_routing_numbers_v2.py simulate_routing_numbers_v2.py; do
    install -Dm0644 "$root/engines/opensips/$module" "$compiler/$module"
done
install -Dm0644 "$root/engines/opensips/templates/p0.cfg" "$compiler/templates/p0.cfg"
install -Dm0644 "$root/engines/opensips/templates/cdr-events.cfg" "$compiler/templates/cdr-events.cfg"
install -Dm0644 "$root/engines/opensips/templates/routing-attempt.cfg" "$compiler/templates/routing-attempt.cfg"
install -Dm0644 "$root/engines/opensips/templates/routing-admission.cfg" "$compiler/templates/routing-admission.cfg"
install -Dm0644 "$root/engines/opensips/templates/routing-stateless.cfg" "$compiler/templates/routing-stateless.cfg"
install -Dm0644 "$root/lab/rtpengine_ng.py" "$stage/usr/lib/luminor/sbc/rtpengine_ng.py"
install -Dm0644 "$root/installer/rtpengine-runtime.py" "$stage/usr/lib/luminor/sbc/rtpengine-runtime.py"
install -Dm0644 "$root/installer/rtpengine_rc2.py" "$stage/usr/lib/luminor/sbc/rtpengine_rc2.py"
install -Dm0644 "$root/infrastructure/nftables/render-firewall.py" "$stage/usr/lib/luminor/sbc/render-firewall.py"
for component in media signaling; do
    unit=luminor-sbc-$component.service
    install -Dm0644 "$root/infrastructure/systemd/$unit" "$stage/usr/lib/systemd/system/$unit"
done
install -Dm0644 "$root/infrastructure/systemd/luminor-sbc-media-rc2@.service" "$stage/usr/lib/systemd/system/luminor-sbc-media-rc2@.service"
for stream in routing cdr; do
    for kind in service timer; do
        unit=luminor-sbc-$stream-archive-retention.$kind
        install -Dm0644 "$root/infrastructure/systemd/$unit" "$stage/usr/lib/systemd/system/$unit"
    done
done
examples="$stage/usr/share/luminor/sbc/examples"
install -Dm0644 "$root/engines/opensips/templates/p0.cfg" "$examples/opensips.cfg"
install -Dm0644 "$root/engines/rtpengine/templates/p0.conf" "$examples/rtpengine.conf"
for instance in reference optimized; do
    config=rtpengine-rc2-$instance.conf
    install -Dm0644 "$root/engines/rtpengine/templates/$config" "$examples/$config"
done
install -Dm0644 "$root/infrastructure/systemd/kernel-media.conf" "$examples/kernel-media.conf"

cat > "$stage/DEBIAN/control" <<CONTROL
Package: luminor-sbc-config
Version: $version
Architecture: all
Section: net
Priority: optional
Maintainer: Luminor Software <maintainer@luminor.invalid>
Depends: systemd, luminor-sbc-opensips-modules (= $modules_version), luminor-sbc-rtpengine (= $rtpengine_version), python3, sed, iproute2, util-linux
Suggests: nftables, opensips-http-modules (= 3.6.10-1), opensips-prometheus-module (= 3.6.10-1)
Description: Luminor SBC engine configuration and service units
 Optional standalone units, baseline configuration examples and preflight tooling.
CONTROL

package="luminor-sbc-config_${version}_all.deb"
dpkg-deb --root-owner-group --build "$stage" "$output/$package"
(
    cd -- "$output"
    sha256sum -- "$package" > SHA256SUMS
)
