#!/usr/bin/env bash
# Build patched OpenSIPS modules without altering installed packages.
set -euo pipefail
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
out=$(realpath -m -- "${1:?use a new output directory}")
recovery=${LUMINOR_OPENSIPS_RECOVERY_CANDIDATE:-0}
allocation_faults=${LUMINOR_OPENSIPS_TEST_ALLOCATION_FAULTS:-0}
send_failure=${LUMINOR_OPENSIPS_TEST_LOCAL_SEND_FAILURE:-0}
termination_failure=${LUMINOR_OPENSIPS_TEST_RECOVERY_TERMINATION_FAILURE:-0}
ordered_shutdown=${LUMINOR_OPENSIPS_ORDERED_MEDIA_SHUTDOWN_CANDIDATE:-0}
w2_deferred=${LUMINOR_OPENSIPS_W2_DEFERRED_CANDIDATE:-0}
negotiated_v3=${LUMINOR_OPENSIPS_NEGOTIATED_V3:-0}
negotiated_v4=${LUMINOR_OPENSIPS_NEGOTIATED_V4:-0}
negotiated_v5=${LUMINOR_OPENSIPS_NEGOTIATED_V5:-0}
w2_standard_affinity=${LUMINOR_OPENSIPS_W2_STANDARD_AFFINITY:-0}
pcma_bridge=${LUMINOR_OPENSIPS_W2_PCMA_BRIDGE:-0}
pcma_remote_ports=${LUMINOR_OPENSIPS_W2_PCMA_REMOTE_PORTS:-0}
sip_inventory=${LUMINOR_OPENSIPS_SIP_INVENTORY:-0}
nap_sip_idle=${LUMINOR_OPENSIPS_NAP_SIP_IDLE:-0}
fixed_g722_lab=${LUMINOR_LAB_FIXED_G722:-0}
abandoned_ticket=${LUMINOR_OPENSIPS_TEST_ABANDONED_MEDIA_TICKET:-0}
tm_destroy_observer=${LUMINOR_OPENSIPS_TEST_TM_DESTROY_OBSERVER:-0}
ng_identity_faults=${LUMINOR_OPENSIPS_TEST_NG_IDENTITY_FAULTS:-0}
p5_setup_lifecycle=${LUMINOR_OPENSIPS_TEST_P5_SETUP_LIFECYCLE:-0}
p5_confirmation_pause=${LUMINOR_OPENSIPS_TEST_P5_B2BE_CONFIRMATION_PAUSE:-0}
[[ $p5_setup_lifecycle == 0 || ( $p5_setup_lifecycle == 1 && $w2_deferred == 1 && $recovery == 1 ) ]]
[[ $p5_confirmation_pause == 0 || ( ( $p5_confirmation_pause == 5 || $p5_confirmation_pause == 15 ) &&
    $w2_deferred == 1 && $recovery == 1 && $p5_setup_lifecycle == 0 ) ]]
[[ $ng_identity_faults == 0 || ( $ng_identity_faults == 1 && $allocation_faults == 0 &&
    $send_failure == 0 && $termination_failure == 0 && $abandoned_ticket == 0 && $tm_destroy_observer == 0 ) ]]
[[ $ordered_shutdown == 0 || $ordered_shutdown == 1 ]]
[[ $sip_inventory == 0 || $sip_inventory == 1 ]]
[[ $w2_deferred == 0 || $w2_deferred == 1 ]]
[[ $negotiated_v3 == 0 || ( $negotiated_v3 == 1 && $w2_deferred == 1 && $recovery == 1 ) ]]
[[ $negotiated_v4 == 0 || ( $negotiated_v4 == 1 && $w2_deferred == 1 && $recovery == 1 ) ]]
[[ $negotiated_v5 == 0 || ( $negotiated_v5 == 1 && $w2_deferred == 1 && $recovery == 1 ) ]]
[[ $w2_standard_affinity == 0 || ( $w2_standard_affinity == 1 && $negotiated_v5 == 1 && $ordered_shutdown == 1 ) ]]
[[ $pcma_bridge == 0 || ( $pcma_bridge == 1 && $w2_standard_affinity == 1 ) ]]
[[ $pcma_remote_ports == 0 || ( $pcma_remote_ports == 1 && $pcma_bridge == 1 ) ]]
[[ $fixed_g722_lab == 0 || ( $fixed_g722_lab == 1 && $negotiated_v4 == 1 ) ]]
[[ $abandoned_ticket == 0 || ( $abandoned_ticket == 1 && $allocation_faults == 0 && $send_failure == 0 ) ]]
[[ $allocation_faults == 0 || ( $allocation_faults == 1 && $recovery == 1 ) ]]
[[ $send_failure == 0 || ( $send_failure == 1 && $recovery == 1 && $allocation_faults == 0 ) ]]
[[ $termination_failure == 0 || ( $termination_failure == 1 && $recovery == 1 &&
    $allocation_faults == 0 && $send_failure == 0 && $abandoned_ticket == 0 ) ]]
