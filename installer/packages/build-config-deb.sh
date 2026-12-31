#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C
umask 022

case $# in
    2|4|5|7) ;;
    *)
        printf 'Usage: bash %s DEBIAN_VERSION NEW_OUTPUT_DIR [--engine-versions OPENSIPS_MODULES_VERSION RTPENGINE_VERSION | APPROVED_OPENSIPS_MODULES_DEB EXPECTED_SHA256 [RTPENGINE_VERSION] | --w2-deferred-pair OPENSIPS_DEB OPENSIPS_SHA256 RTPENGINE_DEB RTPENGINE_SHA256]\n' "$0" >&2
        exit 2
        ;;
esac
version=$1
if [[ ! $version =~ ^[0-9][A-Za-z0-9.+~-]*$ ]]; then
    printf 'Invalid package version\n' >&2
    exit 2
fi

modules_version=$version
opensips_version=3.6.11-1
rtpengine_version=$version
approved_modules=
approved_media=
w2_deferred_pair=0
if [[ ${3:-} == --w2-deferred-pair ]]; then
    if (($# != 7)) || [[ $version != *+w2deferred[12345] ]]; then
        printf '%s\n' '--w2-deferred-pair requires approved engine packages, their SHA-256 digests, and a supported deferred version.' >&2
        exit 2
    fi
    w2_deferred_pair=1
    approved_modules=$4
    approved_checksum=$5
    approved_media=$6
    approved_media_checksum=$7
elif (($# == 7)) || [[ $version == *+w2deferred* ]]; then
    printf '%s\n' 'The reserved +w2deferred namespace requires --w2-deferred-pair.' >&2
    exit 2
elif [[ ${3:-} == --engine-versions ]]; then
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
    if ((!w2_deferred_pair)) && [[ $engine_version == *+w2deferred* ]]; then
        printf '%s\n' 'W2 deferred engine versions require --w2-deferred-pair.' >&2
        exit 2
    fi
done

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
mkdir -- "$2"
output=$(cd -- "$2" && pwd -P)
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
stage=$(realpath -e -- "$stage")
chmod 0755 "$stage"
ng_context_identity=0
fixed_codec_capability=
setup_retention_capability=
affinity_capability=
if [[ $version == *+w2deferred5 ]]; then affinity_capability=w2-standard-affinity-v1; fi

if ((w2_deferred_pair)) || { (($# >= 4)) && [[ ${3:-} != --engine-versions ]]; }; then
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
    opensips_pin_pattern='(^|,)[[:space:]]*opensips[[:space:]]*[(]=[[:space:]]*(3[.]6[.](10|11)-1)[)][[:space:]]*(,|$)'
    if [[ $(dpkg-deb -f "$package_copy" Depends) =~ $opensips_pin_pattern ]]; then
        opensips_version=${BASH_REMATCH[2]}
    else
        echo 'The approved OpenSIPS modules package must pin a supported Debian core version' >&2
        exit 1
    fi
    deferred_capability=$(dpkg-deb -f "$package_copy" X-Luminor-RTCP-W2-Deferred)
    fixed_codec_capability=$(dpkg-deb -f "$package_copy" X-Luminor-W2-Fixed-Codecs)
    if [[ $(dpkg-deb -f "$package_copy" X-Luminor-W2-Media-Affinity) != "$affinity_capability" ]]; then
        echo 'The approved OpenSIPS media affinity does not match the pair version' >&2
        exit 1
    fi
    setup_retention_capability=$(dpkg-deb -f "$package_copy" X-Luminor-B2B-Setup-Retention)
    ng_identity_capability=$(dpkg-deb -f "$package_copy" X-Luminor-B2B-NG-Identity)
    case "$ng_identity_capability" in
        '') ;;
        v1) ng_context_identity=1 ;;
        *) echo 'Unsupported B2B NG identity module capability' >&2; exit 1 ;;
    esac
    if ((w2_deferred_pair)); then
        if [[ $deferred_capability != sip-ng-receipts-v1 ||
              $(dpkg-deb -f "$package_copy" X-Luminor-RTCP-Windows) != w2 ||
              $(dpkg-deb -f "$package_copy" X-Luminor-OpenSIPS-Runtime) != ordered-media-shutdown-v1 ]]; then
            echo 'The approved OpenSIPS package lacks the paired W2 deferred runtime' >&2
            exit 1
        fi
        case "$fixed_codec_capability" in
            ''|negotiated-v1|negotiated-v2)
                [[ $version == *+w2deferred1 ]] || { echo 'W2 v2 capabilities require +w2deferred1' >&2; exit 1; } ;;
            negotiated-v3)
                [[ $version == *+w2deferred2 ]] || { echo 'Opus v3 capability requires +w2deferred2' >&2; exit 1; } ;;
            negotiated-v4)
                [[ $version == *+w2deferred3 ]] || { echo 'G.722 v4 capability requires +w2deferred3' >&2; exit 1; } ;;
            negotiated-v5)
                [[ $version == *+w2deferred[45] ]] || { echo 'Fixed G.722 v5 capability requires +w2deferred4 or +w2deferred5' >&2; exit 1; } ;;
            *) echo 'Unsupported OpenSIPS W2 fixed codec capability' >&2; exit 1 ;;
        esac
        case "$setup_retention_capability" in
            ''|v1) ;;
            *) echo 'Unsupported OpenSIPS B2B setup retention capability' >&2; exit 1 ;;
        esac
    elif [[ $deferred_capability || $fixed_codec_capability || $setup_retention_capability ]]; then
        echo 'A W2 deferred OpenSIPS package requires --w2-deferred-pair' >&2
        exit 1
    fi
    extracted="$stage/retry-modules"
    dpkg-deb -x "$package_copy" "$extracted"
    runtime="$extracted/usr/lib/luminor/sbc/opensips"
    if ((w2_deferred_pair)) && [[ $(realpath -e -- "$runtime" 2>/dev/null) != "$runtime" ]]; then
        echo 'Invalid W2 deferred OpenSIPS runtime directory' >&2
        exit 1
    fi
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
            if [[ $setup_retention_capability == v1 ]]; then
                install -m 0644 "$release/opensips-runtime-v1.sha256" "$release/b2b-setup-retention-v1.sha256"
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
    if ((ng_context_identity)); then
        [[ $(realpath -e -- "$runtime/modules") == "$runtime/modules" ]] || exit 1
        for artifact in tm.so b2b_entities.so b2b_logic.so rtp_relay.so rtpengine.so; do
            [[ -f $runtime/modules/$artifact && ! -L $runtime/modules/$artifact ]] || exit 1
        done
        install -m 0644 "$release/retry-caller-id-v1.sha256" "$release/b2b-ng-context-identity-v1.sha256"
    fi
    rm -rf -- "$extracted" "$package_copy"
