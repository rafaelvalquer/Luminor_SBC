#!/usr/bin/env bash
# Invoked by verify-cdr-spool-systemd.sh inside its private network and database.
set -euo pipefail
umask 077
[[ $# == 4 ]]
work=$1
socket=$2
group=$3
out=$4
repo=$(cd "$(dirname "$0")/.." && pwd)
pg=/usr/lib/postgresql/17/bin
engine=$(command -v rtpengine)
generation=$(openssl rand -hex 16)
scenario=${LUMINOR_LAB_CDR_SCENARIO:-success}
case $scenario in
    success) expected_events=6; expected_sessions=2 ;;
    no-200) expected_events=1; expected_sessions=1 ;;
    failover) expected_events=3; expected_sessions=1 ;;
    missing-socket) socket="$work/missing-evi.sock"; expected_events=0; expected_sessions=0 ;;
    *) exit 2 ;;
esac
python3 - "$repo/engines/opensips/templates/p1-trunks.example.json" "$work/trunks.json" "$scenario" <<'PYTHON'
import json
import sys
from pathlib import Path

profile = json.loads(Path(sys.argv[1]).read_text())
# Both synthetic DIDs use one egress, with distinct dialog identities.
profile["routes"][1]["outbound"] = "operator_a"
if sys.argv[3] == "failover":
    profile["route_groups"] = {"operators": {
        "strategy": "least_cost", "currency": "BRL",
        "members": [
            {"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 10},
            {"trunk": "operator_b", "priority": 2, "cost_micros_per_minute": 20},
        ],
        "failover": {"retries": 1, "responses": [503]},
    }}
    profile["routes"][0] = {"inbound": "pbx", "number": "7000", "route_group": "operators"}
Path(sys.argv[2]).write_text(json.dumps(profile))
PYTHON
python3 -B "$repo/engines/opensips/compile-trunks.py" "$work/trunks.json" --out "$work/opensips-evi.cfg" \
    --cdr-socket "$socket" --cdr-node fixture-node --cdr-generation "$generation"
modules=$work/opensips-modules
mkdir -m 0755 "$modules"
for dir in /usr/lib/x86_64-linux-gnu/opensips/modules /usr/lib/luminor/sbc/opensips/modules; do
    for module in "$dir/"*.so; do
        [[ ! -f $module ]] || ln -sfn -- "$module" "$modules/"
    done
done
test -L "$modules/rtp_relay.so"
sha256sum "$modules/"{b2b_logic,b2b_entities,rtp_relay,rtpengine,event_datagram}.so >"$out/opensips-modules.sha256"
sed -i "1i mpath=\"$modules/\"" "$work/opensips-evi.cfg"
chmod 0644 "$work/opensips-evi.cfg"
bash "$repo/lab/verify-opensips-cdr-source.sh" "$work/opensips-evi.cfg" "$group" "$out/calls" "$engine" "$scenario"
for _ in {1..40}; do
    count=$("$pg/psql" -XAtq -c 'SELECT count(*) FROM luminor.cdr_milestone')
    [[ $count == "$expected_events" ]] && break
    sleep .25
done
[[ $count == "$expected_events" ]]
"$pg/psql" -XAtq -v ON_ERROR_STOP=1 > "$out/cdr.json" <<'SQL'
SELECT json_build_object(
    'sessions', (SELECT count(*) FROM luminor.commercial_session),
    'events', (SELECT count(*) FROM luminor.cdr_event),
    'milestones', COALESCE((SELECT json_agg(m ORDER BY logical_call, producer_sequence) FROM luminor.cdr_milestone AS m), '[]'::json)
);
SQL
python3 - "$out/cdr.json" "$scenario" "$expected_events" "$expected_sessions" <<'PYTHON'
import json
import re
import sys
from pathlib import Path
from itertools import groupby

report = json.loads(Path(sys.argv[1]).read_text())
scenario = sys.argv[2]
assert report["events"] == int(sys.argv[3]) and report["sessions"] == int(sys.argv[4]), report
if scenario == "missing-socket":
    assert report["milestones"] == [], report
    print("PASS: SIP completed with no CDR received through the absent socket")
    sys.exit(0)
boots = {row["boot"] for row in report["milestones"]}
assert len(boots) == 1 and re.fullmatch("[a-f0-9]{32}", next(iter(boots))), boots
for digest, rows in groupby(report["milestones"], key=lambda item: item["logical_call"]):
    records = list(rows)
    assert re.fullmatch("[a-f0-9]{64}", digest)
    assert all(row["node"] == "fixture-node" for row in records)
    expected = [("cdr.started", 1, None)]
    if scenario != "no-200":
        expected += [("cdr.answered", 2, 200), ("cdr.ended", 3, 200)]
    assert [(row["phase"], row["producer_sequence"], row["sip_response"]) for row in records] == expected
    times = [row["observed_us"] for row in records]
    assert times == sorted(times)
print(f"PASS: {scenario}, verified {report['events']} events and {report['sessions']} sessions")
PYTHON
if [[ $scenario == missing-socket ]]; then
    grep -F 'Cannot raise datagram event due to 2:No such file or directory' "$out/calls/opensips.log" >"$out/evi-delivery.log"
    [[ $(wc -l <"$out/evi-delivery.log") == 3 ]]
fi
find "$out/calls" -name call.pcap -exec sha256sum {} +
sha256sum "$out/cdr.json"