[[ $tm_destroy_observer == 0 || ( $tm_destroy_observer == 1 && $recovery == 1 && $w2_deferred == 1 &&
    $allocation_faults == 0 && $send_failure == 0 && $termination_failure == 0 && $abandoned_ticket == 0 ) ]]
version=$(dpkg-query -W -f='${Version}' opensips)
case $version in
    3.6.10-1)
        expected_revision=777caadd07
        source_sha=3c1efc45ba181eda6a4e65cb9fb74eb9d9b12872f29ef95ffa615b05dd83dbce ;;
    3.6.11-1)
        expected_revision=ef38d1f5b0
        source_sha=03eef82f12fabb906306380df54772562c7c58aa7c7a8d4f2be68f9778d26ee3 ;;
    *) echo "Unsupported OpenSIPS binary package: $version" >&2; exit 1 ;;
esac
upstream=${version%-1}
[[ $nap_sip_idle == 0 || ( $nap_sip_idle == 1 && $upstream == 3.6.11 && $sip_inventory == 1 && $negotiated_v5 == 1 ) ]] || {
    echo 'SIP idle timeout requires OpenSIPS 3.6.11 with SIP inventory and negotiated-v5.' >&2
    exit 2
}
revision=$(/usr/sbin/opensips -V | sed -n 's/^git revision: //p')
[[ $revision == "$expected_revision" ]] || { echo "Unexpected OpenSIPS source revision" >&2; exit 1; }
stock=/usr/lib/x86_64-linux-gnu/opensips/modules
[[ -r $stock/b2b_logic.so ]]
mkdir -m 0700 -- "$out"
if [[ ${LUMINOR_OPENSIPS_SOURCE_TARBALL:-} ]]; then
    cp -- "$LUMINOR_OPENSIPS_SOURCE_TARBALL" "$out/source.tar.gz"
else
    curl -fsSL --max-time 120 "https://codeload.github.com/OpenSIPS/opensips/tar.gz/refs/tags/$upstream" \
        -o "$out/source.tar.gz"
fi
cd -- "$out"
printf '%s  %s\n' "$source_sha" source.tar.gz |
    sha256sum -c --strict
tar -xzf source.tar.gz --no-same-owner
printf '%s\n' "$version" > "$out/upstream-version"
patches="$repo/engines/opensips/patches"
if [[ $upstream == 3.6.11 ]]; then
    # Keep the frozen 3.6.10 recipe reproducible. Only six original source
    # patches need different context or locking on the 3.6.11 vendor tree.
    patches="$out/version-patches"
    mkdir -- "$patches"
    edition=(guard-b2b-shutdown defer-b2b-codec-reoffers capture-media-observation
        pin-b2b-ingress-tls-flow recover-reliable-reinvite-media confirm-b2b-setup-delete-and-own-session)
    for name in "${edition[@]}"; do
        cp -- "$repo/engines/opensips/patches/3.6.10-$name.patch" "$patches/"
    done
    patch --batch -F0 -d "$patches" -p1 < "$repo/engines/opensips/patches/3.6.11-port-series.patch"
fi
cd "opensips-$upstream"
printf '%s\n' "$revision" > .gitrevision
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-reject-unanchored-invite.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-anchor-b2b-retry.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-report-rtp-context-clear-success.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-preserve-b2b-failure-reply.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-release-b2b-retry-media.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-reject-b2b-initial-answer.patch"
patch -F0 -p1 < "$patches/3.6.10-guard-b2b-shutdown.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-hmr-bodyless-reply.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-hmr-map-final-status.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-validate-b2b-sdes-offer.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-reject-unanchored-reinvite.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-reject-unanchored-reinvite-answer.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-preserve-b2b-media-on-reinvite-reject.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-reject-incompatible-reinvite-answer.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-enforce-b2b-reinvite-transport.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-select-b2b-reinvite-leg.patch"
patch -F0 -p1 < "$patches/3.6.10-pin-b2b-ingress-tls-flow.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-send-b2b-rtp-dtmf-info.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-validate-rtpengine-notification-json.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-require-strict-rtp-payload-confirmation.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-reserve-b2b-session.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-ng-codec-transactions.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-release-unpublished-tm-buffer.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-retry-pinned-codec-cleanup.patch"
patch -F0 -p1 < "$patches/3.6.10-defer-b2b-codec-reoffers.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-preserve-invite-on-prack-reply.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-correlate-reinvite-prack.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-track-reinvite-prack-transactions.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-anchor-reliable-reinvite-answer.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-hold-reliable-reinvite-final.patch"
if [[ $recovery == 1 ]]; then
    patch -F0 -p1 < "$patches/3.6.10-recover-reliable-reinvite-media.patch"
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-release-recovery-ack-slot-on-bye.patch"
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-correlate-established-reinvite-cancel.patch"
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-match-ack-after-final-invite.patch"
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-track-undispatched-established-reinvite.patch"
fi
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-select-deferred-codec-transition.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-defer-ng-node-health-until-retry.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-skip-empty-b2b-context-copy.patch"
if [[ $recovery == 1 ]]; then
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-finish-pending-reinvite-on-bye-recovery.patch"
else
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-finish-pending-reinvite-on-bye.patch"
fi
if [[ $allocation_faults == 1 ]]; then
    python3 "$repo/lab/inject-p2-recovery-allocation-faults.py" "$PWD"
    printf '%s\n' 'Somente laboratÃ³rio. OpenSIPS com falhas de alocaÃ§Ã£o instrumentadas.' > "$out/INSTRUMENTED"
