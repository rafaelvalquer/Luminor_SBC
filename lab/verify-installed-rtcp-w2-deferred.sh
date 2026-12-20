#!/usr/bin/env bash
# Verify the explicitly selected W2 deferred profile under the installed units.
set -euo pipefail
umask 077
[[ $# == 4 && $EUID == 0 && $(cat /proc/1/comm) == systemd ]]
[[ $(ip -o link show | cut -d: -f2 | xargs) == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
storage=$(realpath -e -- "$1")
profile=$(realpath -e -- "$2")
capture_id=$3
out=$(realpath -m -- "$4")
mountpoint -q -- "$storage"
[[ $capture_id =~ ^[1-9][0-9]{0,9}$ ]] && ((capture_id <= 2147483647))
mkdir -m 0700 -- "$out"
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$here"

runtime=/run/luminor-sbc-signaling/opensips.cfg
journal=$storage/rtcp-window/events.log
cdr=$storage/cdr/events.log
queue=/var/lib/luminor-rtcp-capture
for unit in signaling media cdr-spool rtcp-capture rtcp-admission; do
    systemctl is-active --quiet "luminor-sbc-$unit.service"
done
for directive in 'modparam("rtp_relay", "media_rtcp_windows", 2)' \
    'modparam("rtp_relay", "codec_transactions", 1)' \
    'modparam("rtp_relay", "codec_deferred_reoffers", 1)'; do
    [[ $(grep -Fxc -- "$directive" "$runtime") == 1 ]]
done
grep -Fqx "    subscribe_event(\"E_LUMINOR_RTCP_WINDOW\", \"flatstore:$journal\");" "$runtime"
pending() { find "$queue" -maxdepth 1 -type f -name '*.cdr' -printf . | wc -c; }
[[ $(pending) == 0 ]]
digest=$(sha256sum /etc/luminor/sbc/opensips.cfg | cut -d' ' -f1)
curl --unix-socket /run/luminor-sbc-agent/control.sock -fsS --max-time 6 \
    --data-binary @"$profile" -H "X-Luminor-Artifact-SHA256: $digest" \
    http://localhost/v1/config/validate >"$out/agent-validate.json"
grep -Fq '"approved"' "$out/agent-validate.json"

for codec in PCMA PCMU; do
    for side in caller callee; do
        case_out="$out/$codec-$side"
        mkdir "$case_out"
        w2_offset=$(stat -c%s "$journal")
        cdr_offset=$(stat -c%s "$cdr")
        tcpdump --immediate-mode -B 4096 -i lo -U -w "$case_out/call.pcap" udp >"$case_out/tcpdump.log" 2>&1 &
        cap=$!
        trap 'kill -INT "$cap" 2>/dev/null || true; wait "$cap" 2>/dev/null || true' EXIT
        for _ in {1..50}; do
            if [[ -f $case_out/tcpdump.log ]] && grep -Fq 'listening on' "$case_out/tcpdump.log"; then break; fi
            kill -0 "$cap"
            sleep .05
        done
        grep -Fq 'listening on' "$case_out/tcpdump.log"
        timeout 90 python3 -B "$here/check-p2-deferred-reinvite-sip.py" deferred 1 \
            --codec "$codec" --cancel-side "$side" --rtcp-report-blocks >"$case_out/endpoints.jsonl" 2>&1
        # Allow the asynchronous flatstore writer to flush its final records.
        sleep 1
        kill -INT "$cap"
        wait "$cap"
        trap - EXIT
        grep -Fx '0 packets dropped by kernel' "$case_out/tcpdump.log"
        tail -c "+$((w2_offset + 1))" "$journal" >"$case_out/windows.w2"
        tail -c "+$((cdr_offset + 1))" "$cdr" >"$case_out/journal"
        python3 -B "$here/check-p7-w2-deferred-sip-journal.py" \
            "$case_out/call.pcap" "$case_out/windows.w2" "$case_out/journal" >"$case_out/w2-journal.json"
        cat "$case_out/w2-journal.json"
    done
done

# Scope the database proof to the identities observed in this round, even if
# prior regression calls are still present in the disposable database.
python3 -B - "$out" "$capture_id" >"$out/correlation.sql" <<'PYTHON'
from pathlib import Path
import re
import sys

identities = set()
for journal in Path(sys.argv[1]).glob("*/windows.w2"):
    for line in journal.read_text().splitlines():
        fields = line.split("|")
        assert len(fields) == 16 and fields[0] == "w2"
        node, boot, call = fields[1:4]
        assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", node)
        assert re.fullmatch(r"[0-9a-f]{32}", boot) and re.fullmatch(r"[0-9a-f]{64}", call)
        identities.add((node, boot, call))
assert len(identities) == 12
print("CREATE TEMP TABLE lab_ids(node text, boot text, logical_call text);")
print("COPY lab_ids FROM STDIN;")
for identity in sorted(identities):
    print("\t".join(identity))
print(r"\.")
capture = int(sys.argv[2])
print(f"""
WITH correlated AS (
    SELECT i.*,
        (SELECT count(*) FROM luminor.call_media_rtcp_window w
         WHERE (w.node,w.boot,w.logical_call)=(i.node,i.boot,i.logical_call)) windows,
        (SELECT count(*) FROM luminor.call_media_rtcp_observation r
         WHERE (r.node,r.boot,r.logical_call)=(i.node,i.boot,i.logical_call)
           AND capture_id={capture}) reports,
        EXISTS(SELECT FROM luminor.commercial_session s
               WHERE (s.node,s.boot,s.logical_call)=(i.node,i.boot,i.logical_call)) commercial
    FROM lab_ids i
)
SELECT count(*) || '|' || sum(windows) || '|' || sum(reports) || '|' ||
       count(*) FILTER (WHERE commercial AND windows=8 AND reports>0)
FROM correlated;
""")
PYTHON
for _ in {1..120}; do
    result=$(runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d luminor_alpha <"$out/correlation.sql")
    if [[ $(pending) == 0 && $result == 12\|96\|*\|12 ]]; then break; fi
    sleep .25
done
printf '%s\n' 'calls|windows|reports|fully_correlated' "$result" "pending=$(pending)" | tee "$out/postgres-correlation.txt"
[[ $(pending) == 0 && $result == 12\|96\|*\|12 ]]
curl -fsS -o /dev/null -w 'Console HTTP %{http_code}\n' --max-time 3 http://127.0.0.1:8080/
printf 'RTCP_W2_DEFERRED_INSTALLED=PASS\n'
