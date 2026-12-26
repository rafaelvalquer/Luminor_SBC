#!/usr/bin/env bash
# Exercise the installed r2 writer and reader across two isolated QEMU boots.
set -Eeuo pipefail
umask 077
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
trap 'status=$?; printf "R2_VALIDATION_FAIL line=%s status=%s\n" "$LINENO" "$status" >&2' ERR
[[ $# == 4 && $EUID == 0 && $(cat /proc/1/comm) == systemd ]]
[[ $(systemd-detect-virt) == qemu && $(cat /sys/class/dmi/id/sys_vendor) == QEMU ]]
[[ $(ip -o link show | cut -d: -f2 | xargs) == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
mode=$1
storage=$(realpath -e -- "$2")
profile=$(realpath -e -- "$3")
out=$(realpath -m -- "$4")
[[ $mode == prepare || $mode == check ]]
mountpoint -q "$storage"
[[ $(findmnt -n -o FSTYPE -T "$storage") == ext4 ]]
[[ $(findmnt -n -o FSTYPE -T "$(dirname "$out")") == ext4 ]]
root_uuid=$(findmnt -n -o UUID -T /)
storage_uuid=$(findmnt -n -o UUID -T "$storage")
evidence_uuid=$(findmnt -n -o UUID -T "$(dirname "$out")")
[[ $root_uuid && $storage_uuid && $evidence_uuid && $root_uuid != "$storage_uuid" &&
   $root_uuid != "$evidence_uuid" && $storage_uuid != "$evidence_uuid" ]]
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
source "$here/check-p7-routing-ng-selection.sh"
cdr_state=/var/lib/luminor-cdr-spool
routing_state=/var/lib/luminor-cdr-routing
cdr=$storage/cdr/events.log
routing=$storage/routing/events.log
postgres=postgresql@17-main.service
spool=luminor-sbc-cdr-spool.service
signaling=luminor-sbc-signaling.service
media=luminor-sbc-media.service
pg() { runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }
pending() { find "$1" -maxdepth 1 -type f -name '*.cdr' -printf . | wc -c; }
wait_for() {
    for _ in {1..120}; do
        if "$@"; then return 0; fi
        sleep 1
    done
    "$@"
}
ready() {
    local unit pid evi_gid metrics_gid groups
    local -a units=(signaling media cdr-spool sip-trace api agent)
    if ((w2_selection)); then units+=(rtcp-capture rtcp-admission); fi
    for unit in "${units[@]}"; do
        systemctl is-active --quiet "luminor-sbc-$unit.service" || return 1
    done
    if ((w2_selection)); then
        local directive
        for directive in 'modparam("rtp_relay", "media_rtcp_windows", 2)' \
            'modparam("rtp_relay", "codec_transactions", 1)' \
            'modparam("rtp_relay", "codec_deferred_reoffers", 1)'; do
            grep -Fxq "$directive" /run/luminor-sbc-signaling/opensips.cfg || return 1
        done
    fi
    curl -fsS -o /dev/null --max-time 2 http://127.0.0.1:8080/ || return 1
    ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060' || return 1
    pid=$(systemctl show -p MainPID --value "$signaling")
    [[ $pid =~ ^[1-9][0-9]*$ ]] || return 1
    evi_gid=$(getent group luminor-sbc-evi | cut -d: -f3)
    metrics_gid=$(getent group luminor-cdr-metrics | cut -d: -f3)
    groups=" $(awk '/^Groups:/ {$1=""; print}' "/proc/$pid/status" | xargs) "
    [[ $groups == *" $evi_gid "* && $groups == *" $metrics_gid "* ]] || return 1
    # Os grupos suplementares são atribuídos pela unidade, não pelo cadastro do usuário.
    setpriv --reuid opensips --regid opensips --groups "$evi_gid,$metrics_gid" \
        /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-routing-r2 "$routing"
}
wait_for ready
for unit in "$signaling" "$spool" luminor-sbc-alpha.target; do
    systemctl is-enabled --quiet "$unit"
done

snapshot_identity() {
    printf 'root=%s\njournal=%s\nevidence=%s\n' "$root_uuid" "$storage_uuid" "$evidence_uuid"
    dpkg-query -W -f='${Package} ${Version}\n' luminor-sbc-config luminor-sbc-opensips-modules \
        luminor-sbc-rtpengine luminor-sbc-cdr-spool luminor-sbc-sip-trace
    sha256sum /etc/luminor/sbc/{opensips.cfg,rtpengine.conf,observability-compiler.env} "$profile"
    if ((ng_selection)); then sha256sum "$ng_env"; fi
    if ((w2_selection)); then sha256sum "$w2_env"; fi
}
service_identity() {
    local unit=$1 expected=$2 pid effective credential
    shift 2
    [[ $(systemctl show -p User --value "$unit") == "$expected" ]]
    pid=$(systemctl show -p MainPID --value "$unit")
    [[ $pid =~ ^[1-9][0-9]*$ ]]
    effective=$(awk '/^Uid:/ {print $3}' "/proc/$pid/status")
    [[ $effective == "$(id -u "$expected")" ]]
    printf '%s uid=%s\n' "$unit" "$effective"
    if (($#)); then
        # `systemctl show` formats structured properties for display. Verify
        # the installed declaration and the real credential of the process.
        for credential in "$@"; do
            systemctl cat "$unit" | grep -Fx "LoadCredential=$credential" >/dev/null
        done
        python3 - "$pid" "$unit" "$@" <<'PYTHON'
from pathlib import Path
import stat
import sys

pid, unit, *names = sys.argv[1:]
proc = Path('/proc') / pid
values = dict(entry.split(b'=', 1) for entry in (proc / 'environ').read_bytes().split(b'\0') if b'=' in entry)
directory = values[b'CREDENTIALS_DIRECTORY'].decode()
assert directory == '/run/credentials/' + unit
for item in names:
    name, source = item.split(':', 1)
    loaded = proc / 'root' / directory.lstrip('/') / name
    original = Path(source)
    info = loaded.stat()
    assert stat.S_ISREG(info.st_mode) and not (info.st_mode & 0o007)
    # Compare contents without retaining credentials or credential digests.
    assert loaded.read_bytes() == original.read_bytes() and info.st_size > 0
    print(f'{unit} native_credential={name} mode={stat.S_IMODE(info.st_mode):04o}')
PYTHON
    fi
}
identities() {
    local media_pid media_uid
    service_identity "$signaling" opensips
    service_identity "$spool" luminor_cdr_writer cdr-postgres-dsn:/etc/luminor/sbc/cdr-postgres-dsn
    service_identity luminor-sbc-sip-trace.service luminor_sip_trace_writer \
        sip-trace-postgres-dsn:/etc/luminor/sbc/sip-trace-postgres-dsn
    service_identity luminor-sbc-api.service luminor_alpha_api \
        db_url:/etc/luminor/sbc/alpha/db-url totp_key:/etc/luminor/sbc/alpha/totp-key
    service_identity luminor-sbc-agent.service luminor-agent
    if ((w2_selection)); then
        service_identity "$media" luminor-rtpengine-hep
        service_identity luminor-sbc-rtcp-capture.service luminor_cdr_writer
        service_identity luminor-sbc-rtcp-admission.service luminor_cdr_writer \
            cdr-postgres-dsn:/etc/luminor/sbc/cdr-postgres-dsn
    else
        [[ $(systemctl show -p DynamicUser --value "$media") == yes ]]
        media_pid=$(systemctl show -p MainPID --value "$media")
        [[ $media_pid =~ ^[1-9][0-9]*$ ]]
        media_uid=$(awk '/^Uid:/ {print $3}' "/proc/$media_pid/status")
        [[ $media_uid =~ ^[1-9][0-9]*$ ]]
        printf '%s uid=%s dynamic=yes\n' "$media" "$media_uid"
    fi
    [[ $(id -u opensips) != "$(id -u luminor_cdr_writer)" ]]
    [[ $(stat -c '%u:%g:%a' /run/luminor-cdr-metrics/metrics.sock) == \
        "$(id -u luminor_cdr_writer):$(getent group luminor-cdr-metrics | cut -d: -f3):660" ]]
    for path in "$cdr" "$routing"; do
        [[ $(stat -c '%u:%g:%a' "$path") == "$(id -u opensips):$(getent group luminor-sbc-evi | cut -d: -f3):640" ]]
    done
}
cursor_eof() {
    python3 - "$cdr_state/.evi-journal-cursor" "$cdr" "$routing_state/.evi-journal-cursor" "$routing" <<'PYTHON'
import json
from pathlib import Path
import sys

for cursor, journal in zip(sys.argv[1::2], sys.argv[2::2]):
    if not Path(cursor).is_file():
        sys.exit(1)
    pos = json.loads(Path(cursor).read_text())
    info = Path(journal).stat()
    if (pos['Device'], pos['Inode'], pos['Offset']) != (info.st_dev, info.st_ino, info.st_size):
        sys.exit(1)
PYTHON
}
drained() { [[ $(pending "$cdr_state") == 0 && $(pending "$routing_state") == 0 ]] && cursor_eof; }
queued() { [[ $(pending "$cdr_state") == 7 && $(pending "$routing_state") == "$routing_pending" ]] && cursor_eof; }
counts() {
    local calls=$1
    [[ $(pg -c 'SELECT (SELECT count(*) FROM luminor.commercial_session), (SELECT count(*) FROM luminor.cdr_event), (SELECT count(*) FROM luminor.cdr_milestone), (SELECT count(*) FROM luminor.call_routing_attempt)') == \
        "$calls|$((calls * 7))|$((calls * 7))|$((calls * 2))" ]]
}

call() (
    local directory=$1 cap deadline
    mkdir -m 0700 "$directory"
    tcpdump --immediate-mode -B 4096 -i lo -U -w "$directory/call.pcap" \
        'udp and (port 5060 or port 2223 or port 9060 or portrange 20000-22001)' >"$directory/tcpdump.log" 2>&1 &
    cap=$!
    stop_capture() {
        kill -TERM "$cap" 2>/dev/null || true
        local stop_deadline=$((SECONDS + 10))
        while kill -0 "$cap" 2>/dev/null; do
            if ((SECONDS >= stop_deadline)); then
                kill -KILL "$cap" 2>/dev/null || true
                printf 'tcpdump did not stop within ten seconds\n' >&2
                return 124
            fi
            sleep .1
        done
        wait "$cap"
    }
    trap 'stop_capture || true' EXIT
    deadline=$((SECONDS + 30))
    while ((SECONDS < deadline)); do
        if grep -Fqs 'listening on' "$directory/tcpdump.log"; then break; fi
        kill -0 "$cap"
        sleep .1
    done
    grep -Fq 'listening on' "$directory/tcpdump.log"
    LUMINOR_FAILOVER_MEDIA=1 LUMINOR_FAILOVER_TERMINAL_RETENTION="$ng_selection" \
        LUMINOR_FAILOVER_RTCP_REPORTS="$w2_selection" timeout 60 \
        python3 -E -B "$here/check-cdr-evi-failure.py" failover >"$directory/endpoints.json" 2>&1
    sleep .2
    trap - EXIT
    stop_capture
    grep -Fxq '0 packets dropped by kernel' "$directory/tcpdump.log"
    grep -Fxq '{"primary": 503, "alternate": 200, "bye": 200}' "$directory/endpoints.json"
    python3 -B "$here/rtpengine_ng.py" list | python3 -c 'import json,sys; assert not json.load(sys.stdin)["calls"]'
    printf 'PCMA payload, sequence, source, RTP 8/8 and bidirectional RTCP verified by endpoint assertions\n' >"$directory/media.txt"
)

# Independent journal-to-database oracle. Expected facts and primary keys are
# derived from all native rows, including timestamps and selected trunks.
expected_facts() {
    local destination=$1 calls=$2
    mkdir -p "$destination"
    python3 - "$cdr" "$routing" "$profile" "$destination" "$calls" "$w2_selection" <<'PYTHON'
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

cdr, routing, profile, out = map(Path, sys.argv[1:5])
calls = int(sys.argv[5])
w2 = int(sys.argv[6])
digest = sha256(profile.read_bytes()).hexdigest()
events = defaultdict(list)
routes = defaultdict(list)
ids, milestones, attempts = [], [], []
for line in cdr.read_text().splitlines():
    node, boot, call, origin, worker, kind, seq, sec, usec, status, receive, attempt = line.split('|')
    identity = (node, boot, call)
    seq, attempt, status = int(seq), int(attempt), int(status)
    events[identity].append((seq, attempt, kind, status))
    name = json.dumps(dict(Node=node, Boot=boot, Call=call, Sequence=seq), separators=(',', ':'))
    ids.append(sha256(name.encode()).hexdigest() + '.cdr')
    milestones.append((*identity, 'egress' if attempt else '', str(attempt), kind,
                       str(int(sec) * 1_000_000 + int(usec)), str(status) if status else '', str(seq)))
for line in routing.read_text().splitlines():
    if w2 and line.startswith('m1|'):
        continue
    version, node, boot, call, number, sec, usec, ingress, route, group, strategy, host, port, media, engine, retry, trunk, value = line.split('|')
    assert version == 'r2' and value == digest
    identity = (node, boot, call)
    routes[identity].append((int(number), trunk, int(retry)))
    attempts.append((*identity, number, str(int(sec) * 1_000_000 + int(usec)), ingress, route,
                     group, strategy, host, port, '' if media == '-' else media,
                     '' if engine == '-' else engine, retry, trunk, value))
assert len(events) == calls and events.keys() == routes.keys()
expected = [(1, 0, 'cdr.started', 0), (2, 0, 'cdr.answered', 200), (3, 0, 'cdr.ended', 200),
            (4, 1, 'cdr.started', 0), (5, 1, 'cdr.ended', 503),
            (6, 2, 'cdr.started', 0), (7, 2, 'cdr.ended', 200)]
assert all(sorted(rows) == expected for rows in events.values())
assert all(sorted(rows) == [(1, 'operator_a', 0), (2, 'operator_b', 503)] for rows in routes.values())
def save(name, rows):
    (out / name).write_text(''.join(row + '\n' for row in sorted(rows)))
save('ids', ids)
save('sessions', ['|'.join(row) for row in events])
save('milestones', ['|'.join(row) for row in milestones])
save('attempts', ['|'.join(row) for row in attempts])
PYTHON
    python3 -B "$here/check-p7-routing-media.py" "$routing" >"$destination/media"
    if ((w2_selection)); then
        awk -F'|' '$4 == 2 {print $1 "|" $2 "|" $3}' "$destination/media" | cmp "$destination/sessions" -
        [[ -z $(comm -23 <(cut -d'|' -f1-4 "$destination/media" | sort) \
            <(cut -d'|' -f1-4 "$destination/attempts" | sort)) ]]
    else
        [[ ! -s $destination/media ]]
    fi
}
reconcile() {
    local destination=$1 calls=$2
    wait_for counts "$calls"
    wait_for drained
    expected_facts "$destination" "$calls"
    pg -c 'SELECT id FROM luminor.cdr_event' | sort | cmp "$destination/ids" -
    pg -c 'SELECT node,boot,logical_call FROM luminor.commercial_session' | sort | cmp "$destination/sessions" -
    pg -c 'SELECT node,boot,logical_call,leg,attempt,phase,observed_us,sip_response,producer_sequence FROM luminor.cdr_milestone' \
        | sort | cmp "$destination/milestones" -
    pg -c "SELECT node,boot,logical_call,attempt,observed_us,facts->>'ingress',facts->>'route',facts->>'group',
        facts->>'strategy',facts->>'next_hop_host',facts->>'next_hop_port',facts->>'media_profile',
        facts->>'requested_media_engine',coalesce(facts->>'retry_sip_code','0'),facts->>'egress_trunk',facts->>'profile_sha256'
        FROM luminor.call_routing_attempt" | sort | cmp "$destination/attempts" -
    pg -c 'SELECT node,boot,logical_call,attempt,observed_us,facts FROM luminor.call_media_attempt' \
        | python3 -B "$here/check-p7-routing-media.py" --sql | sort | cmp "$destination/media" -
    pg -c "SELECT id,encode(sha256(payload),'hex') FROM luminor.cdr_event" | sort >"$destination/payload-sha256"
    printf 'journal and PostgreSQL reconciled: sessions=%s, CDR=%s, attempts=%s\n' \
        "$calls" "$((calls * 7))" "$((calls * 2))"
}
trace_ready() {
    local node=$1 boot=$2 logical=$3
    [[ $(pg -c "SELECT count(*) FROM luminor.sip_trace t
             WHERE (t.node,t.boot,t.id)=('$node','$boot','$logical')
               AND EXISTS (SELECT FROM luminor.sip_trace_message m WHERE m.trace_id=t.id AND m.leg='egress' AND m.attempt=1 AND m.method='INVITE' AND m.status=503)
               AND EXISTS (SELECT FROM luminor.sip_trace_message m WHERE m.trace_id=t.id AND m.leg='egress' AND m.attempt=2 AND m.method='INVITE' AND m.status=200)
               AND EXISTS (SELECT FROM luminor.sip_trace_message m WHERE m.trace_id=t.id AND m.leg='ingress' AND m.method='BYE' AND m.status=200)") == 1 ]]
}
trace_proof() {
    local destination=$1 node boot logical result=0 snapshot_status=0
    IFS='|' read -r node boot logical < <(tail -n 1 "$cdr" | cut -d'|' -f1-3)
    [[ $node =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$ && $boot =~ ^[0-9a-f]{32}$ && $logical =~ ^[0-9a-f]{64}$ ]]
    wait_for trace_ready "$node" "$boot" "$logical" || result=$?
    pg -c "SELECT m.leg,m.direction,m.attempt,m.method,m.status FROM luminor.sip_trace_message m
        JOIN luminor.sip_trace t ON t.id=m.trace_id WHERE (t.node,t.boot,t.id)=('$node','$boot','$logical')
        ORDER BY m.observed_us,m.id" >"$destination/sip-trace.txt" || snapshot_status=$?
    if ((result == 0)); then result=$snapshot_status; fi
    if ((result)); then
        journalctl -b --no-pager -u luminor-sbc-sip-trace.service \
            >"$destination/sip-trace-service.log" 2>&1 || true
        printf 'SIP Ladder proof failed for %s|%s|%s\n' "$node" "$boot" "$logical" >&2
        return "$result"
    fi
}

verify_after_reboot_call() (
    local sampler
    # Amostrar antes do INVITE. O prazo de escrita do coletor é de dois segundos.
    # O psql 17 exige um intervalo inteiro para \watch.
    # Excluir texto das consultas e payloads SIP da amostra.
    PGOPTIONS='-c statement_timeout=1000' timeout -k 2s 180s runuser -u postgres -- \
        psql -X -A -F '|' -v ON_ERROR_STOP=1 -d luminor_alpha -f - \
        >"$out/sip-trace-locks.log" 2>&1 <<'SQL' &
SELECT clock_timestamp() AS sampled_at, activity.pid AS writer_pid,
       activity.state, activity.wait_event_type, activity.wait_event,
       waiting_lock.locktype, waiting_lock.mode, waiting_lock.waitstart,
       blocker.pid AS blocker_pid, blocker.usename AS blocker_role,
       blocker.application_name AS blocker_application, blocker.state AS blocker_state,
       blocker.xact_start AS blocker_xact_start
FROM pg_stat_activity AS activity
LEFT JOIN pg_locks AS waiting_lock ON waiting_lock.pid = activity.pid AND NOT waiting_lock.granted
LEFT JOIN LATERAL unnest(
    CASE WHEN activity.wait_event_type = 'Lock' THEN pg_blocking_pids(activity.pid)
         ELSE ARRAY[]::integer[] END
) AS blocking(pid) ON true
LEFT JOIN pg_stat_activity AS blocker ON blocker.pid = blocking.pid
WHERE activity.datname = current_database() AND activity.usename = 'luminor_sip_trace_writer'
ORDER BY activity.pid, blocker.pid;
\watch 1
SQL
    sampler=$!
    trap 'kill "$sampler" 2>/dev/null || true; wait "$sampler" 2>/dev/null || true' EXIT
    call "$out/after-reboot-call"
    reconcile "$out/after-reboot-db" 3
    trace_proof "$out/after-reboot-db"
)

if [[ $mode == prepare ]]; then
    mkdir -m 0700 "$out"
    identities >"$out/identities-before.txt"
    snapshot_identity >"$out/filesystems-before.txt"
    [[ $(pending "$cdr_state") == 0 && $(pending "$routing_state") == 0 ]]
    counts 0
    call "$out/online-call"
    reconcile "$out/online-db" 1
    trace_proof "$out/online-db"
    mkdir -m 0700 "$out/cursors-before-offline"
    cp -a "$cdr_state/.evi-journal-cursor" "$out/cursors-before-offline/cdr"
    cp -a "$routing_state/.evi-journal-cursor" "$out/cursors-before-offline/routing"
    systemctl stop "$postgres"
    ! systemctl is-active --quiet "$postgres"
    systemctl is-active --quiet "$spool"
    call "$out/offline-call"
    expected_facts "$out/at-shutdown" 2
    new_media=$(comm -13 "$out/online-db/media" "$out/at-shutdown/media" | wc -l)
    routing_pending=$((2 + new_media))
    wait_for queued
    systemctl stop "$signaling" "$media"
    systemctl stop "$spool"
    queued
    expected_facts "$out/at-shutdown" 2
    (cd / && find var/lib/luminor-cdr-spool var/lib/luminor-cdr-routing -maxdepth 1 -type f -name '*.cdr' \
        -print0 | sort -z | xargs -0 sha256sum) >"$out/queue-before.sha256"
    [[ $(wc -l <"$out/queue-before.sha256") == $((7 + routing_pending)) ]]
    python3 - "$cdr_state" "$routing_state" "$out" "$new_media" <<'PYTHON'
from hashlib import sha256
import json
from pathlib import Path
import sys

cdr, routing, out = map(Path, sys.argv[1:4])
media_count = int(sys.argv[4])
payloads = []
before = set((out / 'online-db/attempts').read_text().splitlines())
after = set((out / 'at-shutdown/attempts').read_text().splitlines())
assert before < after
expected_routes = {}
for line in after - before:
    node, boot, call, number, observed, ingress, route, group, strategy, host, port, media, engine, retry, trunk, digest = line.split('|')
    identity = dict(Node=node, Boot=boot, Call=call, Sequence=(1 << 34) + int(number))
    name = sha256(json.dumps(identity, separators=(',', ':')).encode()).hexdigest() + '.cdr'
    facts = dict(attempt=int(number), observed_us=int(observed), ingress=ingress, route=route,
                 strategy=strategy, next_hop_host=host, next_hop_port=int(port),
                 egress_trunk=trunk, profile_sha256=digest)
    for key, value in [('group', group), ('media_profile', media), ('requested_media_engine', engine),
                       ('retry_sip_code', int(retry))]:
        if value:
            facts[key] = value
    expected_routes[name] = (identity, facts)
assert len(expected_routes) == 2
media_before = set((out / 'online-db/media').read_text().splitlines())
media_after = set((out / 'at-shutdown/media').read_text().splitlines())
expected_media = {}
for line in media_after - media_before:
    node, boot, call, number, observed, facts = line.split('|', 5)
    identity = dict(Node=node, Boot=boot, Call=call, Sequence=(1 << 36) + int(number))
    key = sha256(json.dumps(identity, separators=(',', ':')).encode()).hexdigest() + '.cdr'
    expected_media[key] = (identity, int(number), json.loads(facts))
assert len(expected_media) == media_count
for state, expected_count in [(cdr, 7), (routing, 2 + media_count)]:
    rows = list(state.glob('*.cdr'))
    assert len(rows) == expected_count
    for row in rows:
        raw = row.read_bytes()
        assert raw[:32] == sha256(raw[32:]).digest()
        event = json.loads(raw[32:])
        identity = json.dumps(event['Identity'], separators=(',', ':')).encode()
        assert row.name == sha256(identity).hexdigest() + '.cdr'
        if state == cdr:
            payloads.append(f'{row.name}|{sha256(raw[32:]).hexdigest()}')
        elif event['Kind'] == 'media.finalized':
            expected_identity, attempt, facts = expected_media.pop(row.name)
            assert event['Identity'] == expected_identity and event['Attempt'] == attempt
            assert event['CDR'] == facts and event['Leg'] == 'egress'
        else:
            expected_identity, expected_facts = expected_routes.pop(row.name)
            assert event['Identity'] == expected_identity and event['CDR'] == expected_facts
            assert event['Kind'] == 'routing.attempted' and event['Leg'] == 'egress'
            assert event['Attempt'] == expected_facts['attempt']
assert not expected_routes and not expected_media
(out / 'queued-cdr-payload-sha256').write_text(''.join(line + '\n' for line in sorted(payloads)))
PYTHON
    cat "$out/online-db/payload-sha256" "$out/queued-cdr-payload-sha256" | sort >"$out/expected-replayed-payloads"
    cut -d'|' -f1 "$out/expected-replayed-payloads" | cmp "$out/at-shutdown/ids" -
    (cd "$storage" && sha256sum cdr/events.log routing/events.log) >"$out/journals-before.sha256"
    cat /proc/sys/kernel/random/boot_id >"$out/boot-before.txt"
    sync
    printf 'R2_PREPARED cdr_pending=7 routing_pending=%s\n' "$routing_pending"
else
    [[ -s $out/boot-before.txt && ! -e $out/boot-after.txt ]]
    cat /proc/sys/kernel/random/boot_id >"$out/boot-after.txt"
    ! cmp -s "$out/boot-before.txt" "$out/boot-after.txt"
    identities >"$out/identities-after.txt"
    snapshot_identity >"$out/filesystems-after.txt"
    cmp "$out/filesystems-before.txt" "$out/filesystems-after.txt"
    (cd "$storage" && sha256sum --check --strict "$out/journals-before.sha256")
    reconcile "$out/replayed-db" 2
    cmp "$out/expected-replayed-payloads" "$out/replayed-db/payload-sha256"
    for facts in sessions milestones attempts ids media; do
        cmp "$out/at-shutdown/$facts" "$out/replayed-db/$facts"
    done
    # Reentrega deliberada do prefixo offline no guest descartável, mantendo
    # os journals e as projeções PostgreSQL originais. O writer fica parado.
    systemctl stop "$signaling"
    systemctl stop "$spool"
    mkdir -m 0700 "$out/cursors-before-redelivery"
    cp -a "$cdr_state/.evi-journal-cursor" "$out/cursors-before-redelivery/cdr"
    cp -a "$routing_state/.evi-journal-cursor" "$out/cursors-before-redelivery/routing"
    cp -a "$out/cursors-before-offline/cdr" "$cdr_state/.evi-journal-cursor"
    cp -a "$out/cursors-before-offline/routing" "$routing_state/.evi-journal-cursor"
    systemctl start "$spool"
    reconcile "$out/restarted-db" 2
    cmp "$out/replayed-db/payload-sha256" "$out/restarted-db/payload-sha256"
    (cd "$storage" && sha256sum --check --strict "$out/journals-before.sha256")
    systemctl start "$signaling"
    wait_for ready
    verify_after_reboot_call
    [[ -z $(comm -23 "$out/replayed-db/payload-sha256" "$out/after-reboot-db/payload-sha256") ]]
    printf 'R2_PERSISTENT_REBOOT=PASS\n'
fi
