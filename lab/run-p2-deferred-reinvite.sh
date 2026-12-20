#!/usr/bin/env bash
# Re-INVITE continuity with real SIP/NG/RTP and isolated userspace relay.
set -euo pipefail

[[ $# -ge 4 && $# -le 5 ]]
modules=$(realpath -e -- "$1")
engine=$(realpath -e -- "$2")
out=$(realpath -m -- "$3")
mode=$4
[[ $mode == deferred || $mode == legacy ]]
snippet=${5:-}
if [[ -n $snippet ]]; then snippet=$(realpath -e -- "$snippet"); fi
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
here=$(cd -- "$(dirname -- "$0")" && pwd)
[[ $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" ]]
[[ -z $(ip -o link show | grep -v ' lo: ') && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
mkdir -m 0700 -- "$out"
cd -- "$out"

ip link set lo up
for suffix in 10 20 30; do ip addr add "192.168.56.$suffix/32" dev lo; done
export PYTHONPATH="$repo/lab" PYTHONDONTWRITEBYTECODE=1
export UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1

profile="$repo/engines/opensips/templates/p1-trunks.example.json"
binding=()
termination_failure=${LUMINOR_LAB_RECOVERY_TERMINATION_FAILURE:-0}
w2_journal=${LUMINOR_LAB_W2_DEFERRED_JOURNAL:-0}
w2_codec=${LUMINOR_LAB_W2_DEFERRED_CODEC:-PCMA}
w2_unix_socket=${LUMINOR_LAB_W2_DEFERRED_UNIX_SOCKET:-}
w2_hep=${LUMINOR_LAB_W2_DEFERRED_HEP:-0}
w2_ng_loss=${LUMINOR_LAB_W2_DEFERRED_NG_LOSS:-0}
tm_destroy_observer=${LUMINOR_LAB_W2_TM_DESTROY_OBSERVER:-0}
w2_capture_only=${LUMINOR_LAB_W2_CAPTURE_ONLY:-0}
[[ $termination_failure == 0 || $termination_failure == 1 ]]
[[ $w2_journal == 0 || ( $w2_journal == 1 && $mode == deferred && $termination_failure == 0 ) ]]
[[ $w2_codec == PCMA || ( $w2_codec == PCMU && $w2_journal == 1 ) ]]
[[ $w2_hep == 0 || ( $w2_hep == 1 && $w2_journal == 1 ) ]]
[[ $tm_destroy_observer == 0 || ( $tm_destroy_observer == 1 && $w2_journal == 1 ) ]]
[[ $w2_capture_only == 0 || ( $w2_capture_only == 1 && $w2_journal == 1 ) ]]
[[ $w2_ng_loss == 0 || ( $w2_ng_loss == 1 && $w2_journal == 1 && $w2_hep == 0 &&
    ${LUMINOR_REINVITE_CANCEL:-1} == 1 ) ]]
if [[ -n $w2_unix_socket ]]; then
    [[ $w2_hep == 1 && $w2_unix_socket == /* && -S $w2_unix_socket &&
        $(realpath -e -- "$w2_unix_socket") == "$w2_unix_socket" ]]
    (( $(printf '%s' "$w2_unix_socket" | wc -c) < 108 ))
fi
if [[ $termination_failure == 1 || $w2_journal == 1 ]]; then
    if [[ $termination_failure == 1 ]]; then
        grep -Fxq 'recovery-termination-failure' "$modules/../INSTRUMENTED"
    fi
    python3 -B - "$profile" <<'PYTHON'
import json
from pathlib import Path
import sys

profile = json.loads(Path(sys.argv[1]).read_text())
profile["observability"] = {"level": "standard", "sip_ladder_trunks": []}
Path("fallback-profile.json").write_text(json.dumps(profile))
PYTHON
    profile=fallback-profile.json
    binding=(--media-observations)
    export LUMINOR_OBSERVABILITY_NODE=fixture-node
    export LUMINOR_OBSERVABILITY_GENERATION="$(openssl rand -hex 16)"
    export LUMINOR_OBSERVABILITY_CDR_SOCKET="$out/evi.sock"
    export LUMINOR_OBSERVABILITY_CDR_JOURNAL="$out/journal"
    export LUMINOR_OBSERVABILITY_ROUTING_JOURNAL="$out/routing"
fi
python3 -B "$repo/engines/opensips/compile-trunks.py" "$profile" --out opensips.cfg "${binding[@]}"
sed -i "1i mpath=\"$modules/\"" opensips.cfg
media_options=()
endpoint_driver="$here/check-p2-deferred-reinvite-sip.py"
endpoint_args=("$mode" "${LUMINOR_REINVITE_CANCEL:-1}")
cancel_side=${LUMINOR_REINVITE_CANCEL_SIDE:-caller}
[[ $cancel_side == caller || $cancel_side == callee ]]
prack_transaction=${LUMINOR_REINVITE_PRACK_TRANSACTION:-0}
prack_rack=${LUMINOR_REINVITE_PRACK_RACK:-0}
prack_sequence=${LUMINOR_REINVITE_PRACK_SEQUENCE:-0}
reliable_media=${LUMINOR_REINVITE_RELIABLE_MEDIA:-0}
reliable_media_enable=${LUMINOR_REINVITE_RELIABLE_MEDIA_ENABLE:-0}
reliable_early_final=${LUMINOR_REINVITE_RELIABLE_EARLY_FINAL:-0}
codec_policy=${LUMINOR_REINVITE_CODEC_POLICY:-0}
ng_readmission=${LUMINOR_REINVITE_NG_READMISSION:-0}
codec_bye=${LUMINOR_REINVITE_CODEC_BYE:-0}
commit_quota=${LUMINOR_REINVITE_CODEC_COMMIT_QUOTA:-0}
recovery=${LUMINOR_REINVITE_RECOVERY:-0}
recovery_bye=${LUMINOR_REINVITE_RECOVERY_BYE:-0}
recovery_cancel=${LUMINOR_REINVITE_RECOVERY_CANCEL:-0}
allocation_fault=${LUMINOR_LAB_RECOVERY_ALLOC:-}
send_failure=${LUMINOR_LAB_LOCAL_SEND_FAILURE:-}
[[ $w2_capture_only == 0 || ( $tm_destroy_observer == 0 && $recovery == 0 &&
    -z $allocation_fault && -z $send_failure && $codec_policy == 0 && $prack_transaction == 0 &&
    $prack_rack == 0 && $prack_sequence == 0 && $reliable_media == 0 && $codec_bye == 0 &&
    $commit_quota == 0 && $ng_readmission == 0 && $w2_hep == 0 && $w2_ng_loss == 0 &&
    ${LUMINOR_REINVITE_CANCEL:-1} == 1 ) ]]
[[ $tm_destroy_observer == 0 || ( $termination_failure == 0 && $recovery == 0 &&
    -z $allocation_fault && -z $send_failure && $codec_policy == 0 && $prack_transaction == 0 &&
    $prack_rack == 0 && $prack_sequence == 0 && $reliable_media == 0 &&
    $w2_hep == 0 && $w2_ng_loss == 0 && $cancel_side == caller ) ]]
[[ $recovery == 0 || $recovery == 1 ]]
[[ $recovery_bye == 0 || ( $recovery_bye == 1 && $recovery == 1 ) ]]
[[ $recovery_cancel == 0 || ( $recovery_cancel == 1 && $recovery == 1 && $recovery_bye == 0 ) ]]
if [[ $termination_failure == 1 ]]; then
    [[ $mode == deferred && $recovery == 1 && $recovery_cancel == 0 && $recovery_bye == 0 ]]
    [[ -z $allocation_fault && -z $send_failure ]]
elif [[ -n $allocation_fault ]]; then
    [[ $recovery_cancel == 1 && -z $send_failure ]]
    grep -Fxq 'Somente laboratório. OpenSIPS com falhas de alocação instrumentadas.' "$modules/../INSTRUMENTED"
    case $allocation_fault in
        invite-ctx|invite-key|cancel-ctx|cancel-key) ;;
        *) exit 2 ;;
    esac
elif [[ -n $send_failure ]]; then
    [[ $recovery_cancel == 1 && ( $send_failure == before-final || $send_failure == after-final ) ]]
    [[ ${LUMINOR_LAB_LOCAL_SEND_SIDE:-} =~ ^[01]$ ]]
    grep -Fxq 'local-send-failure' "$modules/../INSTRUMENTED"
    # INVITE and CANCEL can each occupy a worker while BYE must still run.
    sed -i 's/^udp_workers=2$/udp_workers=3/' opensips.cfg
    grep -Fxq 'udp_workers=3' opensips.cfg
elif [[ $tm_destroy_observer == 1 ]]; then
    grep -Fxq 'p7-tm-destroy-observer' "$modules/../INSTRUMENTED"
else
    [[ ! -e $modules/../INSTRUMENTED ]]
fi
if [[ $recovery == 1 ]]; then
    reliable_media=1
    reliable_media_enable=1
fi
[[ $prack_rack == 0 || ( $prack_rack == 1 && $prack_transaction != 1 && $mode == deferred ) ]]
[[ $prack_sequence == 0 || ( $prack_sequence == 1 && $prack_rack == 0 &&
    $prack_transaction != 1 && $mode == deferred ) ]]
[[ $reliable_media == 0 || ( $reliable_media == 1 && $prack_sequence == 0 && $prack_rack == 0 &&
    $prack_transaction != 1 && $mode == deferred ) ]]
[[ $reliable_media_enable == 0 || ( $reliable_media_enable == 1 && $reliable_media == 1 ) ]]
[[ $reliable_early_final == 0 || ( $reliable_early_final == 1 && $reliable_media_enable == 1 ) ]]
[[ $codec_policy == 0 || ( $codec_policy == 1 && $mode == deferred &&
    $prack_transaction == 0 && $prack_rack == 0 && $prack_sequence == 0 && $reliable_media == 0 ) ]]
[[ $ng_readmission == 0 || ( ( $ng_readmission == 1 || $ng_readmission == blackout ) && $codec_policy == 1 ) ]]
[[ $codec_bye == 0 || ( $codec_bye == 1 && $codec_policy == 1 && $ng_readmission == 0 ) ]]
[[ $commit_quota == 0 || ( $commit_quota == 1 && $codec_policy == 1 &&
    $ng_readmission == 0 && $codec_bye == 0 ) ]]
if [[ $mode == deferred ]]; then
    if [[ $commit_quota == 1 ]]; then
        media_options+=(--codec-direction-limits=0,0,1,1)
    elif [[ $codec_policy == 1 ]]; then
        media_options+=(--codec-direction-limits=2,2,1,1)
    else
        media_options+=(--codec-direction-limits=2,0,1,1)
    fi
    sed -i '/^loadmodule "rtp_relay\.so"/a modparam("rtp_relay", "codec_transactions", 1)\nmodparam("rtp_relay", "codec_deferred_reoffers", 1)' opensips.cfg
fi
engine_command=("$engine")
retry_mode=()
if [[ $ng_readmission == blackout ]]; then retry_mode=(--blackout); fi
if [[ $ng_readmission != 0 ]]; then
    # Keep the normal 60-second health interval. Limit the per-cookie wait in the lab.
    sed -i '/^loadmodule "rtpengine\.so"/a modparam("rtpengine", "rtpengine_retr", 2)' opensips.cfg
    engine_command=(python3 "$here/check-p2-ng-retry-readmission.py" "${retry_mode[@]}" -- "$engine")
fi
if [[ $codec_policy == 1 ]]; then
    endpoint_driver="$here/check-p2-deferred-codec-policy.py"
    endpoint_args=("$(realpath -e -- "${LUMINOR_CODEC_POLICY_G729:?G.729 tone required}")")
    if [[ $codec_bye == 1 ]]; then
        endpoint_driver="$here/check-p2-deferred-codec-bye.py"
        sed -i '/^loadmodule "tm\.so"/a modparam("tm", "fr_timeout", 2)\nmodparam("tm", "fr_inv_timeout", 5)' opensips.cfg
    elif [[ $ng_readmission == blackout ]]; then
        endpoint_driver="$here/check-p2-ng-retry-readmission.py"
        endpoint_args=(--blackout-call)
    elif [[ $commit_quota == 1 ]]; then
        endpoint_driver="$here/check-p2-deferred-codec-quota.py"
    fi
    for format in alaw mulaw; do
        ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=1' -ac 1 -f "$format" "source.$format"
    done
    sed -i '/^loadmodule "rtp_relay\.so"/a modparam("rtp_relay", "codec_transition_reoffers", 1)' opensips.cfg
    sed -i '/^loadmodule "b2b_entities\.so"/a modparam("b2b_entities", "script_req_route", "luminor_lab_codec_policy")' opensips.cfg
    cat >> opensips.cfg <<'CFG'

route[luminor_lab_codec_policy] {
    if ($si == "192.168.56.10" && is_method("INVITE") && has_totag()
            && $hdr(X-Luminor-Test-Codec-Transition) != NULL) {
        rtp_relay_select_codec_transition($hdr(X-Luminor-Test-Codec-Transition));
    }
}
CFG
fi
if [[ $prack_transaction == 1 || $prack_rack == 1 || $prack_sequence == 1 || $reliable_media == 1 ]]; then
    sed -i '/^loadmodule "b2b_entities\.so"/a modparam("b2b_entities", "passthru_prack", 1)' opensips.cfg
fi
if [[ $prack_rack == 1 ]]; then
    endpoint_driver="$here/check-p2-deferred-reinvite-sip-rack.py"
    endpoint_args=()
elif [[ $prack_sequence == 1 ]]; then
    endpoint_driver="$here/check-p2-deferred-reinvite-sip-sequence.py"
    endpoint_args=()
elif [[ $reliable_media == 1 ]]; then
    endpoint_driver="$here/check-p2-deferred-reinvite-sip-reliable-media.py"
    endpoint_args=()
    if [[ $reliable_media_enable == 1 ]]; then
        sed -i '/^loadmodule "rtp_relay\.so"/a modparam("rtp_relay", "codec_reliable_reoffers", 1)' opensips.cfg
    fi
    if [[ $recovery == 1 ]]; then
        [[ $reliable_early_final == 0 ]]
        endpoint_driver="$here/check-p2-recovery-reinvite.py"
        if [[ $recovery_bye == 1 ]]; then
            endpoint_driver="$here/check-p2-recovery-reinvite-bye.py"
        elif [[ $recovery_cancel == 1 ]]; then
            if [[ -n $allocation_fault ]]; then
                endpoint_driver="$here/check-p2-recovery-reinvite-allocation.py"
            elif [[ -n $send_failure ]]; then
                endpoint_driver="$here/check-p2-recovery-reinvite-send-failure.py"
            else
                endpoint_driver="$here/check-p2-recovery-reinvite-cancel.py"
            fi
        fi
        sed -i '/^loadmodule "rtp_relay\.so"/a modparam("rtp_relay", "codec_recovery_reoffers", 1)' opensips.cfg
    fi
    if [[ $reliable_early_final == 1 ]]; then
        endpoint_args+=(--early-final)
    fi
elif [[ $prack_transaction == 1 ]]; then
    endpoint_args+=(--prack-transaction)
fi
if [[ -n $snippet ]]; then
    awk -v file="$snippet" '/^route[[:space:]]*\{/ && !done {while ((getline s < file)>0) print s; done=1} {print}' \
        opensips.cfg > opensips-test.cfg
    mv opensips-test.cfg opensips.cfg
fi
if [[ $cancel_side == callee ]]; then
    [[ $mode == deferred && ${LUMINOR_REINVITE_CANCEL:-1} == 1 &&
        $endpoint_driver == "$here/check-p2-deferred-reinvite-sip.py" && $prack_transaction == 0 ]]
    endpoint_args+=(--cancel-side "$cancel_side")
fi
if [[ $w2_journal == 1 ]]; then
    [[ -z $snippet && $codec_policy == 0 && $prack_transaction == 0 && $prack_rack == 0 &&
        $prack_sequence == 0 && $recovery == 0 ]]
    [[ $reliable_media == 0 || ( $reliable_media_enable == 1 && $w2_ng_loss == 0 && $w2_hep == 0 ) ]]
    if [[ $tm_destroy_observer == 1 ]]; then
        endpoint_driver="$here/check-p7-w2-transport-tm.py"
        endpoint_args=(--codec "$w2_codec")
    else
        endpoint_args+=(--codec "$w2_codec")
    fi
    if [[ $w2_ng_loss == 1 ]]; then
        sed -i '/^loadmodule "rtpengine\.so"/a modparam("rtpengine", "rtpengine_retr", 2)' opensips.cfg
        engine_command=(python3 -B "$here/check-p2-ng-retry-readmission.py" --w2-receipts -- "$engine")
    fi
    if [[ $w2_hep == 1 ]]; then endpoint_args+=(--rtcp-report-blocks); fi
    sed -i '/^modparam("rtp_relay", "media_observations", 1)$/a modparam("rtp_relay", "media_rtcp_windows", 2)' opensips.cfg
    sed -i "/subscribe_event(\"E_LUMINOR_MEDIA_OBSERVATION\"/a\    subscribe_event(\"E_LUMINOR_RTCP_WINDOW\", \"flatstore:$out/windows.w2\");" opensips.cfg
    grep -Fxq 'modparam("rtp_relay", "media_rtcp_windows", 2)' opensips.cfg
    grep -Fq "flatstore:$out/windows.w2" opensips.cfg
    if [[ -n $w2_unix_socket ]]; then
        media_options+=("--homer-unix=$w2_unix_socket")
    else
        media_options+=(--homer=127.0.0.1:19063)
    fi
    media_options+=(--homer-id=271 --homer-enable-rtcp-monologues)
fi
opensips -C -f opensips.cfg > opensips-parse.log 2>&1
sha256sum "$engine" "$modules/rtpengine.so" "$modules/rtp_relay.so" > engine-sha256.txt
if [[ $prack_rack == 1 || $prack_sequence == 1 || $reliable_media == 1 || $codec_bye == 1 ]]; then
    sha256sum "$modules/b2b_entities.so" "$modules/b2b_logic.so" "$modules/tm.so" >> engine-sha256.txt
fi

engine_pid= sip_pid= capture_pid= hep_pid=
cleanup() {
    for pid in "$sip_pid" "$engine_pid" "$capture_pid" "$hep_pid"; do
        if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
if [[ $w2_journal == 1 && -z $w2_unix_socket ]]; then
    python3 -B "$here/check-p7-rtcp-hep.py" --discard > hep-listener.log 2>&1 &
    hep_pid=$!
    for _ in {1..60}; do
        if grep -Fxsq ready hep-listener.log; then break; fi
        kill -0 "$hep_pid"
        sleep .05
    done
    grep -Fxq ready hep-listener.log
fi
start_capture() {
    tcpdump --immediate-mode -B 4096 -i lo -U -w call.pcap 'udp' >tcpdump.log 2>&1 &
    capture_pid=$!
}
if [[ $termination_failure == 0 && $w2_journal == 0 ]]; then start_capture; fi
media_timeout=15
if [[ $codec_bye == 1 || $tm_destroy_observer == 1 ]]; then media_timeout=120; fi
"${engine_command[@]}" --config-file=none --foreground --log-stderr --table=-1 \
    --interface=192.168.56.20 --listen-ng=127.0.0.1:2223 --port-min=34000 --port-max=34199 \
    --delete-delay=0 --offer-timeout="$media_timeout" --silent-timeout="$media_timeout" --timeout="$media_timeout" \
    "${media_options[@]}" >rtpengine.log 2>&1 &
engine_pid=$!
python3 "$repo/lab/rtpengine_ng.py" --wait 5 ping >/dev/null
if [[ $termination_failure == 1 || $w2_journal == 1 ]]; then
    # Exclude startup pings sent before the relay can receive datagrams.
    start_capture
    for _ in {1..50}; do
        if grep -qs 'listening on' tcpdump.log; then break; fi
        kill -0 "$capture_pid"
        sleep .02
    done
    grep -qs 'listening on' tcpdump.log
fi
opensips -F -f opensips.cfg >opensips.log 2>&1 &
sip_pid=$!
for _ in {1..50}; do
    if ss -H -lun 'sport = :5060' | grep -F '192.168.56.20:5060'; then break; fi
    kill -0 "$sip_pid"
    sleep .1
done
set +e
python3 "$endpoint_driver" "${endpoint_args[@]}" | tee endpoints.jsonl
result=${PIPESTATUS[0]}
set -e
sleep .1
kill -INT "$capture_pid"
wait "$capture_pid"
capture_pid=
if [[ $w2_capture_only == 1 ]]; then
    # Preserve the complete wire and flatstore evidence; only the offline
    # auditor may report the final result of this scenario.
    if ((result != 0)); then exit "$result"; fi
    kill -TERM "$sip_pid"
    wait "$sip_pid"
    sip_pid=
    grep -Fxq '0 packets dropped by kernel' tcpdump.log
    if grep -E 'runtime error:|UndefinedBehaviorSanitizer' rtpengine.log; then exit 1; fi
    printf '%s\n' 'W2_CAPTURE_READY_FOR_OFFLINE_AUDIT'
    exit 0
fi
tshark -n -r call.pcap -Y '(udp.port == 2223 || udp.port == 5060) && udp.payload' \
    -T fields -e frame.number -e ip.src -e ip.dst -e udp.srcport -e udp.dstport -e udp.payload > signaling-wire.tsv
if [[ $prack_sequence == 1 ]]; then
    python3 "$endpoint_driver" --check-wire . > rack-sequence-wire.json
elif [[ $reliable_media == 1 ]]; then
    python3 "$endpoint_driver" --check-wire . > reliable-media-wire.json
fi
if (( result != 0 )); then exit "$result"; fi
if [[ $tm_destroy_observer == 1 ]]; then
    kill -0 "$sip_pid"
    python3 -B "$here/check-p7-tm-destroy-observer.py" call.pcap opensips.log > tm-destroyed.json
fi
if [[ $w2_journal == 1 ]]; then
    # Flush the writer before reading the final sequence.
    kill -TERM "$sip_pid"
    wait "$sip_pid"
    sip_pid=
    grep -Fxq '0 packets dropped by kernel' tcpdump.log
    journal_args=(call.pcap windows.w2 journal)
    if [[ $reliable_media == 1 ]]; then
        journal_args+=(--reliable)
    fi
    if [[ $w2_ng_loss == 1 ]]; then
        python3 -B "$here/check-p2-ng-retry-readmission.py" --w2-receipts --audit ng-readmission.jsonl
        journal_args+=(--ng-retries)
    fi
    if [[ $tm_destroy_observer == 1 ]]; then
        python3 -B "$here/check-p7-w2-transport-lifecycle.py" . > transport-lifecycle.json
    else
        python3 -B "$here/check-p7-w2-deferred-sip-journal.py" "${journal_args[@]}" > w2-journal.json
    fi
    if [[ $w2_hep == 1 && -z $w2_unix_socket ]]; then
        tshark -n -r call.pcap -Y 'udp.dstport == 19063 && udp.payload' -T fields -e udp.payload > windows.hex
        test -s windows.hex
    elif [[ -n $w2_unix_socket ]]; then
        # The orchestrator owns Unix datagram evidence and the durable queue.
        printf 'W2_HEP_TRANSPORT=unix\n'
    fi
fi
if [[ $termination_failure == 1 ]]; then
    sha256sum call.pcap journal routing > fallback-sha256.txt
    grep -Fxq '0 packets dropped by kernel' tcpdump.log
fi
if [[ $codec_policy == 1 ]]; then
    if [[ $ng_readmission != blackout ]]; then
        python3 "$endpoint_driver" --check-wire . > codec-policy-wire.json
    fi
    if [[ $ng_readmission != 0 ]]; then
        python3 "$here/check-p2-ng-retry-readmission.py" "${retry_mode[@]}" --audit ng-readmission.jsonl
    fi
    sha256sum call.pcap > call-sha256.txt
    grep -Fxq '0 packets dropped by kernel' tcpdump.log
elif [[ $prack_rack == 1 ]]; then
    python3 "$endpoint_driver" --check-wire . > rack-wire.json
elif [[ $prack_transaction != 1 && $prack_sequence != 1 && $reliable_media != 1 && $tm_destroy_observer != 1 ]]; then
    python3 "$here/check-p2-deferred-reinvite-wire.py" "$mode" signaling-wire.tsv \
        "${LUMINOR_REINVITE_CANCEL:-1}" "$cancel_side" > ng-summary.json
fi
if grep -E 'runtime error:|UndefinedBehaviorSanitizer' rtpengine.log; then exit 1; fi
