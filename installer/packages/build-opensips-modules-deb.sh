#!/usr/bin/env bash
# Package the media anchoring fixes separately from vendor-owned OpenSIPS files.
set -euo pipefail
export LC_ALL=C
umask 022

if [[ $# != 2 && ( $# != 3 || ( $3 != --rtcp-w2-deferred && $3 != --rtcp-w2-standard && $3 != --rtcp-w2-standard-pcma && $3 != --rtcp-w2-standard-pcma-ports ) ) ]] ||
   [[ ! ${1:-} =~ ^[0-9][A-Za-z0-9.+~-]*$ ]]; then
    printf 'Usage: bash %s DEBIAN_VERSION NEW_OUTPUT_DIR [--rtcp-w2-deferred|--rtcp-w2-standard|--rtcp-w2-standard-pcma|--rtcp-w2-standard-pcma-ports]\n' "$0" >&2
    exit 2
fi
if [[ ${LUMINOR_OPENSIPS_TEST_ALLOCATION_FAULTS:-0} != 0 ||
      ${LUMINOR_OPENSIPS_TEST_LOCAL_SEND_FAILURE:-0} != 0 ||
      ${LUMINOR_OPENSIPS_TEST_RECOVERY_TERMINATION_FAILURE:-0} != 0 ||
      ${LUMINOR_OPENSIPS_TEST_ABANDONED_MEDIA_TICKET:-0} != 0 ||
      ${LUMINOR_OPENSIPS_TEST_TM_DESTROY_OBSERVER:-0} != 0 ||
      ${LUMINOR_OPENSIPS_TEST_P5_SETUP_LIFECYCLE:-0} != 0 ||
      ${LUMINOR_OPENSIPS_TEST_P5_B2BE_CONFIRMATION_PAUSE:-0} != 0 ||
      ${LUMINOR_OPENSIPS_TEST_NG_IDENTITY_FAULTS:-0} != 0 ||
      ${LUMINOR_LAB_FIXED_G722:-0} != 0 ]]; then
    printf '%s\n' 'Instrumented builds are for the isolated lab only.' >&2
    exit 2
fi
if [[ ${LUMINOR_OPENSIPS_W2_DEFERRED_CANDIDATE:-0} != 0 || ${LUMINOR_OPENSIPS_W2_STANDARD_AFFINITY:-0} != 0 ]]; then
    printf '%s\n' 'Deferred W2 builds are for the isolated lab only.' >&2
    exit 2
fi
deferred_w2=0
standard_affinity=0
pcma_bridge=0
pcma_remote_ports=0
case ${3:-} in
    --rtcp-w2-deferred) deferred_w2=1 ;;
    --rtcp-w2-standard) deferred_w2=1; standard_affinity=1 ;;
    --rtcp-w2-standard-pcma) deferred_w2=1; standard_affinity=1; pcma_bridge=1 ;;
    --rtcp-w2-standard-pcma-ports) deferred_w2=1; standard_affinity=1; pcma_bridge=1; pcma_remote_ports=1 ;;
esac
opus_v3=${LUMINOR_OPENSIPS_NEGOTIATED_V3:-0}
bridge_v4=${LUMINOR_OPENSIPS_NEGOTIATED_V4:-0}
fixed_v5=${LUMINOR_OPENSIPS_NEGOTIATED_V5:-0}
[[ $opus_v3 == 0 || ( $opus_v3 == 1 && $deferred_w2 == 1 ) ]] || {
    echo 'Negotiated Opus v3 requires a W2 deferred package.' >&2
    exit 2
}
[[ $bridge_v4 == 0 || ( $bridge_v4 == 1 && $deferred_w2 == 1 ) ]] || {
    echo 'Negotiated G.722 v4 requires a W2 deferred package.' >&2
    exit 2
}
[[ $fixed_v5 == 0 || ( $fixed_v5 == 1 && $deferred_w2 == 1 ) ]] || {
    echo 'Negotiated fixed G.722 v5 requires a W2 deferred package.' >&2
    exit 2
}
if ((standard_affinity)) && [[ $fixed_v5 != 1 ]]; then
    echo 'Standard/W2 affinity requires negotiated-v5.' >&2
    exit 2
fi
ordered_shutdown=${LUMINOR_OPENSIPS_ORDERED_MEDIA_SHUTDOWN_CANDIDATE:-$deferred_w2}
sip_inventory=${LUMINOR_OPENSIPS_SIP_INVENTORY:-0}
nap_sip_idle=${LUMINOR_OPENSIPS_NAP_SIP_IDLE:-0}
[[ $sip_inventory == 0 || $sip_inventory == 1 ]] || {
    echo 'LUMINOR_OPENSIPS_SIP_INVENTORY must be 0 or 1.' >&2
    exit 2
}
if [[ $ordered_shutdown != 0 && $ordered_shutdown != 1 ]]; then
    printf '%s\n' 'LUMINOR_OPENSIPS_ORDERED_MEDIA_SHUTDOWN_CANDIDATE must be 0 or 1.' >&2
    exit 2
