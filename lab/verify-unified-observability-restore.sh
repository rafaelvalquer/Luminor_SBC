#!/usr/bin/env bash
# Restore a verified capture into the fresh guest prepared by the capture fixture.
set -euo pipefail
umask 077
evidence=${1:?evidence directory}
snapshot=${2:?read-only snapshot}
digest=${3:?trusted manifest digest}
helper=${4:?restore helper}
[[ $EUID == 0 && $(systemd-detect-virt --vm) == qemu && $(ls /sys/class/net) == lo ]]
journal=/mnt/proof-journal
archive=/mnt/proof-archive
spool=luminor-sbc-cdr-spool.service
root=/etc/luminor/sbc
cdr_queue=/var/lib/luminor-cdr-spool
routing_queue=/var/lib/luminor-cdr-routing
source "$(dirname -- "$helper")/restore-unified-clean-debian.sh"
install -d -m 0700 -o luminor_cdr_writer -g luminor_cdr_writer "$cdr_queue" "$routing_queue"

empty_state() {
    [[ ! -s $journal/cdr/events.log && ! -s $journal/routing/events.log ]]
    [[ -z $(find "$cdr_queue" "$routing_queue" "$archive/cdr" "$archive/routing" -mindepth 1 -print -quit) ]]
    [[ $(pg -c "$counts_sql") == '0|0|0' ]]
    [[ $(systemctl show -p ActiveState --value "$spool") == inactive ]]
}
reject() {
    local label=$1
    shift
    if python3 -B "$helper" "$@" >"$evidence/$label.log" 2>&1; then
        printf 'unexpected restore success: %s\n' "$label" >&2
        exit 1
    fi
    empty_state
}
empty_state
reject wrong-hash "$snapshot" "$(printf '%064d' 0)" "$archive"
grep -Fq 'snapshot manifest hash mismatch' "$evidence/wrong-hash.log"
sed -i 's/NODE=fixture-node/NODE=wrong-node/' "$root/observability-compiler.env"
reject wrong-node "$snapshot" "$digest" "$archive"
grep -Fq 'snapshot format or node mismatch' "$evidence/wrong-node.log"
sed -i 's/NODE=wrong-node/NODE=fixture-node/' "$root/observability-compiler.env"

# Force an error after files have been published but before the SQL commit.
pg -c 'CREATE VIEW public.restore_dependency AS SELECT * FROM luminor.commercial_session'
before=$(stat -c '%d:%i' "$journal/"{cdr,routing}/events.log)
reject sql-rollback "$snapshot" "$digest" "$archive"
grep -Fq 'restore_dependency' "$evidence/sql-rollback.log"
! grep -Fq 'commit could not be confirmed' "$evidence/sql-rollback.log"
[[ $(stat -c '%d:%i' "$journal/"{cdr,routing}/events.log) == "$before" ]]
[[ $(pg -c 'SELECT count(*) FROM public.restore_dependency') == 0 ]]
pg -c 'DROP VIEW public.restore_dependency'

python3 -B "$helper" "$snapshot" "$digest" "$archive"
[[ ! -e $cdr_queue/.evi-journal-cursor && ! -e $routing_queue/.evi-journal-cursor ]]
for stream in cdr routing; do
    cmp "$snapshot/$stream.journal" "$journal/$stream/events.log"
    cmp "$snapshot/archive/$stream/$(printf 'e%.0s' {1..32}).expired.json" \
        "$archive/$stream/$(printf 'e%.0s' {1..32}).expired.json"
    diff -r "$snapshot/archive/$stream" "$archive/$stream"
done
diff -r "$snapshot/queues/cdr" "$cdr_queue"
diff -r "$snapshot/queues/routing" "$routing_queue"
[[ $(pg -c "$counts_sql") == '1|0|0' ]]

# Restore table ACLs while the spool is stopped. Exercise real Unix peer auth.
pg <<'SQL'
CREATE ROLE luminor_cdr_writer LOGIN;
GRANT CONNECT ON DATABASE luminor_alpha TO luminor_cdr_writer;
GRANT USAGE ON SCHEMA luminor TO luminor_cdr_writer;
GRANT SELECT, INSERT ON luminor.cdr_event,luminor.commercial_session,luminor.cdr_milestone,luminor.call_routing_attempt TO luminor_cdr_writer;
GRANT UPDATE (observed_us,sip_response,producer_sequence) ON luminor.cdr_milestone TO luminor_cdr_writer;
SQL
runuser -u luminor_cdr_writer -- psql -XAtq -h /var/run/postgresql -d luminor_alpha \
    -c 'SELECT count(*) FROM luminor.commercial_session' | grep -Fxq 1
systemctl start "$spool"

ready() {
    [[ -s $cdr_queue/.evi-journal-cursor && -s $routing_queue/.evi-journal-cursor ]]
    [[ -z $(find "$cdr_queue" "$routing_queue" -name '*.cdr' -print -quit) ]]
    [[ $(pg -c "$counts_sql") == '2|1|0' ]]
    [[ $(pg -c 'SELECT count(*) FROM luminor.call_routing_attempt') == 1 ]]
}
for _ in {1..80}; do
    if ready; then break; fi
    sleep .25
done
ready
pg -c 'SELECT logical_call FROM luminor.commercial_session ORDER BY logical_call' >"$evidence/calls-after.txt"
pg -c 'SELECT logical_call,attempt FROM luminor.call_routing_attempt' >"$evidence/routing-after.txt"
printf '%s\n' "$(printf 'a%.0s' {1..64})" "$(printf 'c%.0s' {1..64})" | cmp "$evidence/calls-after.txt" -
printf '%s|1\n' "$(printf 'c%.0s' {1..64})" | cmp "$evidence/routing-after.txt" -
python3 - "$journal" "$snapshot" "$cdr_queue" "$routing_queue" <<'PY'
import json
from pathlib import Path
import sys

journal, snapshot, *queues = map(Path, sys.argv[1:])
for stream, queue in zip(("cdr", "routing"), queues, strict=True):
    cursor = json.loads((queue / ".evi-journal-cursor").read_text())
    old = json.loads((snapshot / f"{stream}.source-cursor.json").read_text())
    active = (journal / stream / "events.log").stat()
    assert (cursor["Device"], cursor["Inode"], cursor["Offset"]) == (active.st_dev, active.st_ino, active.st_size)
    assert (cursor["Device"], cursor["Inode"]) != (old["Device"], old["Inode"])
PY
systemctl restart "$spool"
sleep 2
ready
pg -c 'SELECT logical_call FROM luminor.commercial_session ORDER BY logical_call' | cmp "$evidence/calls-after.txt" -
pg -c 'SELECT logical_call,attempt FROM luminor.call_routing_attempt' | cmp "$evidence/routing-after.txt" -
systemctl is-active --quiet "$spool"
printf 'P8 UNIFIED OBSERVABILITY RESTORE PASS\n' | tee "$evidence/status.txt"