fi

if ((w2_deferred_pair)); then
    media_copy="$stage/approved-media.deb"
    cp -- "$approved_media" "$media_copy"
    actual=$(sha256sum < "$media_copy")
    if [[ ! $approved_media_checksum =~ ^[0-9a-f]{64}$ || ${actual%% *} != "$approved_media_checksum" ||
          $(dpkg-deb -f "$media_copy" Package) != luminor-sbc-rtpengine ||
          $(dpkg-deb -f "$media_copy" Version) != "$rtpengine_version" ||
          $(dpkg-deb -f "$media_copy" Architecture) != amd64 ||
          $(dpkg-deb -f "$media_copy" X-Luminor-RTCP-W2) != unix-monologues-v1 ||
          $(dpkg-deb -f "$media_copy" X-Luminor-RTCP-W2-Deferred) != sip-ng-receipts-v1 ]]; then
        echo 'The approved RTPengine package does not match the W2 deferred pair' >&2
        exit 1
    fi
    if [[ $(dpkg-deb -f "$media_copy" X-Luminor-W2-Fixed-Codecs) != "$fixed_codec_capability" ]]; then
        echo 'The W2 fixed codec capabilities of the engine packages do not match' >&2
        exit 1
    fi
    if [[ $(dpkg-deb -f "$media_copy" X-Luminor-W2-Media-Affinity) != "$affinity_capability" ]]; then
        echo 'The approved RTPengine media affinity does not match the pair version' >&2
        exit 1
    fi
    extracted="$stage/approved-media"
    dpkg-deb -x "$media_copy" "$extracted"
    media_runtime="$extracted/usr/lib/luminor/sbc/rtpengine"
    if [[ $(realpath -e -- "$media_runtime" 2>/dev/null) != "$media_runtime" ]]; then
        echo 'Invalid W2 deferred RTPengine runtime directory' >&2
        exit 1
    fi
    (
        cd -- "$media_runtime"
        if [[ ! -f rtpengine || -L rtpengine || $(stat -c %a rtpengine) != 755 ||
              ! -f SHA256SUMS || -L SHA256SUMS ]]; then
            echo 'Invalid W2 deferred RTPengine runtime layout' >&2
            exit 1
        fi
        sha256sum -- rtpengine
    ) > "$stage/rtpengine.sha256"
    if ! cmp -s -- "$media_runtime/SHA256SUMS" "$stage/rtpengine.sha256"; then
        echo 'The approved RTPengine package runtime manifest does not match' >&2
        exit 1
    fi
    {
        printf '%s\n' 'schema=sip-ng-receipts-v1' \
            "opensips_version=$modules_version" "rtpengine_version=$rtpengine_version" \
            "opensips_deb_sha256=$approved_checksum" "rtpengine_deb_sha256=$approved_media_checksum"
        sed 's/  /  opensips\//' "$release/opensips-runtime-v1.sha256"
        sed 's/  /  rtpengine\//' "$stage/rtpengine.sha256"
    } > "$release/rtcp-w2-deferred-pair-v1.manifest"
    chmod 0644 "$release/rtcp-w2-deferred-pair-v1.manifest"
    rm -rf -- "$extracted" "$media_copy" "$stage/rtpengine.sha256"
