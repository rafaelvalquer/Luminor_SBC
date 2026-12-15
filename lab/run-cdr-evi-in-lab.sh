#!/usr/bin/env bash
# Invoked by verify-cdr-spool-systemd.sh inside its private network and database.
set -euo pipefail
umask 077
[[ $# == 6 ]]
work=$1
socket=$2
delivery_socket=$2
group=$3
out=$4
journal=$5
routing_journal=${LUMINOR_LAB_ROUTING_JOURNAL:-$journal.routing}
spool_unit=$6
repo=$(cd "$(dirname "$0")/.." && pwd)
pg=/usr/lib/postgresql/17/bin
engine=$(command -v rtpengine)
generation=$(openssl rand -hex 16)

replay_routing_journal() {
    local saved_cursor=$1
    systemctl stop "$spool_unit"
    mv -- "$routing_state/.evi-journal-cursor" "$saved_cursor"
    systemctl start "$spool_unit"
    for _ in {1..80}; do
        if python3 - "$routing_state/.evi-journal-cursor" "$routing_journal" <<'PY'
import json
from pathlib import Path
import sys
cursor, journal = map(Path, sys.argv[1:])
info = journal.stat()
position = json.loads(cursor.read_text())
assert (position["Device"], position["Inode"], position["Offset"]) == (info.st_dev, info.st_ino, info.st_size)
assert not any(cursor.parent.glob("*.cdr"))
PY
        then break; fi 2>"$out/routing-replay.retry"
        sleep .25
    done
    [[ ! -s $out/routing-replay.retry ]]
    cmp "$saved_cursor" "$routing_state/.evi-journal-cursor"
}

scenario=${LUMINOR_LAB_CDR_SCENARIO:-success}
if [[ $scenario == call-intelligence ]]; then scenario=failover; fi
case $scenario in
    success|bye-481) expected_events=10; expected_sessions=2 ;;
    no-200|timeout-direct|timeout-cancel|remote-408) expected_events=4; expected_sessions=1 ;;
    failover|timeout-failover) expected_events=7; expected_sessions=1 ;;
    failover-exhausted|timeout-exhausted) expected_events=6; expected_sessions=1 ;;
    journal-short-write) socket="$work/missing-evi.sock" ;;
    missing-socket) socket="$work/missing-evi.sock"; expected_events=0; expected_sessions=0 ;;
    recover) socket="$work/missing-evi.sock"; expected_events=5; expected_sessions=1 ;;
    rotate-recover) socket="$work/missing-evi.sock"; expected_events=10; expected_sessions=2 ;;
    *) exit 2 ;;
esac
python3 - "$repo/engines/opensips/templates/p1-trunks.example.json" "$work/trunks.json" "$scenario" <<'PYTHON'
import json
import sys
from pathlib import Path

