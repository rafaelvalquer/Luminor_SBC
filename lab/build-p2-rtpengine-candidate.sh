#!/usr/bin/env bash
# Build the candidate against the verified Debian source archive.
set -euo pipefail
opus_mode=${LUMINOR_RTPENGINE_NEGOTIATED_V3:-0}
g722_bridge=${LUMINOR_RTPENGINE_NEGOTIATED_V4:-0}
g722_fixed=${LUMINOR_RTPENGINE_NEGOTIATED_V5:-0}
pcma_bridge=${LUMINOR_RTPENGINE_W2_PCMA_BRIDGE:-0}
pcma_remote_ports=${LUMINOR_RTPENGINE_W2_PCMA_REMOTE_PORTS:-0}
fixed_g722_lab=${LUMINOR_LAB_FIXED_G722:-0}
if [[ $opus_mode != 0 && ( $opus_mode != 1 || ${3:-} != --rtcp-w2-deferred ) ]]; then
    echo 'LUMINOR_RTPENGINE_NEGOTIATED_V3=1 requires --rtcp-w2-deferred' >&2
    exit 2
fi
if [[ $g722_bridge != 0 && ( $g722_bridge != 1 || ${3:-} != --rtcp-w2-deferred ) ]]; then
    echo 'LUMINOR_RTPENGINE_NEGOTIATED_V4=1 requires --rtcp-w2-deferred' >&2
    exit 2
fi
if [[ $g722_fixed != 0 && ( $g722_fixed != 1 || ${3:-} != --rtcp-w2-deferred ) ]]; then
    echo 'LUMINOR_RTPENGINE_NEGOTIATED_V5=1 requires --rtcp-w2-deferred' >&2
    exit 2
fi
if [[ $fixed_g722_lab != 0 && ( $fixed_g722_lab != 1 || $g722_bridge != 1 ) ]]; then
    echo 'LUMINOR_LAB_FIXED_G722=1 requires LUMINOR_RTPENGINE_NEGOTIATED_V4=1' >&2
    exit 2
fi
if [[ $pcma_bridge != 0 && ( $pcma_bridge != 1 || $g722_fixed != 1 ) ]]; then
    echo 'LUMINOR_RTPENGINE_W2_PCMA_BRIDGE=1 requires negotiated-v5' >&2
    exit 2
fi
if [[ $pcma_remote_ports != 0 && ( $pcma_remote_ports != 1 || $pcma_bridge != 1 ) ]]; then
    echo 'LUMINOR_RTPENGINE_W2_PCMA_REMOTE_PORTS=1 requires the PCMA bridge' >&2
    exit 2