fi

install -d -m 0755 "$stage/DEBIAN"
install -Dm0644 "$root/installer/packages/luminor-own-copyright.txt" \
    "$stage/usr/share/doc/luminor-sbc-config/copyright"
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
maintenance="$stage/usr/lib/luminor/sbc/journal-maintenance"
install -Dm0755 "$root/installer/journal-maintenance.py" "$maintenance"
# The kernel passes a CR in the shebang to Python as part of the -I option.
sed -i 's/\r$//' "$maintenance"
recovery="$stage/usr/lib/luminor/sbc/recovery"
install -d -m 0755 "$recovery"
for helper in capture-unified-observability.py restore-unified-observability.py \
    observability-restore-recovery.py restore-unified-clean-debian.sh install-alpha-console.sh; do
    install -m 0644 "$root/lab/$helper" "$recovery/"
done
install -m 0644 "$root/installer/upgrade-alpha.sh" "$recovery/"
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
if ((w2_deferred_pair)); then
    media_launcher="$release/rtpengine-runtime.py"
    # Worktrees on Windows can present this Python file with CRLF.
    sed -i 's/\r$//' "$media_launcher"
    if [[ $(grep -Fxc 'deferred_pair_release=0' "$launcher") != 1 ||
          $(grep -Fxc 'DEFERRED_PAIR_RELEASE = False' "$media_launcher") != 1 ]]; then
        echo 'The engine launchers lack the W2 deferred release selectors' >&2
        exit 1
    fi
    sed -i 's/^deferred_pair_release=0$/deferred_pair_release=1/' "$launcher"
    if [[ $fixed_codec_capability ]]; then
        if [[ $(grep -Fxc 'fixed_codec_deferred_release=0' "$launcher") != 1 ]]; then
            echo 'The OpenSIPS launcher lacks the W2 fixed codec selector' >&2
            exit 1
        fi
        sed -i "s/^fixed_codec_deferred_release=0$/fixed_codec_deferred_release=${fixed_codec_capability#negotiated-v}/" "$launcher"
        if [[ $fixed_codec_capability == negotiated-v[345] ]]; then
            install -m 0644 "$release/opensips-runtime-v1.sha256" "$release/b2b-fixed-opus-v3.sha256"
        fi
        if [[ $fixed_codec_capability == negotiated-v5 ]]; then
            install -m 0644 "$release/opensips-runtime-v1.sha256" "$release/b2b-fixed-g722-v5.sha256"
        fi
    fi
    sed -i 's/^DEFERRED_PAIR_RELEASE = False$/DEFERRED_PAIR_RELEASE = True/' "$media_launcher"
    install -Dm0755 "$root/installer/verify-w2-deferred-runtime.sh" "$release/verify-w2-deferred-runtime.sh"
    if [[ $affinity_capability ]]; then
        if [[ $(grep -Fxc 'standard_affinity_release=0' "$launcher") != 1 ]]; then
            echo 'The OpenSIPS launcher lacks the Standard/W2 selector' >&2
            exit 1
        fi
        sed -i 's/^standard_affinity_release=0$/standard_affinity_release=1/' "$launcher"
    fi
    install -Dm0644 "$root/infrastructure/systemd/luminor-sbc-media-standard.service" \
        "$stage/usr/lib/systemd/system/luminor-sbc-media-standard.service"
    install -Dm0644 "$root/infrastructure/systemd/luminor-sbc-media.service.d/20-ng-owner.conf" \
        "$stage/usr/lib/systemd/system/luminor-sbc-media.service.d/20-ng-owner.conf"