fi
if [[ $send_failure == 1 ]]; then
    python3 "$repo/lab/inject-p2-recovery-send-failure.py" "$PWD"
    printf '%s\n' 'local-send-failure' > "$out/INSTRUMENTED"
fi
if [[ $termination_failure == 1 ]]; then
    python3 "$repo/lab/inject-p2-recovery-termination-failure.py" "$PWD"
    printf '%s\n' 'recovery-termination-failure' > "$out/INSTRUMENTED"
fi
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-bind-media-attempt.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-publish-media-observation.patch"
patch -F0 -p1 < "$patches/3.6.10-capture-media-observation.patch"
if [[ $recovery == 1 ]]; then
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-capture-recovery-final-media-observation.patch"
fi
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-capture-rtcp-quality.patch"
if [[ $ordered_shutdown == 1 ]]; then
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-order-media-writer-shutdown.patch"
fi
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-publish-rtcp-windows.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-sequence-rtcp-windows.patch"
if [[ $w2_deferred == 1 ]]; then
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-capture-deferred-rtcp-windows.patch"
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-bind-deferred-rtcp-branch.patch"
fi
if [[ $recovery == 1 ]]; then
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-guard-active-recovery-with-w2.patch"
fi
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-bind-b2b-ng-context-identity.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-immediate-b2b-setup-failure-delete.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-serialize-b2b-setup-failure-delete.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-scope-non-b2b-mi-uac-context.patch"
patch -F0 -p1 < "$patches/3.6.10-confirm-b2b-setup-delete-and-own-session.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-inherit-b2b-delete-policy-and-close-peer-errors.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-rearm-codec-after-confirmed-setup-delete.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-reject-b2b-policy-answer.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-publish-b2b-lifetime-with-dialog.patch"
if [[ $recovery == 1 ]]; then
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-preserve-initial-cancel-to-tag.patch"
fi
if [[ $w2_deferred == 1 ]]; then
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-project-fixed-codecs-deferred.patch"
    if [[ $recovery == 1 ]]; then
        patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-accept-policy-final-after-anchored-answer.patch"
        patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-retain-abandoned-b2b-setup.patch"
    fi
fi
if [[ $negotiated_v3 == 1 || $negotiated_v4 == 1 || $negotiated_v5 == 1 ]]; then
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-project-opus-fixed-codecs.patch"
fi
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-capture-terminal-audio-codec.patch"
patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-observe-initial-media-refusal.patch"
if [[ $negotiated_v4 == 1 || $negotiated_v5 == 1 ]]; then
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-project-g722-bridge.patch"
fi
if [[ $negotiated_v5 == 1 || $fixed_g722_lab == 1 ]]; then
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-project-g722-fixed-codecs.patch"
fi
if [[ $w2_standard_affinity == 1 ]]; then
    affinity_patch="$repo/lab/p2-w2-dialog-media-mode-v3.patch"
    printf '%s  %s\n' be4d183a3949d2e31fec76a2aa6c098531f50ff7db01811eb14168222d73da19 "$affinity_patch" |
        sha256sum --check --strict
    patch -F0 -p1 < "$affinity_patch"
fi
if [[ $pcma_bridge == 1 ]]; then
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-project-pcma-bridge.patch"
fi
if [[ $pcma_remote_ports == 1 ]]; then
    patch -F0 -p1 < "$repo/lab/patches/3.6.10-w2-pcma-remote-ports-lab.patch"
fi
if [[ $fixed_g722_lab == 1 ]]; then
    printf '%s\n' 'fixed-g722-lab' >"$out/INSTRUMENTED"
fi
if [[ $ng_identity_faults == 1 ]]; then
    python3 -B "$repo/lab/inject-p2-ng-context-identity-faults.py" "$PWD"