profile = json.loads(Path(sys.argv[1]).read_text())
# Both synthetic DIDs use one egress, with distinct dialog identities.
profile["routes"][1]["outbound"] = "operator_a"
scenario = sys.argv[3]
if scenario in ("failover", "failover-exhausted", "timeout-failover", "timeout-exhausted"):
    profile["route_groups"] = {"operators": {
        "strategy": "least_cost", "currency": "BRL",
        "members": [
            {"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 10},
            {"trunk": "operator_b", "priority": 2, "cost_micros_per_minute": 20},
        ],
        "failover": {"retries": 1, "responses": [408 if scenario.startswith("timeout-") else 503]},
    }}
    profile["routes"][0] = {"inbound": "pbx", "number": "7000", "route_group": "operators"}
Path(sys.argv[2]).write_text(json.dumps(profile))
PYTHON
journal_arg=()
if [[ $scenario != missing-socket ]]; then
    journal_arg=(--cdr-journal "$journal")
    if [[ ${LUMINOR_LAB_ROUTING_TRACE:-0} == 1 ]]; then
        journal_arg+=(--routing-trace --routing-trace-journal "$routing_journal")
    fi
fi
python3 -B "$repo/engines/opensips/compile-trunks.py" "$work/trunks.json" --out "$work/opensips-evi.cfg" \
    --cdr-socket "$socket" --cdr-node fixture-node --cdr-generation "$generation" "${journal_arg[@]}"
modules=$work/opensips-modules
mkdir -m 0755 "$modules"
for dir in /usr/lib/x86_64-linux-gnu/opensips/modules /usr/lib/luminor/sbc/opensips/modules; do
    for module in "$dir/"*.so; do
        [[ ! -f $module ]] || ln -sfn -- "$module" "$modules/"
    done
done
test -L "$modules/rtp_relay.so"
sha256sum "$modules/"{b2b_logic,b2b_entities,rtp_relay,rtpengine,event_datagram,event_flatstore}.so >"$out/opensips-modules.sha256"
sed -i "1i mpath=\"$modules/\"" "$work/opensips-evi.cfg"
if [[ $scenario == timeout-* ]]; then
    sed -i '/^loadmodule "tm.so"/a modparam("tm", "fr_timeout", 2)' "$work/opensips-evi.cfg"
fi
chmod 0644 "$work/opensips-evi.cfg"
if [[ $scenario == journal-short-write ]]; then
    python3 -B "$repo/lab/check-cdr-journal-short-write.py" "$repo" "$work" "$out" "$journal" \
        "$work/opensips-evi.cfg" "$group" "$engine" "$spool_unit" "$delivery_socket"
    exit
fi
if [[ $scenario == recover || $scenario == rotate-recover ]]; then
    [[ $spool_unit == cdr-lab-*-spool.service ]]
    ns_path=$(systemctl show "$spool_unit" --property=NetworkNamespacePath --value)
    [[ $ns_path == /run/netns/cdr-* &&
        $(stat -Lc %i "$ns_path") == "$(stat -Lc %i /proc/self/ns/net)" ]]
    systemctl stop "$spool_unit"
fi
bash "$repo/lab/verify-opensips-cdr-source.sh" "$work/opensips-evi.cfg" "$group" "$out/calls" "$engine" "$scenario"
if [[ $scenario == recover || $scenario == rotate-recover ]]; then
    [[ $("$pg/psql" -XAtq -c 'SELECT count(*) FROM luminor.cdr_event') == 0 ]]
    [[ -s $journal ]]
    if [[ $scenario == rotate-recover ]]; then
        # The verifier has stopped the engine. Both services are quiescent.
        sealed=$journal.sealed
        [[ ! -e $sealed && ! -L $sealed ]]
        sync "$journal"
        mv -T --no-clobber -- "$journal" "$sealed"
        [[ ! -e $journal && -f $sealed ]]
        install -m0640 -o "$(stat -c %u "$sealed")" -g "$(stat -c %g "$sealed")" /dev/null "$journal"
        sync "$journal" "$(dirname "$journal")"
        sha256sum "$sealed" | awk '{print $1}' >"$out/journal-sealed.sha256"
        bash "$repo/lab/verify-opensips-cdr-source.sh" "$work/opensips-evi.cfg" "$group" \
            "$out/calls-active" "$engine" "$scenario"
        [[ $("$pg/psql" -XAtq -c 'SELECT count(*) FROM luminor.cdr_event') == 0 ]]
    fi
    systemctl start "$spool_unit"
fi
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
assert len(boots) == (2 if scenario == "rotate-recover" else 1), boots
assert all(re.fullmatch("[a-f0-9]{32}", boot) for boot in boots), boots
for digest, rows in groupby(report["milestones"], key=lambda item: item["logical_call"]):
    records = list(rows)
    assert re.fullmatch("[a-f0-9]{64}", digest)
    assert all(row["node"] == "fixture-node" for row in records)
    session = [row for row in records if row["attempt"] == 0]
    attempts = [row for row in records if row["attempt"] > 0]
    projected = lambda rows: [(row["phase"], row["producer_sequence"], row["sip_response"]) for row in rows]
    expected = [("cdr.started", 1, None)]
    final_rejections = {
        "no-200": 486, "failover-exhausted": 480,
        "timeout-direct": 408, "timeout-exhausted": 408, "remote-408": 408, "timeout-cancel": 487,
    }
    if scenario in final_rejections:
        expected += [("cdr.ended", 3, final_rejections[scenario])]
    else:
        bye_status = 481 if scenario == "bye-481" else 200
        expected += [("cdr.answered", 2, 200), ("cdr.ended", 3, bye_status)]
    assert projected(session) == expected, (scenario, records)
    statuses = {
        "no-200": (486,),
        "failover": (503, 200),
        "failover-exhausted": (503, 480),
        "timeout-direct": (408,),
        "timeout-cancel": (487,),
        "remote-408": (408,),
        "timeout-failover": (408, 200),
        "timeout-exhausted": (408, 408),
    }.get(scenario, (200,))
    assert all(row["leg"] == "egress" for row in attempts)
    assert projected(attempts) == [
        event
        for index, status in enumerate(statuses, 1)
        for event in (("cdr.started", index * 2 + 2, None), ("cdr.ended", index * 2 + 3, status))
    ], (scenario, records)
    times = [row["observed_us"] for row in session]
    assert times == sorted(times)
print(f"PASS: {scenario}, verified {report['events']} events and {report['sessions']} sessions")
PYTHON
if [[ $scenario == missing-socket || $scenario == recover ]]; then
    grep -F 'Cannot raise datagram event due to 2:No such file or directory' "$out/calls/opensips.log" >"$out/evi-delivery.log"
    [[ $(wc -l <"$out/evi-delivery.log") == 5 ]]
fi
if [[ $scenario != missing-socket ]]; then
    cursor=/var/lib/${spool_unit%.service}/.evi-journal-cursor
    [[ $spool_unit == cdr-lab-*-spool.service ]]
    for _ in {1..40}; do
        if [[ -f $cursor ]] && python3 - "$cursor" "$journal" 2>/dev/null <<'PYTHON'
import json
import sys
from pathlib import Path

cursor, journal = map(Path, sys.argv[1:])
checkpoint, stat = json.loads(cursor.read_text()), journal.stat()
assert (checkpoint["Device"], checkpoint["Inode"], checkpoint["Offset"]) == (stat.st_dev, stat.st_ino, stat.st_size)
PYTHON
        then
            break
        fi
        sleep .25
    done
    [[ $(stat -c %s "$journal") -gt 0 ]]
    python3 - "$cursor" "$journal" <<'PYTHON'
import json
import sys
from pathlib import Path

cursor, journal = map(Path, sys.argv[1:])
checkpoint, stat = json.loads(cursor.read_text()), journal.stat()
assert (checkpoint["Device"], checkpoint["Inode"], checkpoint["Offset"]) == (stat.st_dev, stat.st_ino, stat.st_size)
PYTHON
    sha256sum "$journal" | awk '{print $1}' >"$out/journal.sha256"
fi
if [[ $scenario == rotate-recover ]]; then
    [[ $(wc -l <"$journal.sealed") == 5 && $(wc -l <"$journal") == 5 ]]
    sha256sum "$journal.sealed" | awk '{print $1}' | cmp "$out/journal-sealed.sha256" -
    find "$out/calls-active" -name call.pcap -exec sha256sum {} +
fi
find "$out/calls" -name call.pcap -exec sha256sum {} +
if [[ $scenario == recover || $scenario == rotate-recover ]]; then
    systemctl restart "$spool_unit"
    sleep 2
    [[ $("$pg/psql" -XAtq -c 'SELECT count(*) FROM luminor.cdr_event') == "$expected_events" ]]
    printf 'PASS: restart retained %s unique CDR events\n' "$expected_events"
fi
sha256sum "$out/cdr.json"
if [[ ${LUMINOR_LAB_CDR_SCENARIO:-} == call-intelligence ]]; then
    python3 -B "$repo/lab/check-call-intelligence.py" "$out" "$work"
    sha256sum "$out/call-intelligence.json" "$out/call-search.json" "$out/call-incidents.json"
    if [[ ${LUMINOR_LAB_ROUTING_TRACE:-0} == 1 ]]; then
        sha256sum "$out/call-routing.json" "$routing_journal"
        [[ $spool_unit =~ ^cdr-lab-[A-Za-z0-9]{8}-spool\.service$ ]]
        routing_state=/var/lib/${spool_unit%.service}-routing
        [[ $(systemctl show "$spool_unit" --property=NetworkNamespacePath --value) == /run/netns/cdr-lab-* ]]
        replay_routing_journal "$out/routing-cursor-before-replay.json"
        [[ $("$pg/psql" -XAtq -c 'SELECT count(*) FROM luminor.call_routing_attempt') == 2 ]]
        printf '%s\n' 'PASS: reset routing cursor replayed the original bytes without adding another attempt'
        if [[ ${LUMINOR_LAB_ROUTING_ADMISSION:-0} == 1 ]]; then
            admission_modules=$(realpath -e -- "${LUMINOR_LAB_ADMISSION_MODULE_DIR:?expected verified OpenSIPS CAC modules}")
            for name in tm b2b_logic b2b_entities rtp_relay rtpengine; do
                [[ -f $admission_modules/$name.so ]]
                [[ -L $modules/$name.so ]]
                rm -- "$modules/$name.so"
                install -m0644 -- "$admission_modules/$name.so" "$modules/$name.so"
            done
            sha256sum "$modules/"{tm,b2b_logic,b2b_entities,rtp_relay,rtpengine}.so > "$out/admission-modules.sha256"
            for admission_case in group first-slot rate; do
                profile="$work/trunks-admission-$admission_case.json"
                config="$work/opensips-admission-$admission_case.cfg"
                python3 - "$work/trunks.json" "$profile" "$admission_case" <<'PY'
import json
from pathlib import Path
import sys
source, destination = map(Path, sys.argv[1:3])
case = sys.argv[3]
profile = json.loads(source.read_text())
if case == "group":
    profile["trunks"][0]["max_sessions"] = 2
    profile["route_groups"]["operators"]["max_sessions"] = 1
elif case == "first-slot":
    profile["trunks"][0]["max_sessions"] = 1
    profile["route_groups"]["operators"]["max_sessions"] = 2
else:
    profile["global_max_caps"] = 1
destination.write_text(json.dumps(profile))
PY
                python3 -B "$repo/engines/opensips/compile-trunks.py" "$profile" \
                    --out "$config" --cdr-socket "$socket" --cdr-node fixture-node \
                    --cdr-generation "$generation" --cdr-journal "$journal" --routing-trace \
                    --routing-trace-journal "$routing_journal" --routing-trace-admission
                sed -i "1i mpath=\"$modules/\"" "$config"
                chmod 0644 "$config"
                admission_run=admission
                if [[ $admission_case != group ]]; then
                    admission_run=admission-$admission_case
                fi
                bash "$repo/lab/verify-opensips-cdr-source.sh" "$config" "$group" \
                    "$out/$admission_run" "$engine" "routing-$admission_run"
            done
            python3 -B "$repo/lab/check-routing-admission-api.py" "$out/admission" \
                "/var/lib/${spool_unit%.service}" "$journal" "$routing_state" "$routing_journal"
            mv -- "$out/admission/admissions.json" "$out/admission-before-replay.json"
            replay_routing_journal "$out/routing-admission-cursor-before-replay.json"
            python3 -B "$repo/lab/check-routing-admission-api.py" "$out/admission" \
                "/var/lib/${spool_unit%.service}" "$journal" "$routing_state" "$routing_journal"
            cmp "$out/admission-before-replay.json" "$out/admission/admissions.json"
            printf '%s\n' 'PASS: mixed a1/r1 journal replay kept the same admission feed'
            sha256sum "$out/"{admission,admission-first-slot,admission-rate}/call.pcap \
                "$out/admission/admissions.json" "$routing_journal"
            if [[ ${LUMINOR_LAB_ROUTING_AVAILABILITY:-0} == 1 ]]; then
                if ! LUMINOR_LAB_PROBE_ROUTING=1 LUMINOR_LAB_PROBE_TRACE_AVAILABILITY=1 \
                    LUMINOR_LAB_PROBE_STRATEGY=priority LUMINOR_LAB_MODULE_DIR="$modules" \
                    bash "$repo/lab/verify-p5-trunk-probes.sh" "$work/availability"; then
                    if [[ -d $work/availability ]]; then mv -- "$work/availability" "$out/availability"; fi
                    exit 1
                fi
                mv -- "$work/availability" "$out/availability"
                awk -F'|' '$1 == "a3"' "$out/availability/routing.log" > "$out/availability/a3.log"
                [[ $(wc -l < "$out/availability/a3.log") == 4 ]]
                cat "$out/availability/a3.log" >> "$routing_journal"
                for phase in initial replay; do
                    python3 -B "$repo/lab/check-routing-availability-api.py" "$out" "$phase" \
                        "/var/lib/${spool_unit%.service}" "$journal" "$routing_state" "$routing_journal"
                    if [[ $phase == initial ]]; then
                        replay_routing_journal "$out/availability/cursor-before-replay.json"
                    fi
                done
                cmp "$out/availability/"{initial,replay}.json
                sha256sum "$out/availability/"{availability.json,a3.log,initial.json}
            fi
            if [[ ${LUMINOR_LAB_ROUTING_AVAILABILITY:-0} == v2 ]]; then
                profile="$work/trunks-availability-v2.json"
                config="$work/opensips-availability-v2.cfg"
                python3 -B "$repo/lab/render-routing-availability-v2.py" \
                    "$repo/engines/opensips/templates/p1-trunks.example.json" "$profile"
                python3 -B "$repo/engines/opensips/compile-trunks.py" "$profile" --out "$config" \
                    --cdr-socket "$socket" --cdr-node fixture-node --cdr-generation "$generation" \
                    --cdr-journal "$journal" --routing-trace --routing-trace-journal "$routing_journal" \
                    --routing-trace-admission --routing-trace-availability
                sed -i "1i mpath=\"$modules/\"" "$config"
                chmod 0644 "$config"
                bash "$repo/lab/verify-opensips-cdr-source.sh" "$config" "$group" "$out/availability" \
                    "$engine" routing-availability-v2 "$journal" "$routing_journal"
                for phase in initial replay; do
                    python3 -B "$repo/lab/check-routing-availability-api.py" "$out" "$phase" \
                        "/var/lib/${spool_unit%.service}" "$journal" "$routing_state" "$routing_journal"
                    if [[ $phase == initial ]]; then
                        replay_routing_journal "$out/availability/cursor-before-replay.json"
                    fi
                done
                cmp "$out/availability/"{initial,replay}.json
                sha256sum "$out/availability/"{availability.json,initial.json,call.pcap}
            fi
            if [[ ${LUMINOR_LAB_ROUTING_UNMATCHED:-0} == 1 ]]; then
                config="$work/opensips-unmatched.cfg"
                python3 -B "$repo/engines/opensips/compile-trunks.py" "$work/trunks.json" \
                    --out "$config" --cdr-socket "$socket" --cdr-node fixture-node \
                    --cdr-generation "$generation" --cdr-journal "$journal" --routing-trace \
                    --routing-trace-journal "$routing_journal" --routing-trace-admission --routing-trace-unmatched
                sed -i "1i mpath=\"$modules/\"" "$config"
                chmod 0644 "$config"
                bash "$repo/lab/verify-opensips-cdr-source.sh" "$config" "$group" "$out/unmatched" "$engine" routing-unmatched
                python3 -B "$repo/lab/check-routing-unmatched-api.py" "$out/unmatched" \
                    "/var/lib/${spool_unit%.service}" "$journal" "$routing_state" "$routing_journal"
                mv -- "$out/unmatched/unmatched.json" "$out/unmatched-before-replay.json"
                replay_routing_journal "$out/routing-unmatched-cursor-before-replay.json"
                python3 -B "$repo/lab/check-routing-unmatched-api.py" "$out/unmatched" \
                    "/var/lib/${spool_unit%.service}" "$journal" "$routing_state" "$routing_journal"
                cmp "$out/unmatched-before-replay.json" "$out/unmatched/unmatched.json"
                sha256sum "$out/unmatched/"{call.pcap,unmatched.json}
                if [[ ${LUMINOR_LAB_ROUTING_UNMATCHED_DIGEST:-0} == 1 ]]; then
                    digest_profile="$work/trunks-unmatched-digest.json"
                    digest_config="$work/opensips-unmatched-digest.cfg"
                    python3 - "$work/trunks.json" "$digest_profile" <<'PY'
import json
from pathlib import Path
import sys
original, output = map(Path, sys.argv[1:])
profile = json.loads(original.read_text())
pbx = next(trunk for trunk in profile["trunks"] if trunk["id"] == "pbx")
pbx["digest"] = {"username": "pbx", "realm": "routing-trace.lab.invalid", "secret_env": "LUMINOR_SIP_PBX_PASSWORD"}
output.write_text(json.dumps(profile))
PY
                    python3 -B "$repo/engines/opensips/compile-trunks.py" "$digest_profile" \
                        --out "$digest_config" --cdr-socket "$socket" --cdr-node fixture-node \
                        --cdr-generation "$generation" --cdr-journal "$journal" --routing-trace \
                        --routing-trace-journal "$routing_journal" --routing-trace-admission --routing-trace-unmatched
                    sed -i "1i mpath=\"$modules/\"" "$digest_config"
                    chmod 0644 "$digest_config"
                    env -u LUMINOR_SIP_PBX_PASSWORD bash "$repo/lab/verify-opensips-cdr-source.sh" \
                        "$digest_config" "$group" "$out/unmatched-digest-missing" "$engine" routing-unmatched-digest-missing
                    LUMINOR_SIP_PBX_PASSWORD=$(openssl rand -hex 24) bash "$repo/lab/verify-opensips-cdr-source.sh" \
                        "$digest_config" "$group" "$out/unmatched-digest" "$engine" routing-unmatched-digest
                    python3 -B "$repo/lab/check-routing-unmatched-digest-api.py" "$out" \
                        "/var/lib/${spool_unit%.service}" "$journal" "$routing_state" "$routing_journal"
                    sha256sum "$out/unmatched-digest/"{sip-headers.tsv,digest-decisions.json}
                fi
            fi
        fi
    fi
fi