fi
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
archive=$(realpath -e -- "${1:?provide the RTPengine 12.5.1.31 archive or Debian security .dsc}")
out=$(realpath -m -- "${2:?provide a new output directory}")
if [[ $# -gt 3 || ( $# == 3 && $3 != --test-codec-store && $3 != --rtcp-w2 && $3 != --rtcp-w2-deferred ) ]]; then
    echo "Usage: $0 ARCHIVE NEW_OUTPUT [--test-codec-store|--rtcp-w2|--rtcp-w2-deferred]" >&2
    exit 2
fi
version=$(dpkg-query -W -f='${Version}' rtpengine-daemon)
[[ $(dpkg --print-architecture) == amd64 && ( $version == 12.5.1.31-1 || $version == 12.5.1.31-1+deb13u1 ) ]] ||
    { echo 'Expected rtpengine-daemon 12.5.1.31-1 or 12.5.1.31-1+deb13u1 on Debian amd64' >&2; exit 1; }
if [[ $archive == *.dsc ]]; then
    [[ $version == 12.5.1.31-1+deb13u1 ]] ||
        { echo 'The Debian security source requires rtpengine-daemon 12.5.1.31-1+deb13u1' >&2; exit 1; }
    # SHA-256 from the authenticated trixie-security Sources index.
    printf '%s  %s\n' 77a582640427ebadef0623f7c014cda41180054687484defaeb4cfb145d82d0c "$archive" |
        sha256sum -c --strict
    mkdir -m 0700 -- "$out"
    dpkg-source --require-strong-checksums -x "$archive" "$out/source"
else
    printf '%s  %s\n' c9f867e2211b34737621d029d187c6cddec030e36dddc5276d575a18b3221d4f "$archive" |
        sha256sum -c --strict
    mkdir -m 0700 -- "$out"
    mkdir -- "$out/source"
    tar -xzf "$archive" -C "$out/source" --no-same-owner --strip-components=1
fi
cd -- "$out/source"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-strict-rtp-payloads.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-confirm-strict-rtp-payloads.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-limit-codec-transcoding.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-select-sink-payload.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-decide-transcoding.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-prepare-codec-list.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-populate-working-codecs.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-prepare-offer-codecs.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-prepare-answer-codecs.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-plan-handler-route.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-describe-transcoder-destination.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-reserve-codec-quota-vector.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-plan-ng-dialogue.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-prepare-ng-media-context.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-report-codec-usage.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-preflight-ng-codecs.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-null-list-and-empty-json-string.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-project-call-codec-usage.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-hold-codec-quota-envelope.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-prepare-reoffer-ports.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-project-codec-apply-peak.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-admit-codec-directions.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-confirm-codec-transactions.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-preflight-sdp-render-stream.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-commit-sdp-render-state.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-prepare-sdp-before-publishing.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-prepare-established-offer-sdp.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-defer-codec-direction.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-preflight-final-answer-sdp.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-prepare-two-section-offer-sdp.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-reserve-section-growth-ports.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-rollback-deferred-direction.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-defer-transcoded-direction.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-defer-pcmu-direction.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-defer-g711-bridge-swap.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-prepare-transcoder-without-publishing.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-confirm-bridge-g729-upgrade.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-confirm-g729-bridge-return.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-defer-pcmu-bridge.patch"
sed 's/\r$//' "$repo/engines/rtpengine/patches/12.5.1.31-release-session-quota-on-call-destroy.patch" | patch -F0 -p1
if [[ ${3:-} == --rtcp-w2 || ${3:-} == --rtcp-w2-deferred ]]; then
    patches=$repo/engines/rtpengine/patches
    for feature in observe-rtcp-monologues rtcp-lifecycle-receipts rtcp-media-epochs homer-unix-datagrams; do
        # P2 moved the SDP publication points in the NG handler. Apply the
        # rebased NG hunks below and preserve the original P7 changes elsewhere.
        awk '{ sub(/\r$/, "") } /^--- a\// { skip = ($0 == "--- a/daemon/call_interfaces.c") } !skip' \
            "$patches/12.5.1.31-$feature.patch" | patch -F0 -p1
    done
    patch -F0 -p1 < "$patches/12.5.1.31-rtcp-w2-ng-after-codec-admission.patch"
    if [[ $3 == --rtcp-w2-deferred ]]; then
        patch -F0 -p1 < "$patches/12.5.1.31-rtcp-w2-deferred-receipts.patch"
    fi
    patch -F0 -p1 < "$patches/12.5.1.31-rtcp-retained-delete-receipt.patch"
    if [[ $3 == --rtcp-w2-deferred ]]; then
        patch -F0 -p1 < "$patches/12.5.1.31-bind-deferred-rtcp-branch.patch"
        patch -F0 -p1 < "$patches/12.5.1.31-project-negotiated-deferred-sdp.patch"
        if [[ $opus_mode == 1 || $g722_bridge == 1 || $g722_fixed == 1 ]]; then
            patch -F0 -p1 < "$patches/12.5.1.31-project-pcma-opus.patch"
        fi
    fi
fi
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-share-dtmf-route-policy.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-project-dtmf-injection.patch"
patch -F0 -p1 < "$repo/engines/rtpengine/patches/12.5.1.31-admit-dtmf-block-rebuild.patch"
if [[ $g722_bridge == 1 || $g722_fixed == 1 ]]; then
    patch -F0 -p1 < "$patches/12.5.1.31-project-g722-bridge.patch"
fi
if [[ $g722_fixed == 1 || $fixed_g722_lab == 1 ]]; then
    patch -F0 -p1 < "$patches/12.5.1.31-project-g722-fixed-codecs.patch"
fi
if [[ $pcma_bridge == 1 ]]; then
    patch -F0 -p1 < "$patches/12.5.1.31-project-pcma-bridge.patch"
fi
if [[ $pcma_remote_ports == 1 ]]; then
    patch -F0 -p1 < "$repo/lab/patches/12.5.1.31-w2-pcma-remote-ports-lab.patch"
fi
if [[ $g722_fixed == 1 ]]; then
    patch -F0 -p1 < "$patches/12.5.1.31-order-w2-timed-rtp-output.patch"
    patch -F0 -p1 < "$patches/12.5.1.31-preserve-rtcp-mux-on-deferred-sdp.patch"
fi
if [[ $fixed_g722_lab == 1 ]]; then
    printf '%s\n' 'fixed-g722-lab' >"$out/INSTRUMENTED"
fi
if ! make -C daemon -j2 RTPENGINE_VERSION=12.5.1.31 with_transcoding=yes rtpengine > "$out/build.log" 2>&1; then
    tail -n 40 "$out/build.log" >&2
    exit 1
fi
install -m 0755 daemon/rtpengine "$out/rtpengine"
(cd "$out" && sha256sum rtpengine) > "$out/SHA256SUMS"

if [[ ${3:-} == --test-codec-store ]]; then
    # Instrument only the separately linked upstream test executable.
    cat "$repo/lab/test-p2-codec-negotiation.c" "$repo/lab/test-p2-codec-multisection.c" \
        "$repo/lab/test-p2-codec-store.c" >> daemon/codec.c
    cat "$repo/lab/test-p2-codec-offer.c" "$repo/lab/test-p2-ng-dialogue.c" \
        "$repo/lab/test-p2-ng-media.c" >> daemon/call.c
    cat "$repo/lab/test-p2-codec-quota.c" >> t/test-transcode.c
    sed -i -e '/^int main(void)/i\void luminor_test_codec_store_prepare(void);\nvoid luminor_test_codec_offer_prepare(void);\nvoid luminor_test_codec_quota(void);\nvoid luminor_test_ng_dialogue(void);\nvoid luminor_test_ng_media(void);' \
        -e '/^[[:space:]]*codecs_init();$/a\    luminor_test_codec_store_prepare();\n    luminor_test_codec_offer_prepare();\n    luminor_test_codec_quota();\n    luminor_test_ng_dialogue();\n    luminor_test_ng_media();' t/test-transcode.c
    # The upstream test target omits the G.729 flags used by the daemon target.
    printf '%s\n' 'CFLAGS += $(CFLAGS_BCG729)' 'LDLIBS += $(LDLIBS_BCG729)' |
        make -C t -f Makefile -f - -j2 RTPENGINE_VERSION=12.5.1.31 with_transcoding=yes test-transcode \
            > "$out/test-build.log" 2>&1
    (cd t && G_DEBUG=fatal-warnings ./test-transcode) > "$out/test-transcode.log" 2> "$out/test-transcode.stderr.log"
    grep -Fx 'PASS: detached codec normalization preserved the active store' "$out/test-transcode.log"
    grep -Fx 'PASS: detached codec population and merge preserved the active stores' "$out/test-transcode.log"
    grep -Fx 'PASS: codec snapshot preserved original lookup keys and ownership' "$out/test-transcode.log"
    grep -Fx 'PASS: detached offer preparation matched the normal codec policy before handlers' "$out/test-transcode.log"
    grep -Fx 'PASS: detached answer preparation kept only codecs from the offer' "$out/test-transcode.log"
    grep -Fx 'PASS: detached answer assembly used planned payloads without installing handlers' "$out/test-transcode.log"
    grep -Fx 'PASS: synthetic T.38 response retained the player payload and tracker' "$out/test-transcode.log"
    grep -Fx 'PASS: codec policy keeps DTMF blocking at source and injection at destination' "$out/test-transcode.log"
    grep -Fx 'PASS: planned DTMF injection stays on the detached destination without charging a codec direction' "$out/test-transcode.log"
    grep -Fx 'PASS: DTMF rebuild peak kept a codec class moving to another payload' "$out/test-transcode.log"
    grep -Fx 'PASS: RTP route planning kept payload order and propagated player policy' "$out/test-transcode.log"
    grep -Fx 'PASS: planned Opus destination matched creation, reuse and reset' "$out/test-transcode.log"
    grep -Fx 'PASS: staged G.711/G.729 handlers preserved live sequencers and statistics' "$out/test-transcode.log"
    grep -Fx 'PASS: detached direction and SDP answer matched installed handlers' "$out/test-transcode.log"
    grep -Fx 'PASS: planned offer and answer matched all four G.711/G.729 conversion directions' "$out/test-transcode.log"
    grep -Fx 'PASS: codec quota preserved atomic acquisition, rollback and concurrent readmission' "$out/test-transcode.log"
    grep -Fx 'PASS: codec quota held the application peak until measured settlement' "$out/test-transcode.log"
    grep -Fx 'PASS: NG dialogue planning preserved branches until application' "$out/test-transcode.log"
    grep -Fx 'PASS: NG JSON preserved an empty key and value' "$out/test-transcode.log"
    grep -Fx 'PASS: NG media selection and RTP context matched applied media' "$out/test-transcode.log"
    grep -Fx 'PASS: SDP rewrite committed metadata only on success' "$out/test-transcode.log"
    grep -Fx 'PASS: multi-section conversion demand stayed atomic and matched installed media' "$out/test-transcode.log"
fi