fi
if [[ $p5_setup_lifecycle == 1 ]]; then
    patch -F0 -p1 < "$repo/lab/patches/3.6.10-p5-setup-lifecycle-lab.patch"
    printf '%s\n' 'p5-setup-lifecycle' > "$out/INSTRUMENTED"
fi
if [[ $p5_confirmation_pause != 0 ]]; then
    python3 -B "$repo/lab/inject-p5-b2be-confirmation-pause.py" "$PWD" --seconds "$p5_confirmation_pause"
    printf '%s\n' 'p5-b2be-confirmation-pause' > "$out/INSTRUMENTED"
fi
native="$repo/engines/opensips/native"
install -m 0644 "$native"/media_observation.{c,h} "$native"/media_queue.{c,h} modules/rtp_relay/
install -m 0644 "$native/media_sink.h" modules/rtp_relay/luminor_media_sink.h
install -m 0644 "$native/media_sink.c" modules/rtp_relay/luminor_media_sink.c
install -m 0644 "$native"/media_ng.{c,h} "$native/media_observation.h" modules/rtpengine/
if [[ $abandoned_ticket == 1 ]]; then
    python3 "$repo/lab/inject-p7-abandoned-media-ticket.py" "$PWD"
    printf '%s\n' 'p7-abandoned-media-ticket' > "$out/INSTRUMENTED"
fi
if [[ $tm_destroy_observer == 1 ]]; then
    python3 -B "$repo/lab/inject-p7-tm-destroy-observer.py" "$PWD"
    printf '%s\n' 'p7-tm-destroy-observer' > "$out/INSTRUMENTED"
fi
if [[ $upstream == 3.6.11 ]]; then
    patch --batch -F0 -p1 < "$repo/engines/opensips/patches/3.6.11-pinned-uac-lifecycle.patch"
    patch --batch -F0 -p1 < "$repo/engines/opensips/patches/3.6.11-reject-nap-hold-before-sdp.patch"
    patch --batch -F0 -p1 < "$repo/engines/opensips/patches/3.6.11-nap-egress-from.patch"
    if [[ $negotiated_v5 == 1 ]]; then
        patch --batch -F0 -p1 < "$repo/engines/opensips/patches/3.6.11-negotiate-nap-egress-rtcp-mux.patch"
    fi
fi
if [[ $ordered_shutdown == 1 ]]; then
    if ! make -j2 opensips >"$out/core-build.log" 2>&1; then
        tail -n 40 "$out/core-build.log" >&2
        exit 1
    fi
    install -m 0755 opensips "$out/opensips"
    (cd "$out" && sha256sum opensips) > "$out/core-sha256.txt"
fi
build_modules=(modules/tm modules/rtp_relay modules/b2b_logic modules/b2b_entities modules/rtpengine)
if ((sip_inventory)); then
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-inventory-only-unix-datagram.patch"
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-b2be-session-inventory-page.patch"
    patch -F0 -p1 < "$repo/engines/opensips/patches/3.6.10-b2be-inventory-route.patch"
    if [[ $upstream == 3.6.11 && $negotiated_v5 == 1 ]]; then
        patch --batch -F0 -p1 < "$repo/engines/opensips/patches/3.6.11-nap-user-agent.patch"
        patch --batch -F0 -p1 < "$repo/engines/opensips/patches/3.6.11-nap-session-duration.patch"
        patch --batch -F0 -p1 < "$repo/engines/opensips/patches/3.6.11-nap-pin-udp-source.patch"
        patch --batch -F0 -p1 < "$repo/engines/opensips/patches/3.6.11-nap-proxy-route-ack.patch"
        if ((nap_sip_idle)); then
            patch --batch -F0 -p1 < "$repo/engines/opensips/patches/3.6.11-nap-sip-idle.patch"
        fi
    fi
    build_modules+=(modules/mi_datagram)
fi
if [[ $upstream == 3.6.11 && $negotiated_v5 == 1 ]]; then
    patch --batch -F0 -p1 < "$repo/engines/opensips/patches/3.6.11-nap-rtp-deferred-ifaces.patch"
fi
if ! make -j2 modules "modules=${build_modules[*]}" > "$out/build.log" 2>&1; then
    tail -n 40 "$out/build.log" >&2
    exit 1
fi
mkdir -m 0700 "$out/modules"
cp -a "$stock/." "$out/modules/"
install -m 0644 modules/tm/tm.so modules/rtp_relay/rtp_relay.so modules/b2b_logic/b2b_logic.so modules/b2b_entities/b2b_entities.so modules/rtpengine/rtpengine.so "$out/modules/"
if ((sip_inventory)); then
    install -m 0644 modules/mi_datagram/mi_datagram.so "$out/modules/"
fi
(cd "$out/modules" && sha256sum tm.so rtp_relay.so b2b_logic.so b2b_entities.so rtpengine.so) > "$out/module-sha256.txt"
printf '%s\n' "$out/modules"