fi
if [[ $deferred_w2 == 1 && $ordered_shutdown != 1 ]]; then
    printf '%s\n' 'Deferred W2 requires the paired ordered-shutdown runtime.' >&2
    exit 2
fi
[[ $(dpkg --print-architecture) == amd64 ]] || { echo 'Build on Debian amd64' >&2; exit 1; }
version=$1
if [[ ( $nap_sip_idle == 1 && $version != *+napidle1 ) ||
      ( $nap_sip_idle != 1 && $version == *+napidle1 ) ]]; then
    echo 'Select the +napidle1 base version and the SIP idle timeout build option together.' >&2
    exit 2
fi
if [[ $version == *+w2deferred* || $version == *+w2pcma* ]]; then
    echo 'Pass a base Debian version outside the reserved W2 package suffixes.' >&2
    exit 2
fi
if ((pcma_remote_ports)); then
    version+=+w2pcma2
elif ((pcma_bridge)); then
    version+=+w2pcma1
fi
if ((standard_affinity)); then
    version+=+w2deferred5
elif ((fixed_v5)); then
    version+=+w2deferred4
elif ((bridge_v4)); then
    version+=+w2deferred3
elif ((opus_v3)); then
    version+=+w2deferred2
elif ((deferred_w2)); then
    version+=+w2deferred1
