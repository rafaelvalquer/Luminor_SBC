#!/usr/bin/env bash
# Audit every captured regular re-INVITE scenario without running any service.
set -euo pipefail
umask 077
export LC_ALL=C
[[ $# == 2 ]]
input=$(realpath -e -- "$1")
out=$(realpath -m -- "$2")
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
[[ $(cat "$input/status") == 0 && -f $input/invariants.diff && ! -s $input/invariants.diff ]]
cmp -s "$input/before.txt" "$input/after.txt"
files=(before.txt after.txt invariants.diff)
for codec in PCMA PCMU; do
    for side in caller callee; do
        case_name=$codec-$side
        grep -Fxq 'W2_CAPTURE_READY_FOR_OFFLINE_AUDIT' "$input/$case_name.log"
        files+=("$case_name.log" "$case_name/endpoints.jsonl" "$case_name/tcpdump.log"
            "$case_name/rtpengine.log" "$case_name/call.pcap" "$case_name/windows.w2" "$case_name/journal")
    done
done
(cd "$input" && sha256sum -- "${files[@]}") | cmp -s - "$input/evidence-sha256.txt"
mkdir -m 0700 -- "$out"
for codec in PCMA PCMU; do
    for side in caller callee; do
        case_input=$input/$codec-$side
        case_out=$out/$codec-$side
        mkdir "$case_out"
        grep -Fxq '0 packets dropped by kernel' "$case_input/tcpdump.log"
        if grep -E 'runtime error:|UndefinedBehaviorSanitizer' "$case_input/rtpengine.log"; then exit 1; fi
        python3 -E -B - "$case_input/endpoints.jsonl" "$codec" "$side" <<'PYTHON'
import json
from pathlib import Path
import sys

path, codec, side = sys.argv[1:]
calls = [json.loads(line) for line in Path(path).read_text().splitlines()]
assert len(calls) == 3
assert [call["offerer"] for call in calls] == ["caller", "callee", side]
assert [call["peer_rejection"] for call in calls] == [488, 487, 487]
assert [call["real_cancel"] for call in calls] == [False, False, True]
for call in calls:
    assert call["codec"] == codec and call["rtcp_bidirectional"] and call["sessions_remaining"] == 0
    assert call["rtp"] == call["expected_deferred_rtp"]
PYTHON
        tshark -n -r "$case_input/call.pcap" -Y '(udp.port == 2223 || udp.port == 5060) && udp.payload' \
            -T fields -e frame.number -e ip.src -e ip.dst -e udp.srcport -e udp.dstport -e udp.payload \
            >"$case_out/signaling-wire.tsv"
        python3 -E -B "$here/check-p7-w2-deferred-sip-journal.py" \
            "$case_input/call.pcap" "$case_input/windows.w2" "$case_input/journal" >"$case_out/w2-journal.json"
        python3 -E -B "$here/check-p2-deferred-reinvite-wire.py" deferred "$case_out/signaling-wire.tsv" 1 "$side" \
            >"$case_out/ng-summary.json"
        sha256sum "$case_input/call.pcap" "$case_input/windows.w2" "$case_input/journal" >"$case_out/input-sha256.txt"
        cat "$case_out/w2-journal.json"
    done
done
printf 'W2_DEFERRED_PACKAGE_OFFLINE_AUDIT=PASS\n'