fi
install -Dm0644 "$root/installer/rtpengine_rc2.py" "$stage/usr/lib/luminor/sbc/rtpengine_rc2.py"
install -Dm0644 "$root/infrastructure/nftables/render-firewall.py" "$stage/usr/lib/luminor/sbc/render-firewall.py"
for component in media signaling deploy deploy-recover@; do
    unit=luminor-sbc-$component.service
    install -Dm0644 "$root/infrastructure/systemd/$unit" "$stage/usr/lib/systemd/system/$unit"
done
if [[ $affinity_capability ]]; then
    signaling_unit=$stage/usr/lib/systemd/system/luminor-sbc-signaling.service
    requirement='Requires=luminor-sbc-media.service'
    sed -i 's/\r$//' "$signaling_unit"
    if [[ $(grep -Fxc "$requirement" "$signaling_unit") != 1 ]]; then
        echo 'The signaling unit lacks its canonical W2 dependency' >&2
        exit 1
    fi
    sed -i '/^Requires=luminor-sbc-media[.]service$/d' "$signaling_unit"
    install -d -m 0755 "$signaling_unit.d"
    printf '[Unit]\n%s\n' "$requirement" >"$signaling_unit.d/20-require-primary-media.conf"
fi
install -Dm0644 "$root/infrastructure/systemd/luminor-sbc-media-rc2@.service" "$stage/usr/lib/systemd/system/luminor-sbc-media-rc2@.service"
for stream in routing cdr rtcp-window; do
    for kind in service timer; do
        unit=luminor-sbc-$stream-archive-retention.$kind
        install -Dm0644 "$root/infrastructure/systemd/$unit" "$stage/usr/lib/systemd/system/$unit"
    done
done
examples="$stage/usr/share/luminor/sbc/examples"
install -Dm0644 "$root/engines/opensips/templates/p0.cfg" "$examples/opensips.cfg"
if ((ng_context_identity)); then
    sed -i 's/\r$//' "$examples/opensips.cfg"
    sed -i '1i# luminor-requires: b2b-ng-context-identity-v1' "$examples/opensips.cfg"
    sed -i '/^modparam("b2b_logic", "db_mode", 0)$/a modparam("rtp_relay", "b2b_ng_context_identity", 1)' "$examples/opensips.cfg"
fi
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
Suggests: nftables, opensips-http-modules (= $opensips_version), opensips-prometheus-module (= $opensips_version)
X-Luminor-RTCP-W2-Runtime: w2
X-Luminor-Routing-Journal: r2
X-Luminor-Routing-Evaluation: r3
X-Luminor-Media-Observation: m3
X-Luminor-Media-Offer-Refusal: mf1
X-Luminor-Routing-Admission: a1
Description: Luminor SBC engine configuration and service units
 Optional standalone units, baseline configuration examples and preflight tooling.
CONTROL
if ((ng_context_identity)); then
    sed -i '/^Description:/i X-Luminor-B2B-NG-Identity: v1' "$stage/DEBIAN/control"
fi
if ((w2_deferred_pair)); then
    sed -i '/^Description:/i X-Luminor-RTCP-W2-Deferred: sip-ng-receipts-v1' "$stage/DEBIAN/control"
    sed -i '/^Description:/i X-Luminor-RTCP-W2-Activation: paired-codec-defer-v1' "$stage/DEBIAN/control"
    if [[ $fixed_codec_capability ]]; then
        sed -i "/^Description:/i X-Luminor-W2-Fixed-Codecs: $fixed_codec_capability" "$stage/DEBIAN/control"
    fi
    if [[ $affinity_capability ]]; then
        sed -i "/^Description:/i X-Luminor-W2-Media-Affinity: $affinity_capability" "$stage/DEBIAN/control"
    fi
fi

package="luminor-sbc-config_${version}_all.deb"
dpkg-deb --root-owner-group --build "$stage" "$output/$package"
(
    cd -- "$output"
    sha256sum -- "$package" > SHA256SUMS
)
