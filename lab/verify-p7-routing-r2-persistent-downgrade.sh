#!/usr/bin/env bash
# Coordinated r2 -> r1 -> r2 package transition on an already installed, isolated guest.
set -Eeuo pipefail
umask 077
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
trap 'status=$?; printf "R2_DOWNGRADE_FAIL line=%s status=%s\n" "$LINENO" "$status" >&2' ERR
[[ $# == 5 && $EUID == 0 && $(cat /proc/1/comm) == systemd ]]
[[ $(systemd-detect-virt) == qemu && $(cat /sys/class/dmi/id/sys_vendor) == QEMU ]]
[[ $(ip -o link show | cut -d: -f2 | xargs) == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
storage=$(realpath -e -- "$1")
profile=$(realpath -e -- "$2")
out=$(realpath -m -- "$3")
legacy=$(realpath -e -- "$4")
current=$(realpath -e -- "$5")
mountpoint -q "$storage"
[[ $(findmnt -n -o FSTYPE -T "$storage") == ext4 ]]
[[ $(findmnt -n -o FSTYPE -T "$(dirname "$out")") == ext4 ]]
root_uuid=$(findmnt -n -o UUID -T /)
storage_uuid=$(findmnt -n -o UUID -T "$storage")
evidence_uuid=$(findmnt -n -o UUID -T "$(dirname "$out")")
[[ $root_uuid && $storage_uuid && $evidence_uuid && $root_uuid != "$storage_uuid" &&
   $root_uuid != "$evidence_uuid" && $storage_uuid != "$evidence_uuid" ]]
[[ $(findmnt -n -o OPTIONS -T "$legacy") =~ (^|,)ro(,|$) ]]
[[ $(findmnt -n -o OPTIONS -T "$current") =~ (^|,)ro(,|$) ]]
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
source "$here/check-p7-routing-ng-selection.sh"
cdr_state=/var/lib/luminor-cdr-spool
route_state=/var/lib/luminor-cdr-routing
route_dir=$storage/routing
r2_held_dir=$storage/routing-r2-held
r2_held_state=/var/lib/luminor-cdr-routing-r2-held
r1_saved_dir=$storage/routing-r1-downgrade
r1_saved_state=/var/lib/luminor-cdr-routing-r1-downgrade
cdr=$storage/cdr/events.log
routing=$route_dir/events.log
config=/etc/luminor/sbc/opensips.cfg
spool_dropin=/etc/systemd/system/luminor-sbc-cdr-spool.service.d/integrated.conf
binary=/opt/luminor/sbc/bin/luminor-cdr-spool
deploy_file=$config.deployment-lock
writer_file=/run/lock/luminor-sbc-journal-writer.lock
postgres=postgresql@17-main.service
spool=luminor-sbc-cdr-spool.service
signaling=luminor-sbc-signaling.service
w2_units=(luminor-sbc-rtcp-capture.service luminor-sbc-rtcp-admission.service)
for path in "$r2_held_dir" "$r2_held_state" "$r1_saved_dir" "$r1_saved_state"; do
    [[ ! -e $path && ! -L $path ]]
done
for file in "$config" "$spool_dropin" "$writer_file"; do
    [[ -f $file && ! -L $file ]]
done
[[ $(stat -c '%u:%G:%a:%h' "$writer_file") == 0:opensips:640:1 ]]
[[ $(dpkg-deb -f "$legacy" Package) == luminor-sbc-cdr-spool && $(dpkg-deb -f "$current" Package) == luminor-sbc-cdr-spool ]]
[[ $(dpkg-deb -f "$legacy" Architecture) == amd64 && $(dpkg-deb -f "$current" Architecture) == amd64 ]]
legacy_version=$(dpkg-deb -f "$legacy" Version)
current_version=$(dpkg-deb -f "$current" Version)
dpkg --compare-versions "$legacy_version" lt "$current_version"
[[ $(dpkg-query -W -f='${Version}' luminor-sbc-cdr-spool) == "$current_version" ]]
[[ -z $(dpkg-deb -f "$legacy" X-Luminor-Routing-Journal) && $(dpkg-deb -f "$current" X-Luminor-Routing-Journal) == r2 ]]
[[ $($binary routing-journal-formats) == 'r1 r2' ]]
grep -Fqx '# luminor-requires: routing-provenance-v2' "$config"
mkdir -m 0700 "$out"
sha256sum "$legacy" "$current" >"$out/packages.sha256"
sha256sum "$binary" >"$out/current-binary.sha256"
cp -a "$config" "$out/opensips-r2.cfg"
cp -a "$spool_dropin" "$out/spool-original.conf"
if ((w2_selection)); then sha256sum "$w2_env" >"$out/w2-env.sha256"; fi
trap 'status=$?; printf "%s\n" "$status" >"$out/status"; sync' EXIT

pg() { runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }
pending() { find "$1" -maxdepth 1 -type f -name '*.cdr' -printf . | wc -c; }
wait_for() {
    for _ in {1..120}; do
        if "$@"; then return 0; fi
        sleep 1
    done
    "$@"
}
counts() {
    local sessions=$1 routes=$2
    [[ $(pg -c 'SELECT (SELECT count(*) FROM luminor.commercial_session), (SELECT count(*) FROM luminor.cdr_event), (SELECT count(*) FROM luminor.cdr_milestone), (SELECT count(*) FROM luminor.call_routing_attempt)') == \
        "$sessions|$((sessions * 7))|$((sessions * 7))|$routes" ]]
}
cursor_eof() {
    python3 - "$cdr_state/.evi-journal-cursor" "$cdr" "$route_state/.evi-journal-cursor" "$routing" <<'PYTHON'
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
drained() { [[ $(pending "$cdr_state") == 0 && $(pending "$route_state") == 0 ]] && cursor_eof; }
r2_capable() {
    local evi metrics
    evi=$(getent group luminor-sbc-evi | cut -d: -f3)
    metrics=$(getent group luminor-cdr-metrics | cut -d: -f3)
    systemctl is-active --quiet "$spool" || return 1
    setpriv --reuid opensips --regid opensips --groups "$evi,$metrics" "$binary" verify-active-routing-r2 "$routing"
}
signaling_ready() {
    systemctl is-active --quiet "$signaling" && systemctl is-active --quiet "$spool" &&
        ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'
}
assert_empty_media() {
    python3 -B "$here/rtpengine_ng.py" list | python3 -c 'import json,sys; assert not json.load(sys.stdin)["calls"]'
}
call() {
    LUMINOR_FAILOVER_MEDIA=1 LUMINOR_FAILOVER_TERMINAL_RETENTION="$ng_selection" \
        LUMINOR_FAILOVER_RTCP_REPORTS="$w2_selection" timeout 60 \
        python3 -E -B "$here/check-cdr-evi-failure.py" failover >"$out/$1.json" 2>&1
    grep -Fxq '{"primary": 503, "alternate": 200, "bye": 200}' "$out/$1.json"
    assert_empty_media
}
snapshot() {
    local label=$1
    mkdir -m 0700 "$out/$label"
    pg -c "SELECT id,encode(sha256(payload),'hex') FROM luminor.cdr_event" | sort >"$out/$label/cdr"
    pg -c 'SELECT node,boot,logical_call FROM luminor.commercial_session' | sort >"$out/$label/sessions"
    pg -c 'SELECT node,boot,logical_call,leg,attempt,phase,observed_us,sip_response,producer_sequence FROM luminor.cdr_milestone' \
        | sort >"$out/$label/milestones"
    pg -c 'SELECT node,boot,logical_call,attempt,observed_us,facts FROM luminor.call_routing_attempt' | sort >"$out/$label/attempts"
}
subset() {
    local before=$1 after=$2 file
    for file in cdr sessions milestones attempts; do
        [[ -z $(comm -23 "$out/$before/$file" "$out/$after/$file") ]]
    done
}

# Serialize against the deploy contract for the full operation; acquire the
# writer and both state locks only while the real services are stopped.
[[ ! -L $deploy_file ]]
exec {deploy_lock}<>"$deploy_file"
[[ $(stat -c '%u:%g:%a:%h' "$deploy_file") == 0:0:600:1 ]]
flock -n "$deploy_lock"
stop_pair() {
    assert_empty_media
    systemctl stop "$signaling"
    systemctl stop "$spool"
    ! systemctl is-active --quiet "$signaling"
    ! systemctl is-active --quiet "$spool"
    for unit in "$signaling" "$spool"; do
        [[ $(systemctl show -p MainPID --value "$unit") == 0 && $(systemctl show -p ControlPID --value "$unit") == 0 ]]
    done
    [[ ! -L $cdr_state && ! -L $route_state && ! -L $route_dir ]]
    exec {writer_lock}<"$writer_file"
    flock -n "$writer_lock"
    exec {cdr_lock}<"$cdr_state"
    flock -n "$cdr_lock"
    exec {route_lock}<"$route_state"
    flock -n "$route_lock"
}
unlock_pair() {
    exec {route_lock}<&-
    exec {cdr_lock}<&-
    exec {writer_lock}<&-
}
retained() {
    local directory=$1 state=$2
    (
        cd "$directory"
        find . -type f -print0 | sort -z | while IFS= read -r -d '' path; do
            stat -c '%d:%i:%s:%u:%g:%a:%n' "$path"
            sha256sum "$path"
        done
    )
    (
        cd "$state"
        find . -type f -print0 | sort -z | while IFS= read -r -d '' path; do
            stat -c '%d:%i:%s:%u:%g:%a:%n' "$path"
            sha256sum "$path"
        done
    )
}
install_package() {
    local package=$1 expected=$2 label=$3
    if ((w2_selection)); then
        systemctl stop "${w2_units[@]}"
        for unit in "${w2_units[@]}"; do
            [[ $(systemctl show -p MainPID --value "$unit") == 0 && $(systemctl show -p ControlPID --value "$unit") == 0 ]]
        done
    fi
    dpkg -i "$package" >"$out/dpkg-$label.log" 2>&1
    [[ $(dpkg-query -W -f='${Version}' luminor-sbc-cdr-spool) == "$expected" ]]
    [[ -z $(dpkg --audit) ]]
    ! systemctl is-active --quiet "$spool"
    systemctl daemon-reload
}

start_w2() {
    local label=$1 unit pid
    if ((!w2_selection)); then return 0; fi
    systemctl start "${w2_units[@]}"
    for unit in "$spool" "${w2_units[@]}"; do
        systemctl is-active --quiet "$unit"
        pid=$(systemctl show -p MainPID --value "$unit")
        [[ $pid =~ ^[1-9][0-9]*$ && $(readlink "/proc/$pid/exe") == "$binary" ]]
        [[ $(sha256sum <"/proc/$pid/exe") == "$(sha256sum <"$binary")" ]]
        printf '%s pid=%s binary=%s\n' "$unit" "$pid" "$(sha256sum <"$binary")"
    done >"$out/w2-processes-$label.txt"
    sha256sum --check --strict "$out/w2-env.sha256"
}

wait_for r2_capable
wait_for signaling_ready
counts 3 6
wait_for drained
snapshot before

# A bound of one creates both a durable pending r2 queue record and an
# unimported suffix in the native r2 journal after the PostgreSQL outage.
stop_pair
sed '/^ExecStart=\/.*luminor-cdr-spool /s/$/ --max-events 1/' "$out/spool-original.conf" >"$out/spool-limited.conf"
grep -Eq '^ExecStart=/.* --max-events 1$' "$out/spool-limited.conf"
install -m 0644 "$out/spool-limited.conf" "$spool_dropin"
systemctl daemon-reload
unlock_pair
systemctl start "$spool"
wait_for r2_capable
systemctl start "$signaling"
wait_for signaling_ready
route_offset=$(stat -c%s "$routing")
systemctl stop "$postgres"
! systemctl is-active --quiet "$postgres"
systemctl is-active --quiet "$spool"
call pending-r2-call
pending_r2() {
    [[ $(pending "$route_state") == 1 ]] || return 1
    python3 - "$route_state/.evi-journal-cursor" "$routing" "$route_offset" <<'PYTHON'
import json
from pathlib import Path
import sys

cursor, journal = map(Path, sys.argv[1:3])
base = int(sys.argv[3])
info = journal.stat()
pos = json.loads(cursor.read_text())
if (pos['Device'], pos['Inode']) != (info.st_dev, info.st_ino):
    sys.exit(1)
rows = journal.read_bytes()[base:].splitlines(keepends=True)
attempts = [row for row in rows if row.startswith(b'r2|')]
if len(attempts) != 2 or rows[0] != attempts[0] or any(not row.endswith(b'\n') for row in rows):
    sys.exit(1)
sys.exit(int(pos['Offset'] != base + len(rows[0]) or pos['Offset'] >= info.st_size))
PYTHON
}
wait_for pending_r2
stop_pair
pending_r2
retained "$route_dir" "$route_state" >"$out/r2-held-before.txt"
tail -c "+$((route_offset + 1))" "$routing" | awk -F'|' '$1 == "r2"' >"$out/queued-and-unread.r2"
python3 - "$route_state" "$out/queued-and-unread.r2" <<'PYTHON'
from hashlib import sha256
import json
from pathlib import Path
import sys

state, delta = map(Path, sys.argv[1:])
rows = list(state.glob('*.cdr'))
assert len(rows) == 1
row = rows[0]
raw = row.read_bytes()
assert raw[:32] == sha256(raw[32:]).digest()
event = json.loads(raw[32:])
first, unread = [line.split('|') for line in delta.read_text().splitlines()]
assert first[1:4] == unread[1:4] and (first[4], unread[4]) == ('1', '2')
identity = dict(Node=first[1], Boot=first[2], Call=first[3], Sequence=(1 << 34) + int(first[4]))
assert event['Identity'] == identity and event['Kind'] == 'routing.attempted'
assert row.name == sha256(json.dumps(identity, separators=(',', ':')).encode()).hexdigest() + '.cdr'
assert event['CDR']['egress_trunk'] == first[16] and event['CDR']['profile_sha256'] == first[17]
PYTHON

# Preserve the original pair by renaming it on its own filesystem. The
# launcher continues to require the same canonical active journal path.
mv -T "$route_dir" "$r2_held_dir"
mv -T "$route_state" "$r2_held_state"
install -d -m 0750 -o opensips -g luminor-sbc-evi "$route_dir"
install -m 0640 -o opensips -g luminor-sbc-evi /dev/null "$routing"
install -d -m 0700 -o luminor_cdr_writer -g luminor-cdr-metrics "$route_state"

python3 - "$profile" "$out/profile-r1.json" <<'PYTHON'
import json
from pathlib import Path
import sys

source, target = map(Path, sys.argv[1:])
profile = json.loads(source.read_text())
assert profile['observability']['level'] == 'standard'
assert profile['observability']['routing_journal_format'] == 'r2'
profile['observability']['routing_journal_format'] = 'r1'
target.write_text(json.dumps(profile), encoding='utf-8')
PYTHON
(
    set -a
    source /etc/luminor/sbc/observability-compiler.env
    set +a
    media_compile=()
    if ((w2_selection)); then media_compile=(--rc2-draft --media-observations); fi
    python3 -B /opt/luminor/sbc/alpha/current/opensips/compile-trunks.py "$out/profile-r1.json" --out "$out/opensips-r1.cfg" "${ng_compile[@]}" "${media_compile[@]}"
)
! grep -Fq 'routing-provenance-v2' "$out/opensips-r1.cfg"
if ((ng_selection)); then
    LUMINOR_B2B_NG_CONTEXT_IDENTITY=1 /usr/lib/luminor/sbc/opensips-runtime.sh --check-ng-identity-artifact "$out/opensips-r1.cfg"
fi
install -m 0644 "$out/opensips-r1.cfg" "$config"
install -m 0644 "$out/spool-original.conf" "$spool_dropin"
install_package "$legacy" "$legacy_version" legacy
[[ $(sha256sum "$binary" | cut -d' ' -f1) != $(cut -d' ' -f1 "$out/current-binary.sha256") ]]
unlock_pair
systemctl start "$postgres"
systemctl start "$spool"
start_w2 legacy
wait_for counts 4 6
systemctl start "$signaling"
wait_for signaling_ready
call legacy-r1-call
wait_for counts 5 8
wait_for drained
snapshot legacy
subset before legacy
[[ $(pg -c "SELECT count(*) FROM luminor.call_routing_attempt WHERE NOT (facts ? 'profile_sha256') AND NOT (facts ? 'egress_trunk')") == 2 ]]
awk -F'|' -v w2="$w2_selection" '$1 == "m1" && w2 {next}
    NF != 16 || $1 != "r1" || ($5 != 1 && $5 != 2) || ($5 == 1 && $16 != 0) || ($5 == 2 && $16 != 503) {exit 1}
    {seen[$5]++} END {if (seen[1] != 1 || seen[2] != 1) exit 1}' "$routing"
if ((w2_selection)); then
    tail -n 1 "$cdr" | cut -d'|' -f1-3 >"$out/w2-legacy-call.txt"
fi
stop_pair
retained "$r2_held_dir" "$r2_held_state" >"$out/r2-held-after-legacy.txt"
cmp "$out/r2-held-before.txt" "$out/r2-held-after-legacy.txt"
retained "$route_dir" "$route_state" >"$out/r1-held-before-return.txt"
mv -T "$route_dir" "$r1_saved_dir"
mv -T "$route_state" "$r1_saved_state"
mv -T "$r2_held_dir" "$route_dir"
mv -T "$r2_held_state" "$route_state"
retained "$route_dir" "$route_state" | cmp "$out/r2-held-before.txt" -
cp -a "$out/opensips-r2.cfg" "$config"
install_package "$current" "$current_version" current
sha256sum --check --strict "$out/current-binary.sha256"
cmp "$out/opensips-r2.cfg" "$config"
cmp "$out/spool-original.conf" "$spool_dropin"
unlock_pair
systemctl start "$spool"
start_w2 current
wait_for r2_capable
wait_for counts 5 10
wait_for drained
snapshot returned
subset legacy returned

# Compare every pending r2 fact to the immutable PostgreSQL row, and then
# verify the resumed writer produces a distinct r2 session after the return.
python3 - "$out/queued-and-unread.r2" "$out/returned/attempts" "$profile" <<'PYTHON'
from hashlib import sha256
import json
from pathlib import Path
import sys

journal, attempts, profile = map(Path, sys.argv[1:])
digest = sha256(profile.read_bytes()).hexdigest()
rows = {}
for row in attempts.read_text().splitlines():
    node, boot, logical, attempt, observed, facts = row.split('|', 5)
    rows[node, boot, logical, attempt] = int(observed), json.loads(facts)
expected = [(1, 'operator_a', 0), (2, 'operator_b', 503)]
actual = []
for row in journal.read_text().splitlines():
    version, node, boot, logical, attempt, sec, usec, ingress, route, group, strategy, host, port, media, engine, retry, trunk, value = row.split('|')
    assert version == 'r2' and value == digest
    observed = int(sec) * 1_000_000 + int(usec)
    wanted = dict(attempt=int(attempt), observed_us=observed, ingress=ingress, route=route,
                  strategy=strategy, next_hop_host=host, next_hop_port=int(port), egress_trunk=trunk, profile_sha256=value)
    for field, val in [('group', group), ('media_profile', media), ('requested_media_engine', engine), ('retry_sip_code', int(retry))]:
        if val and val != '-':
            wanted[field] = val
    assert rows[node, boot, logical, attempt] == (observed, wanted)
    actual.append((int(attempt), trunk, int(retry)))
assert sorted(actual) == expected
PYTHON
systemctl restart "$spool"
wait_for r2_capable
wait_for counts 5 10
wait_for drained
snapshot restarted
for file in cdr sessions milestones attempts; do cmp "$out/returned/$file" "$out/restarted/$file"; done

systemctl start "$signaling"
wait_for signaling_ready
call resumed-r2-call
wait_for counts 6 12
wait_for drained
snapshot final
subset returned final
[[ $(pg -c "SELECT count(*) FROM luminor.call_routing_attempt WHERE facts ? 'profile_sha256' AND facts ? 'egress_trunk'") == 10 ]]
[[ $(pg -c "SELECT count(*) FROM luminor.call_routing_attempt WHERE NOT (facts ? 'profile_sha256') AND NOT (facts ? 'egress_trunk')") == 2 ]]
retained "$r1_saved_dir" "$r1_saved_state" | cmp "$out/r1-held-before-return.txt" -
python3 - "$cdr" "$routing" "$r1_saved_dir/events.log" "$profile" "$out/final" "$w2_selection" <<'PYTHON'
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

cdr, r2, r1, profile, final = map(Path, sys.argv[1:6])
w2 = int(sys.argv[6])
digest = sha256(profile.read_bytes()).hexdigest()
routes = {}
for row in (final / 'attempts').read_text().splitlines():
    node, boot, logical, attempt, observed, facts = row.split('|', 5)
    routes[node, boot, logical, attempt] = int(observed), json.loads(facts)
route_calls = defaultdict(list)
for journal, expected_version in [(r2, 'r2'), (r1, 'r1')]:
    for row in journal.read_text().splitlines():
        if w2 and row.startswith('m1|'):
            continue
        columns = row.split('|')
        version, node, boot, logical, attempt, sec, usec, ingress, route, group, strategy, host, port, media, engine, retry = columns[:16]
        assert version == expected_version and len(columns) == (18 if version == 'r2' else 16)
        observed = int(sec) * 1_000_000 + int(usec)
        facts = dict(attempt=int(attempt), observed_us=observed, ingress=ingress, route=route,
                     strategy=strategy, next_hop_host=host, next_hop_port=int(port))
        for field, value in [('group', group), ('media_profile', media), ('requested_media_engine', engine), ('retry_sip_code', int(retry))]:
            if value and value != '-':
                facts[field] = value
        if version == 'r2':
            assert columns[17] == digest and columns[16] == {'1': 'operator_a', '2': 'operator_b'}[attempt]
            facts.update(egress_trunk=columns[16], profile_sha256=columns[17])
        assert routes.pop((node, boot, logical, attempt)) == (observed, facts)
        route_calls[node, boot, logical].append((version, int(attempt), int(retry)))
assert not routes and len(route_calls) == 6
assert all(sorted(rows) in [[('r1', 1, 0), ('r1', 2, 503)], [('r2', 1, 0), ('r2', 2, 503)]] for rows in route_calls.values())
assert sum(rows[0][0] == 'r1' for rows in route_calls.values()) == 1
ids, milestones, cdr_calls = [], [], defaultdict(list)
for row in cdr.read_text().splitlines():
    node, boot, logical, origin, worker, kind, seq, sec, usec, status, receive, attempt = row.split('|')
    seq, attempt, status = int(seq), int(attempt), int(status)
    identity = dict(Node=node, Boot=boot, Call=logical, Sequence=seq)
    ids.append(sha256(json.dumps(identity, separators=(',', ':')).encode()).hexdigest() + '.cdr')
    milestones.append('|'.join((node, boot, logical, 'egress' if attempt else '', str(attempt), kind,
                                str(int(sec) * 1_000_000 + int(usec)), str(status) if status else '', str(seq))))
    cdr_calls[node, boot, logical].append((seq, attempt, kind, status))
expected = [(1, 0, 'cdr.started', 0), (2, 0, 'cdr.answered', 200), (3, 0, 'cdr.ended', 200),
            (4, 1, 'cdr.started', 0), (5, 1, 'cdr.ended', 503), (6, 2, 'cdr.started', 0), (7, 2, 'cdr.ended', 200)]
assert cdr_calls.keys() == route_calls.keys()
assert all(sorted(rows) == expected for rows in cdr_calls.values())
assert sorted(ids) == sorted(row.split('|')[0] for row in (final / 'cdr').read_text().splitlines())
assert sorted(milestones) == sorted((final / 'milestones').read_text().splitlines())
assert sorted('|'.join(key) for key in cdr_calls) == sorted((final / 'sessions').read_text().splitlines())
print('All 42 CDR events, 42 milestones, six sessions and twelve r1/r2 attempts reconciled against native journals')
PYTHON
python3 -B "$here/check-p7-routing-media.py" "$routing" "$r1_saved_dir/events.log" >"$out/final/media"
if ((w2_selection)); then
    awk -F'|' '$4 == 2 {print $1 "|" $2 "|" $3}' "$out/final/media" | cmp "$out/final/sessions" -
    [[ -z $(comm -23 <(cut -d'|' -f1-4 "$out/final/media" | sort) \
        <(cut -d'|' -f1-4 "$out/final/attempts" | sort)) ]]
    tail -n 1 "$cdr" | cut -d'|' -f1-3 >"$out/w2-current-call.txt"
fi
pg -c 'SELECT node,boot,logical_call,attempt,observed_us,facts FROM luminor.call_media_attempt' \
    | python3 -B "$here/check-p7-routing-media.py" --sql | sort | cmp "$out/final/media" -
systemctl start luminor-sbc-api.service
wait_for curl -fsS -o /dev/null --max-time 2 http://127.0.0.1:8080/
printf 'R2_PERSISTENT_DOWNGRADE=PASS sessions=6 cdr=42 routing=12 pending=0\n'
if ((w2_selection)); then
    w2_reported() {
        local node boot logical
        IFS='|' read -r node boot logical <"$1"
        [[ $node =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$ && $boot =~ ^[0-9a-f]{32}$ && $logical =~ ^[0-9a-f]{64}$ ]] || return 1
        [[ $(pg -c "SELECT string_agg(DISTINCT reporter_ssrc::text, ',' ORDER BY reporter_ssrc::text)
          FROM luminor.call_media_rtcp_observation
          WHERE (node,boot,logical_call)=('$node','$boot','$logical') AND attempt=2 AND capture_id=271
            AND packet_type=201") == '305397760,305397761' ]] || return 1
        [[ $(pg -c "SELECT count(*) FROM luminor.call_media_rtcp_window
          WHERE (node,boot,logical_call)=('$node','$boot','$logical') AND attempt=2") -gt 0 ]]
    }
    w2_drained() { [[ $(pending /var/lib/luminor-rtcp-capture) == 0 ]]; }
    wait_for w2_reported "$out/w2-legacy-call.txt"
    printf '%s\n' 'r1: two RTCP reporters correlated with the winning attempt' >"$out/w2-evidence.txt"
    wait_for w2_reported "$out/w2-current-call.txt"
    printf '%s\n' 'r2: two RTCP reporters correlated with the winning attempt' >>"$out/w2-evidence.txt"
    wait_for w2_drained
fi
