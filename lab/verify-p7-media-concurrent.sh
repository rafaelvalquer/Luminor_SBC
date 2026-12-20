#!/usr/bin/env bash
# Disposable Debian container or Linux network namespace with no external interfaces.
set -euo pipefail
umask 077
[[ $# -le 2 && $EUID == 0 && $(ip -o link show | wc -l) == 1 ]]
if [[ ! -f /.dockerenv ]]; then
    [[ ${LUMINOR_LAB_NETNS:-0} == 1 && ! /proc/self/ns/net -ef /proc/1/ns/net ]]
fi
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
ip link show lo >/dev/null
sip_bin=$(realpath -e -- "${LUMINOR_LAB_OPENSIPS_BIN:-$(command -v opensips)}")
[[ -x $sip_bin ]]

repo=$(cd "$(dirname "$0")/.." && pwd)
proof=$(realpath -e -- "${1:-/proof}")
for artifact in call.pcap journal routing opensips.log rtpengine.log tcpdump.log wire.log profile.json correlation.json; do
    [[ ! -e "$proof/$artifact" && ! -L "$proof/$artifact" ]]
done
candidate=
candidate_modules=(tm rtp_relay b2b_logic b2b_entities rtpengine)
if [[ $# == 2 ]]; then
    candidate=$(realpath -e -- "$2")
    for module in "${candidate_modules[@]}"; do
        [[ -f $candidate/$module.so && ! -L $candidate/$module.so ]]
    done
fi
root=$(mktemp -d /dev/shm/luminor-media-concurrent.XXXXXX)
moddir="$root/modules"
mkdir -m 0755 "$moddir"
for module in /usr/lib/x86_64-linux-gnu/opensips/modules/*.so; do ln -s "$module" "$moddir/"; done

export PYTHONDONTWRITEBYTECODE=1
sip= media= capture= writer= hep_sink=
addresses=()
cleanup() {
    if [[ -n $writer ]]; then kill -CONT "$writer" 2>/dev/null || true; fi
    if [[ -n $capture ]]; then kill -INT "$capture" 2>/dev/null || true; wait "$capture" || true; fi
    for pid in "$sip" "$media" "$hep_sink"; do
        if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    for address in "${addresses[@]}"; do ip addr del "$address/32" dev lo || true; done
    rm -rf -- "$root"
}
trap cleanup EXIT

if [[ -n $candidate ]]; then
    for module in "${candidate_modules[@]}"; do
        ln -sfn "$candidate/$module.so" "$moddir/$module.so"
    done
fi

ip link set lo up
for address in 192.168.56.{10,11,20,30,31,32,33}; do
    ip addr add "$address/32" dev lo
    addresses+=("$address")
done

python3 "$repo/lab/check-p7-media-concurrent-fixture.py" --profile "$proof/profile.json"
binding=()
shutdown=${LUMINOR_MEDIA_TEST_SHUTDOWN:-0}
abandoned=${LUMINOR_MEDIA_TEST_ABANDONED_TICKET:-0}
abandoned_timeout=${LUMINOR_MEDIA_TEST_ABANDONED_TIMEOUT:-0}
abandoned_startup=${LUMINOR_MEDIA_TEST_ABANDONED_STARTUP:-0}
if [[ $abandoned_startup == 1 ]]; then
    [[ $abandoned == 1 && $abandoned_timeout == 0 ]]
    export LUMINOR_MEDIA_FIXTURE_STARTUP_MARKER="$root/published.marker"
else
    unset LUMINOR_MEDIA_FIXTURE_STARTUP_MARKER
fi
quality=${LUMINOR_MEDIA_TEST_RTCP_QUALITY:-0}
native_quality=${LUMINOR_MEDIA_TEST_NATIVE_RTCP_QUALITY:-0}
quality_fallback=${LUMINOR_MEDIA_TEST_EXPECT_RTCP_FALLBACK:-0}
if [[ $native_quality == 1 ]]; then
    [[ $quality == 1 && ${LUMINOR_MEDIA_OBSERVATIONS:-0} == 1 && -n $candidate ]]
fi
if [[ $quality_fallback == 1 ]]; then [[ $native_quality == 1 ]]; fi
source_switch=${LUMINOR_MEDIA_TEST_RTCP_SOURCE_SWITCH:-0}
[[ $source_switch == 0 || ( $source_switch == 1 && $native_quality == 1 && $quality_fallback == 0 ) ]]
switch_probe=()
if [[ $source_switch == 1 ]]; then switch_probe=(--rtcp-source-switch); fi
hep=${LUMINOR_MEDIA_TEST_RTCP_HEP:-0}
[[ $hep == 0 || ( $hep == 1 && $source_switch == 1 ) ]]
rtcp_capture_bin=${LUMINOR_MEDIA_TEST_RTCP_CAPTURE_BINARY:-}
rtcp_capture_state=${LUMINOR_MEDIA_TEST_RTCP_CAPTURE_STATE:-}
rtcp_capture_socket=${LUMINOR_MEDIA_TEST_RTCP_CAPTURE_SOCKET:-}
if [[ -n $rtcp_capture_bin ]]; then
    [[ $hep == 1 && $rtcp_capture_bin == /* && -x $rtcp_capture_bin &&
        $rtcp_capture_state == /* && -d $rtcp_capture_state && $rtcp_capture_socket == /* ]]
fi
hep_monologues=${LUMINOR_MEDIA_TEST_RTCP_HEP_MONOLOGUES:-0}
[[ $hep_monologues == 0 || ( $hep_monologues == 1 && $hep == 1 ) ]]
monologue_probe=()
if [[ $hep_monologues == 1 ]]; then monologue_probe=(--rtcp-monologues); fi
hep_receipts=${LUMINOR_MEDIA_TEST_RTCP_HEP_RECEIPTS:-0}
[[ $hep_receipts == 0 || ( $hep_receipts == 1 && $hep_monologues == 1 ) ]]
if [[ $hep_receipts == 1 ]]; then monologue_probe+=(--rtcp-receipts); fi
window_journal=${LUMINOR_MEDIA_TEST_RTCP_WINDOW_JOURNAL:-0}
[[ $window_journal == 0 || ( ( $window_journal == 1 || $window_journal == 2 ) && $hep_receipts == 1 ) ]]
window_reinvite=${LUMINOR_MEDIA_TEST_RTCP_WINDOW_REINVITE:-0}
[[ $window_reinvite == 0 || ( $window_reinvite == 1 && $window_journal != 0 ) ]]
reinvite_probe=()
if [[ $window_reinvite == 1 ]]; then reinvite_probe=(--rtcp-window-reinvite); fi
rtcp_unix_socket=${LUMINOR_MEDIA_TEST_RTCP_UNIX_SOCKET:-}
rtcp_unix_queue=${LUMINOR_MEDIA_TEST_RTCP_UNIX_QUEUE:-}
if [[ -n $rtcp_unix_socket ]]; then
    [[ -z $rtcp_capture_bin && $hep == 1 && $window_reinvite == 1 && $window_journal == 2 &&
        $rtcp_unix_socket == /* && -S $rtcp_unix_socket &&
        $rtcp_unix_queue == /* && -d $rtcp_unix_queue ]]
fi

if [[ $hep == 1 ]]; then
    for artifact in hep-listener.log hep.json; do
        [[ ! -e "$proof/$artifact" && ! -L "$proof/$artifact" ]]
    done
fi
quality_probe=()
quality_daemon=()
if [[ $quality == 1 ]]; then
    [[ $shutdown == 0 && $abandoned == 0 && ${LUMINOR_MEDIA_TEST_ROTATION:-0} == 0 ]]
    quality_probe=(--rtcp-quality "${switch_probe[@]}" "${reinvite_probe[@]}")
    quality_daemon=(--mos=lq)
fi
if [[ $abandoned_timeout == 1 ]]; then [[ $abandoned == 1 ]]; fi
if [[ $abandoned_timeout != 1 ]]; then unset LUMINOR_MEDIA_TEST_ABANDONED_TIMEOUT; fi
rotation=${LUMINOR_MEDIA_TEST_ROTATION:-0}
prometheus=${LUMINOR_MEDIA_TEST_PROMETHEUS:-0}
if [[ $prometheus == 1 ]]; then [[ $rotation == 1 && -n $candidate ]]; fi
if [[ $shutdown == 1 || $rotation == 1 ]]; then [[ ${LUMINOR_MEDIA_OBSERVATIONS:-0} == 1 ]]; fi
[[ ! ( $shutdown == 1 && $rotation == 1 ) ]]
if [[ $abandoned == 1 ]]; then
    [[ ${LUMINOR_MEDIA_OBSERVATIONS:-0} == 1 && $shutdown == 0 && $rotation == 0 && $prometheus == 0 ]]
fi
if [[ ${LUMINOR_MEDIA_OBSERVATIONS:-0} == 1 ]]; then
    binding=(--media-observations)
elif [[ ${LUMINOR_MEDIA_ATTEMPT_BINDING:-0} == 1 ]]; then
    binding=(--media-attempt-binding)
fi
identity=${LUMINOR_LAB_NG_CONTEXT_IDENTITY:-0}
[[ $identity == 0 || $identity == 1 ]]
identity_args=()
if [[ $identity == 1 ]]; then identity_args=(--ng-context-identity); fi
LUMINOR_OBSERVABILITY_NODE=fixture-node LUMINOR_OBSERVABILITY_GENERATION="$(openssl rand -hex 16)" \
    LUMINOR_OBSERVABILITY_CDR_SOCKET="$root/evi.sock" LUMINOR_OBSERVABILITY_CDR_JOURNAL="$root/journal" \
    LUMINOR_OBSERVABILITY_ROUTING_JOURNAL="$root/routing" \
    python3 "$repo/engines/opensips/compile-trunks.py" "$proof/profile.json" --out "$root/sip.cfg" "${binding[@]}" "${identity_args[@]}"
if (( ${#binding[@]} )); then
    sed -i -e '1i log_level=3' \
        -e '/^loadmodule "rtp_relay.so"$/a modparam("rtp_relay", "test_media_attempt_log", 1)' "$root/sip.cfg"
fi
if [[ $native_quality == 1 ]]; then
    sed -i '/^modparam("rtp_relay", "media_observations", 1)$/a modparam("rtp_relay", "media_rtcp_quality", 1)' "$root/sip.cfg"
    grep -Fxq 'modparam("rtp_relay", "media_rtcp_quality", 1)' "$root/sip.cfg"
fi
if [[ $window_journal != 0 ]]; then
    sed -i "/^modparam(\"rtp_relay\", \"media_observations\", 1)\$/a modparam(\"rtp_relay\", \"media_rtcp_windows\", $window_journal)" "$root/sip.cfg"
    grep -Fxq "modparam(\"rtp_relay\", \"media_rtcp_windows\", $window_journal)" "$root/sip.cfg"
    sed -i "/subscribe_event(\"E_LUMINOR_MEDIA_OBSERVATION\"/a\    subscribe_event(\"E_LUMINOR_RTCP_WINDOW\", \"flatstore:$root/windows\");" "$root/sip.cfg"
    grep -Fq "flatstore:$root/windows" "$root/sip.cfg"
fi
if [[ $prometheus == 1 ]]; then
    LUMINOR_SBC_SIP_METRICS=1 LUMINOR_PATCHED_MODULE_DIR="$candidate" \
        bash "$repo/installer/opensips-runtime.sh" --prepare "$root/sip.cfg" "$root/sip.runtime.cfg"
    mv "$root/sip.runtime.cfg" "$root/sip.cfg"
fi
if [[ $shutdown == 1 || $rotation == 1 || $abandoned == 1 ]]; then
    sed -i "/^loadmodule \"tm.so\"$/a loadmodule \"mi_datagram.so\"\nmodparam(\"mi_datagram\", \"socket_name\", \"$root/server.sock\")\nmodparam(\"mi_datagram\", \"unix_socket_mode\", 0600)" "$root/sip.cfg"
fi
sed -i "1i mpath=\"$moddir/\"" "$root/sip.cfg"
chown opensips:opensips "$root" "$root/sip.cfg"
if [[ $rotation == 1 ]]; then
    install -m 0640 -o opensips -g opensips /dev/null "$root/routing"
fi
as_opensips=(setpriv --reuid=opensips --regid=opensips --clear-groups)
"${as_opensips[@]}" "$sip_bin" -C -f "$root/sip.cfg"

capture_filter='udp port 5060 or udp port 2223 or udp portrange 20000-20199'
if [[ -n $rtcp_unix_socket ]]; then
    quality_daemon+=(--homer-unix="$rtcp_unix_socket" --homer-id=271 --homer-enable-rtcp-monologues)
elif [[ $hep == 1 ]]; then
    capture_ready='^ready$'
    if [[ -n $rtcp_capture_bin ]]; then
        "$rtcp_capture_bin" capture-rtcp --listen 127.0.0.1:19063 --source 127.0.0.1 \
            --capture-id 271 --node fixture-node --state-dir "$rtcp_capture_state" --socket "$rtcp_capture_socket" \
            >"$proof/hep-listener.log" 2>&1 &
        capture_ready='RTCP capture ready'
    else
        python3 -B "$repo/lab/check-p7-rtcp-hep.py" --discard >"$proof/hep-listener.log" 2>&1 &
    fi
    hep_sink=$!
    for _ in {1..60}; do
        if grep -Eq "$capture_ready" "$proof/hep-listener.log"; then break; fi
        kill -0 "$hep_sink"
        sleep .05
    done
    grep -Eq "$capture_ready" "$proof/hep-listener.log"
    quality_daemon+=(--homer=127.0.0.1:19063 --homer-id=271)
    if [[ $hep_monologues == 1 ]]; then quality_daemon+=(--homer-enable-rtcp-monologues); fi
    capture_filter+=' or udp port 19063'
fi

rtpengine --config-file=none --foreground --log-stderr --table=-1 --interface=192.168.56.20 \
    --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=20199 --delete-delay=0 "${quality_daemon[@]}" >"$proof/rtpengine.log" 2>&1 &
media=$!
python3 "$repo/lab/rtpengine_ng.py" --wait 8 ping >/dev/null

start_capture() {
    local output=$1
    tcpdump --immediate-mode -ni lo -U -w "$output/call.pcap" \
        "$capture_filter" >"$output/tcpdump.log" 2>&1 &
    capture=$!
    for _ in {1..50}; do
        if grep -qs 'listening on' "$output/tcpdump.log"; then break; fi
        kill -0 "$capture"
        sleep .1
    done
    grep -q 'listening on' "$output/tcpdump.log"
}

stop_capture() {
    local output=$1
    kill -INT "$capture"
    wait "$capture"
    capture=
    grep -Fx '0 packets dropped by kernel' "$output/tcpdump.log"
}

start_capture "$proof"

"${as_opensips[@]}" "$sip_bin" -F -f "$root/sip.cfg" >"$proof/opensips.log" 2>&1 &
sip=$!
if [[ $abandoned_startup == 1 ]]; then
    result=0
    wait "$sip" || result=$?
    sip=
    stop_capture "$proof"
    [[ $result == 1 && ! -s $root/routing ]]
    grep -Fq 'P7 fixture interrupted startup after RUNNING with a pending ticket' "$proof/opensips.log"
    grep -Fq 'ordered shutdown deadline expired' "$proof/opensips.log"
    ! grep -Fq 'media writer skipped' "$proof/opensips.log"
    printf 'PASS: incomplete startup preserved the unpublished head and failed cleanly\n'
    exit
fi
for _ in {1..80}; do
    if ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'; then break; fi
    kill -0 "$sip"
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'
if [[ $abandoned == 1 ]]; then
    for _ in {1..100}; do
        if grep -q 'P7 fixture published the second media slot' "$proof/opensips.log"; then break; fi
        kill -0 "$sip"
        sleep .02
    done
    grep -q 'P7 fixture reserved the first media slot' "$proof/opensips.log"
    grep -q 'P7 fixture published the second media slot' "$proof/opensips.log"
    [[ ! -s $root/routing ]]
    shutdown_writer=$("${as_opensips[@]}" env PYTHONPATH="$repo/lab" python3 - "$root" "$sip" <<'PY'
from pathlib import Path
import sys
import time

from opensips_statistics import request_mi

directory = Path(sys.argv[1])
for _ in range(100):
    try:
        if request_mi(directory, "sr_get_status", {"group": "core"}).get("Details") == "running":
            workers = request_mi(directory, "ps")["Processes"]
            if any(worker["Type"] == "attendant" and worker["PID"] == int(sys.argv[2]) for worker in workers):
                (writer,) = [worker["PID"] for worker in workers if worker["Type"] == "Luminor media writer"]
                assert type(writer) is int and writer > 1
                print(writer)
                break
    except (OSError, RuntimeError):
        pass
    time.sleep(.01)
else:
    raise RuntimeError("OpenSIPS did not finish initialization before the negative control")
PY
)
    [[ $(awk '/^PPid:/ {print $2}' "/proc/$shutdown_writer/status") == "$sip" ]]
    kill -TERM "$sip"
    if [[ ${LUMINOR_MEDIA_TEST_EXTRA_WRITER_TERM:-0} == 1 ]]; then
        for _ in {1..100}; do
            if grep -q 'P7 fixture producer holds its reservation during shutdown' "$proof/opensips.log"; then break; fi
            sleep .01
        done
        grep -q 'P7 fixture producer holds its reservation during shutdown' "$proof/opensips.log"
        [[ $(awk '/^PPid:/ {print $2}' "/proc/$shutdown_writer/status") == "$sip" ]]
        kill -TERM "$shutdown_writer"
    fi
    result=0
    wait "$sip" || result=$?
    sip=
    stop_capture "$proof"
    if [[ $abandoned_timeout == 1 ]]; then
        [[ $result == 1 && ! -s $root/routing ]]
        grep -Fq 'ordered shutdown deadline expired' "$proof/opensips.log"
        ! grep -Fq 'media writer skipped' "$proof/opensips.log"
        printf 'PASS: timeout preserved the unpublished head and failed cleanly\n'
        exit
    fi
    [[ $result == 0 ]]
    if [[ ! -s $root/routing ]]; then
        echo 'P7 fixture recovered no published observation after the abandoned reservation' >&2
        exit 1
    fi
    install -m 0600 "$root/routing" "$proof/routing"
    python3 "$repo/lab/check-p7-abandoned-media-ticket.py" "$proof" > "$proof/abandoned-ticket.json"
    exit
fi
if [[ $prometheus == 1 ]]; then
    python3 "$repo/lab/check-p7-media-rotation.py" "$root" --scrape 0 >"$proof/scrapes-before.json"
fi
if [[ $shutdown == 1 ]]; then
    writer=$("${as_opensips[@]}" env PYTHONPATH="$repo/lab" python3 - "$root" <<'PY'
from pathlib import Path
import sys
from opensips_statistics import request_mi

pids = [process["PID"] for process in request_mi(Path(sys.argv[1]), "ps")["Processes"]
        if process["Type"] == "Luminor media writer"]
assert len(pids) == 1 and type(pids[0]) is int and pids[0] > 1
print(pids[0])
PY
)
    [[ $(awk '/^PPid:/ {print $2}' "/proc/$writer/status") == "$sip" ]]
    kill -STOP "$writer"
fi
python3 "$repo/lab/check-p7-media-concurrent-fixture.py" "${quality_probe[@]}" | tee "$proof/wire.log"
if [[ $shutdown == 1 ]]; then
    "${as_opensips[@]}" env PYTHONPATH="$repo/lab" python3 - "$root" >"$proof/shutdown-metrics.json" <<'PY'
import json
from pathlib import Path
import sys
from opensips_statistics import sample_statistics

expected = {f"rtp_relay:media_observations_{key}": 0 for key in
            ("queue_busy", "queue_full", "queue_closed", "evi_unavailable", "evi_error", "evi_ok")}
expected["rtp_relay:media_observations_enqueued"] = 4
sample = sample_statistics(Path(sys.argv[1]), expected.keys())
assert sample == expected, sample
print(json.dumps(sample, sort_keys=True))
PY
    [[ $(grep -c '^m1|' "$root/routing" || true) == 0 ]]
    kill -TERM "$sip"
    for _ in {1..100}; do
        if grep -q 'terminated, still waiting' "$proof/opensips.log"; then break; fi
        sleep .02
    done
    grep -q 'terminated, still waiting' "$proof/opensips.log"
    kill -CONT "$writer"
    writer=
    wait "$sip"
    sip=
    [[ $(grep -c '^m1|' "$root/routing") == 4 ]]
fi
save_round() {
    local output=$1 expected_rows=4
    if [[ ${LUMINOR_MEDIA_OBSERVATIONS:-0} == 1 ]]; then
        local expected_quality=0 out_media=media.m1
        if [[ $native_quality == 1 ]]; then
            out_media=media.mixed
            if [[ $quality_fallback == 0 ]]; then expected_quality=$((2 - source_switch)); fi
        fi
        for _ in {1..30}; do
            if [[ $(grep -Ec '^m[12][|]' "$root/routing") == 4 ]]; then break; fi
            sleep .1
        done
        grep -E '^m[12][|]' "$root/routing" >"$output/$out_media"
        [[ $(wc -l <"$output/$out_media") == 4 ]]
        if [[ $window_reinvite == 0 ]]; then
            [[ $(grep -c '^m2|' "$output/$out_media" || true) == "$expected_quality" ]]
        fi
        expected_rows=8
    fi
    tail -n 14 "$root/journal" >"$output/journal"
    install -m 0600 "$root/routing" "$output/routing"
    grep '^r1|' "$output/routing" >"$output/attempts.r1"
    [[ $(wc -l <"$output/journal") == 14 && $(wc -l <"$output/attempts.r1") == 4 ]]
    [[ $(wc -l <"$output/routing") == "$expected_rows" ]]
    stop_capture "$output"
}

[[ $(wc -l <"$root/journal") == 14 ]]
save_round "$proof"
if [[ $quality == 1 && $window_reinvite == 0 ]]; then
    python3 "$repo/lab/check-p7-media-call-correlation.py" "$proof/call.pcap" "$proof/journal" "$proof/attempts.r1" \
        --concurrent "${quality_probe[@]}" "${monologue_probe[@]}" >"$proof/correlation.json"
fi
if [[ $hep == 1 && $window_reinvite == 0 ]]; then
    python3 -B "$repo/lab/check-p7-rtcp-hep.py" "$proof/call.pcap" \
        --correlation "$proof/correlation.json" >"$proof/hep.json"
fi
if [[ $window_journal != 0 ]]; then
    expected_windows=$((4 + 4 * window_reinvite))
    for _ in {1..30}; do
        if [[ -f "$root/windows" ]] && [[ $(wc -l <"$root/windows") == "$expected_windows" ]]; then break; fi
        sleep .1
    done
    window_version=w$window_journal
    window_proof="$proof/windows.$window_version"
    install -m 0600 "$root/windows" "$window_proof"
    if [[ $window_reinvite == 1 ]]; then
        hep_proof=()
        if [[ -n $rtcp_unix_socket ]]; then
            for _ in {1..50}; do
                queued=("$rtcp_unix_queue/"*.cdr)
                if [[ ${#queued[@]} == 28 ]]; then break; fi
                sleep .1
            done
            python3 -B "$repo/lab/export-p7-rtcp-queue.py" "$rtcp_unix_queue" >"$proof/windows.hex"
            [[ $(wc -l <"$proof/windows.hex") == 28 ]]
            hep_proof=(--hep-payloads "$proof/windows.hex")
        fi
        python3 -B "$repo/lab/check-p7-rtcp-window-reinvite.py" "$proof/call.pcap" \
            "$window_proof" "$proof/journal" "$proof/attempts.r1" --version "$window_version" "${hep_proof[@]}" >"$proof/windows.log"
    else
        python3 -B "$repo/lab/check-p7-rtcp-window-journal.py" "$proof/call.pcap" \
            "$proof/correlation.json" "$window_proof" --version "$window_version" >"$proof/windows.log"
    fi
fi
if [[ $rotation == 1 ]]; then
    rotation_probe=()
    if [[ $prometheus == 1 ]]; then
        python3 "$repo/lab/check-p7-media-rotation.py" "$root" --scrape 4 >"$proof/scrapes-at-rotation.json"
        rotation_probe=(--scrape-during)
    fi
    "${as_opensips[@]}" python3 "$repo/lab/check-p7-media-rotation.py" "$root" --rotate "$sip" \
        "${rotation_probe[@]}" >"$proof/rotation.json"
    cmp "$proof/routing" "$root/routing.sealed"
    post="$proof/post-rotation"
    mkdir -m 0755 "$post"
    cp -- "$proof/opensips.log" "$proof/opensips.pre-rotation.log"
    pre_lines=$(wc -l <"$proof/opensips.pre-rotation.log")
    start_capture "$post"
    python3 "$repo/lab/check-p7-media-concurrent-fixture.py" | tee "$post/wire.log"
    [[ $(wc -l <"$root/journal") == 28 ]]
    save_round "$post"
    tail -n "+$((pre_lines + 1))" "$proof/opensips.log" >"$post/opensips.log"
    cmp "$proof/routing" "$root/routing.sealed"
    "${as_opensips[@]}" python3 "$repo/lab/check-p7-media-rotation.py" "$root" --count 8 >"$post/counters.json"
    if [[ $prometheus == 1 ]]; then
        python3 "$repo/lab/check-p7-media-rotation.py" "$root" --scrape 8 >"$post/scrapes-after.json"
        python3 "$repo/lab/check-p7-media-rotation.py" "$root" --trace >"$proof/prometheus-history.json"
    fi
fi