fi
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
mkdir -- "$2"
output=$(cd -- "$2" && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

if [[ $deferred_w2 == 1 ]]; then
    LUMINOR_OPENSIPS_W2_DEFERRED_CANDIDATE=1 LUMINOR_OPENSIPS_RECOVERY_CANDIDATE=1 \
        LUMINOR_OPENSIPS_ORDERED_MEDIA_SHUTDOWN_CANDIDATE=1 \
        LUMINOR_OPENSIPS_NEGOTIATED_V3="$opus_v3" \
        LUMINOR_OPENSIPS_NEGOTIATED_V4="$bridge_v4" \
        LUMINOR_OPENSIPS_NEGOTIATED_V5="$fixed_v5" \
        LUMINOR_OPENSIPS_W2_STANDARD_AFFINITY="$standard_affinity" \
        LUMINOR_OPENSIPS_W2_PCMA_BRIDGE="$pcma_bridge" \
        LUMINOR_OPENSIPS_W2_PCMA_REMOTE_PORTS="$pcma_remote_ports" \
        bash "$root/lab/build-p2-opensips-candidate.sh" "$work/build"
else
    LUMINOR_OPENSIPS_W2_PCMA_BRIDGE=0 LUMINOR_OPENSIPS_W2_PCMA_REMOTE_PORTS=0 \
        bash "$root/lab/build-p2-opensips-candidate.sh" "$work/build"
fi
if [[ -e $work/build/INSTRUMENTED ]]; then
    printf '%s\n' 'Instrumented OpenSIPS artifacts cannot be packaged.' >&2
    exit 1
fi
upstream_package=$(<"$work/build/upstream-version")
patches="$root/engines/opensips/patches"
if [[ $upstream_package == 3.6.11-1 ]]; then
    patches="$work/build/version-patches"
fi
stage=$work/package
runtime=$stage/usr/lib/luminor/sbc/opensips
modules=$runtime/modules
doc=$stage/usr/share/doc/luminor-sbc-opensips-modules
install -d -m 0755 "$stage/DEBIAN" "$modules" "$doc"
if [[ $upstream_package == 3.6.11-1 ]]; then
    install -m 0644 "$root/engines/opensips/patches/3.6.11-pinned-uac-lifecycle.patch" "$doc/"
    install -m 0644 "$root/engines/opensips/patches/3.6.11-reject-nap-hold-before-sdp.patch" "$doc/"
    install -m 0644 "$root/engines/opensips/patches/3.6.11-nap-egress-from.patch" "$doc/"
    if [[ $fixed_v5 == 1 ]]; then
        install -m 0644 "$root/engines/opensips/patches/3.6.11-nap-rtp-deferred-ifaces.patch" "$doc/"
        install -m 0644 "$root/engines/opensips/patches/3.6.11-negotiate-nap-egress-rtcp-mux.patch" "$doc/"
    fi
    if [[ $deferred_w2 == 1 || ${LUMINOR_OPENSIPS_RECOVERY_CANDIDATE:-0} == 1 ]]; then
        install -m 0644 "$patches/3.6.10-recover-reliable-reinvite-media.patch" "$doc/"
    fi
    install -m 0644 "$patches/3.6.10-defer-b2b-codec-reoffers.patch" "$doc/"
fi
install -m 0644 "$work/build/modules/tm.so" "$work/build/modules/rtp_relay.so" "$work/build/modules/b2b_logic.so" "$work/build/modules/b2b_entities.so" "$work/build/modules/rtpengine.so" "$modules/"
install -m 0644 "$work/build/module-sha256.txt" "$doc/"
install -m 0644 "$work/build/module-sha256.txt" "$modules/"
install -m 0644 /usr/share/doc/opensips/copyright "$doc/copyright"
if ((sip_inventory)); then
    install -m 0644 "$work/build/modules/mi_datagram.so" "$modules/"
    (cd -- "$modules" && sha256sum -- b2b_entities.so b2b_logic.so mi_datagram.so) >"$runtime/sip-inventory-v1.sha256"
    install -m 0644 "$root/engines/opensips/patches/3.6.10-"{inventory-only-unix-datagram,b2be-session-inventory-page,b2be-inventory-route}.patch "$doc/"
    if [[ $upstream_package == 3.6.11-1 && $fixed_v5 == 1 ]]; then
        install -m 0644 "$root/engines/opensips/patches/3.6.11-nap-user-agent.patch" \
            "$root/engines/opensips/patches/3.6.11-nap-session-duration.patch" \
            "$root/engines/opensips/patches/3.6.11-nap-pin-udp-source.patch" \
            "$root/engines/opensips/patches/3.6.11-nap-proxy-route-ack.patch" "$doc/"
        if ((nap_sip_idle)); then
            install -m 0644 "$root/engines/opensips/patches/3.6.11-nap-sip-idle.patch" "$doc/"
        fi
    fi
fi
install -m 0644 "$root/engines/opensips/patches/3.6.10-reject-unanchored-invite.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-anchor-b2b-retry.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-report-rtp-context-clear-success.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-preserve-b2b-failure-reply.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-release-b2b-retry-media.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-reject-b2b-initial-answer.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-reject-b2b-policy-answer.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-publish-b2b-lifetime-with-dialog.patch" "$doc/"
if [[ $deferred_w2 == 1 || ${LUMINOR_OPENSIPS_RECOVERY_CANDIDATE:-0} == 1 ]]; then
    install -m 0644 "$root/engines/opensips/patches/3.6.10-preserve-initial-cancel-to-tag.patch" "$doc/"
fi
if [[ $deferred_w2 == 1 ]]; then
    install -m 0644 "$root/engines/opensips/patches/3.6.10-retain-abandoned-b2b-setup.patch" "$doc/"
fi
install -m 0644 "$patches/3.6.10-guard-b2b-shutdown.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-capture-terminal-audio-codec.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-observe-initial-media-refusal.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-hmr-bodyless-reply.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-hmr-map-final-status.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-validate-b2b-sdes-offer.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-reject-unanchored-reinvite.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-reject-unanchored-reinvite-answer.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-preserve-b2b-media-on-reinvite-reject.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-reject-incompatible-reinvite-answer.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-enforce-b2b-reinvite-transport.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-select-b2b-reinvite-leg.patch" "$doc/"
install -m 0644 "$patches/3.6.10-pin-b2b-ingress-tls-flow.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-send-b2b-rtp-dtmf-info.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-bind-b2b-ng-context-identity.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-immediate-b2b-setup-failure-delete.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-serialize-b2b-setup-failure-delete.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-scope-non-b2b-mi-uac-context.patch" "$doc/"
install -m 0644 "$patches/3.6.10-confirm-b2b-setup-delete-and-own-session.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-inherit-b2b-delete-policy-and-close-peer-errors.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-rearm-codec-after-confirmed-setup-delete.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-validate-rtpengine-notification-json.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-require-strict-rtp-payload-confirmation.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-reserve-b2b-session.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-release-unpublished-tm-buffer.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-select-deferred-codec-transition.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-defer-ng-node-health-until-retry.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-skip-empty-b2b-context-copy.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-finish-pending-reinvite-on-bye.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-finish-pending-reinvite-on-bye-recovery.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-guard-active-recovery-with-w2.patch" "$doc/"
install -m 0644 "$patches/3.6.10-capture-media-observation.patch" "$doc/"
install -m 0644 "$root/engines/opensips/patches/3.6.10-"{bind-media-attempt,publish-media-observation,capture-rtcp-quality,publish-rtcp-windows,sequence-rtcp-windows}.patch "$doc/"

cat > "$stage/DEBIAN/control" <<CONTROL
Package: luminor-sbc-opensips-modules
Version: $version
Architecture: amd64
Section: net
Priority: optional
Maintainer: Luminor Software <maintainer@luminor.invalid>
Depends: opensips (= $upstream_package), libc6 (>= 2.41)
X-Luminor-RTCP-Windows: w2
X-Luminor-B2B-NG-Identity: v1
X-Luminor-Media-Observation: m3
X-Luminor-Media-Offer-Refusal: mf1
Description: Luminor SBC OpenSIPS modules for mandatory media anchoring
 Patched TM, RTP Relay, RTPengine, B2B Logic and B2B Entities modules for OpenSIPS $upstream_package on Debian 13.
CONTROL

if [[ $ordered_shutdown == 1 ]]; then
    (cd -- "$work/build" && sha256sum --check --strict --status -- core-sha256.txt)
    install -m 0755 "$work/build/opensips" "$runtime/opensips"
    (
        cd -- "$runtime"
        sha256sum -- opensips modules/tm.so modules/b2b_entities.so \
            modules/b2b_logic.so modules/rtp_relay.so modules/rtpengine.so
    ) > "$runtime/runtime-sha256.txt"
    install -m 0644 "$runtime/runtime-sha256.txt" "$doc/"
    install -m 0644 "$root/engines/opensips/patches/3.6.10-order-media-writer-shutdown.patch" "$doc/"
    sed -i '/^Description:/i X-Luminor-OpenSIPS-Runtime: ordered-media-shutdown-v1' "$stage/DEBIAN/control"
    printf '%s\n' ' Includes a private OpenSIPS core paired with these modules for ordered media shutdown.' >> "$stage/DEBIAN/control"
fi
if ((sip_inventory)); then
    sed -i '/^Description:/i X-Luminor-SIP-Inventory: read-only-v1' "$stage/DEBIAN/control"
    if [[ $upstream_package == 3.6.11-1 && $fixed_v5 == 1 ]]; then
        sed -i '/^Description:/i X-Luminor-B2B-NAP-User-Agent: v1' "$stage/DEBIAN/control"
    fi
fi
if [[ $deferred_w2 == 1 ]]; then
    install -m 0644 "$root/engines/opensips/patches/3.6.10-"{capture-deferred-rtcp-windows,bind-deferred-rtcp-branch,project-fixed-codecs-deferred,accept-policy-final-after-anchored-answer,retain-abandoned-b2b-setup}.patch "$doc/"
    sed -i '/^Description:/i X-Luminor-RTCP-W2-Deferred: sip-ng-receipts-v1' "$stage/DEBIAN/control"
    if ((opus_v3 || bridge_v4 || fixed_v5)); then
        install -m 0644 "$root/engines/opensips/patches/3.6.10-project-opus-fixed-codecs.patch" "$doc/"
    fi
    if ((bridge_v4 || fixed_v5)); then
        install -m 0644 "$root/engines/opensips/patches/3.6.10-project-g722-bridge.patch" "$doc/"
    fi
    if ((fixed_v5)); then
        install -m 0644 "$root/engines/opensips/patches/3.6.10-project-g722-fixed-codecs.patch" "$doc/"
        sed -i '/^Description:/i X-Luminor-W2-Fixed-Codecs: negotiated-v5' "$stage/DEBIAN/control"
    elif ((bridge_v4)); then
        sed -i '/^Description:/i X-Luminor-W2-Fixed-Codecs: negotiated-v4' "$stage/DEBIAN/control"
    elif ((opus_v3)); then
        sed -i '/^Description:/i X-Luminor-W2-Fixed-Codecs: negotiated-v3' "$stage/DEBIAN/control"
    else
        sed -i '/^Description:/i X-Luminor-W2-Fixed-Codecs: negotiated-v2' "$stage/DEBIAN/control"
    fi
    sed -i '/^Description:/i X-Luminor-B2B-Setup-Retention: v1' "$stage/DEBIAN/control"
fi

if ((standard_affinity)); then
    install -m 0644 "$root/lab/p2-w2-dialog-media-mode-v3.patch" "$doc/"
    sed -i '/^Description:/i X-Luminor-W2-Media-Affinity: w2-standard-affinity-v1' "$stage/DEBIAN/control"
fi
if ((pcma_bridge)); then
    install -m 0644 "$root/engines/opensips/patches/3.6.10-project-pcma-bridge.patch" "$doc/"
fi
if ((pcma_remote_ports)); then
    install -m 0644 "$root/lab/patches/3.6.10-w2-pcma-remote-ports-lab.patch" "$doc/"
fi

package="luminor-sbc-opensips-modules_${version}_amd64.deb"
dpkg-deb --root-owner-group --build "$stage" "$output/$package"
(cd -- "$output" && sha256sum -- "$package" > SHA256SUMS)
