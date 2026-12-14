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
python3 - "$repo/engines/opensips/templates/p1-trunks.example.json" "$work/trunks.json" <<'PYTHON'
import json
import sys
from pathlib import Path

profile = json.loads(Path(sys.argv[1]).read_text())
# Both synthetic DIDs use one egress, with distinct dialog identities.
profile["routes"][1]["outbound"] = "operator_a"
Path(sys.argv[2]).write_text(json.dumps(profile))
PYTHON
python3 -B "$repo/engines/opensips/compile-trunks.py" "$work/trunks.json" --out "$work/opensips-evi.cfg" \
    --cdr-socket "$socket" --cdr-node fixture-node --cdr-generation "$generation"
sed -i '1i mpath="/usr/lib/x86_64-linux-gnu/opensips/modules/"' "$work/opensips-evi.cfg"
chmod 0644 "$work/opensips-evi.cfg"
bash "$repo/lab/verify-opensips-cdr-source.sh" "$work/opensips-evi.cfg" "$group" "$out/calls" "$engine"
for _ in {1..40}; do
    count=$("$pg/psql" -XAtq -c 'SELECT count(*) FROM luminor.cdr_milestone')
    [[ $count == 6 ]] && break
    sleep .25
done
[[ $count == 6 ]]
"$pg/psql" -XAtq -v ON_ERROR_STOP=1 > "$out/cdr.json" <<'SQL'
SELECT json_build_object(
    'sessions', (SELECT count(*) FROM luminor.commercial_session),
    'events', (SELECT count(*) FROM luminor.cdr_event),
    'milestones', (SELECT json_agg(m ORDER BY logical_call, producer_sequence) FROM luminor.cdr_milestone AS m)
);
SQL
python3 - "$out/cdr.json" <<'PYTHON'
import json
import re
import sys
from pathlib import Path
from itertools import groupby

report = json.loads(Path(sys.argv[1]).read_text())
assert report["events"] == 6 and report["sessions"] == 2, report
boots = {row["boot"] for row in report["milestones"]}
assert len(boots) == 1 and re.fullmatch("[a-f0-9]{32}", next(iter(boots))), boots
for digest, rows in groupby(report["milestones"], key=lambda item: item["logical_call"]):
    records = list(rows)
    assert re.fullmatch("[a-f0-9]{64}", digest)
    assert all(row["node"] == "fixture-node" for row in records)
    assert [row["phase"] for row in records] == ["cdr.started", "cdr.answered", "cdr.ended"]
    assert [row["producer_sequence"] for row in records] == [1, 2, 3]
    assert [row["sip_response"] for row in records] == [None, 200, 200]
    times = [row["observed_us"] for row in records]
    assert times[0] <= times[1] < times[2]
print("PASS: two real calls, six ordered milestones and exactly two commercial sessions")
PYTHON
sha256sum "$out/cdr.json" "$out/calls/"call-*/call.pcap
