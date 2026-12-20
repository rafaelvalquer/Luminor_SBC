#!/usr/bin/env bash
# Exercise the packaged maintenance CLI in disposable Linux namespaces.
set -euo pipefail
umask 077
[[ $EUID == 0 && $$ == 1 && $(ip -o link show | cut -d: -f2 | xargs) == lo ]]
[[ -z $(ip route show default) && -z $(ip -6 route show default) ]]
input=$(realpath -e -- "$1")
recovery=${2:-0}
[[ $recovery == 0 || $recovery == 1 || $recovery == 2 || $recovery == 3 ]]
package=luminor-sbc-config_0.1.0+rotationlab_all.deb
spool_binary=luminor-cdr-spool-recovery
if [[ $recovery == 1 ]]; then package=luminor-sbc-config_0.1.0+recoverylab_all.deb; fi
if [[ $recovery == 2 ]]; then package=luminor-sbc-config_0.1.0+framelab_all.deb; spool_binary=luminor-cdr-spool-frame-final; fi
if [[ $recovery == 3 ]]; then package=luminor-sbc-config_0.1.0+writerlab_all.deb; spool_binary=luminor-cdr-spool-writer; fi
work=$(mktemp -d /var/tmp/luminor-maintenance-probe.XXXXXXXX)
writer=
capability_pid=
cleanup() {
    if [[ $capability_pid ]]; then
        kill -TERM -- "-$capability_pid" 2>/dev/null || true
        wait "$capability_pid" 2>/dev/null || true
    fi
    if [[ $writer ]]; then
        kill -TERM -- "-$writer" 2>/dev/null || true
        wait "$writer" 2>/dev/null || true
    fi
    if [[ $recovery != 0 ]]; then umount /opt/luminor/sbc 2>/dev/null || true; fi
    umount /usr/bin/systemctl /etc/passwd /etc/group /etc/luminor/sbc /run/lock /var/lib "$work/archive" "$work/journals" 2>/dev/null || true
    if [[ $recovery == 3 ]]; then umount /run 2>/dev/null || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
chmod 0755 "$work"
mkdir "$work"/{archive,journals,config,package,runtime}
chmod 0755 "$work/config"
chown opensips:opensips "$work/runtime"
mount --make-rprivate /
mount -t tmpfs -o size=4m,mode=0755 tmpfs "$work/journals"
mount -t tmpfs -o size=4m,mode=0700 tmpfs "$work/archive"
mount -t tmpfs -o size=4m,mode=0755 tmpfs /var/lib
if [[ $recovery == 3 ]]; then
    mount -t tmpfs -o size=8m,mode=0755 tmpfs /run
    install -d -m 0755 /run/lock
fi
mount -t tmpfs -o size=4m,mode=0755 tmpfs /run/lock
mount --bind "$work/config" /etc/luminor/sbc
dpkg-deb -x "$input/$package" "$work/package"
tool=$work/package/usr/lib/luminor/sbc/journal-maintenance
runtime=$work/package/usr/lib/luminor/sbc/opensips-runtime.sh
lock=/run/lock/luminor-sbc-journal-writer.lock
install -m 0640 -o root -g opensips /dev/null "$lock"
# The real service manager stays outside this PID/network isolation. Model
# the stopped-unit metadata here; file locks and the daemon are real.
cat >"$work/systemctl" <<'SH'
#!/bin/sh
printf '%s\n' 'LoadState=loaded' 'ActiveState=inactive' 'MainPID=0' 'ControlPID=0' \
    'KillMode=control-group' 'Environment=LUMINOR_OBSERVABILITY_WRITER_LOCK=/run/lock/luminor-sbc-journal-writer.lock'
SH
chmod 0755 "$work/systemctl"
mount --bind "$work/systemctl" /usr/bin/systemctl
# Add fixture identities only to this namespace if it has the legacy installer.
fixture_id=59000
while getent passwd "$fixture_id" >/dev/null || getent group "$fixture_id" >/dev/null; do
    ((fixture_id+=1))
done
if ! getent group luminor-sbc-evi >/dev/null; then
    cp /etc/group "$work/group"
    printf 'luminor-sbc-evi:x:%s:\n' "$fixture_id" >>"$work/group"
    chmod 0644 "$work/group"
    mount --bind "$work/group" /etc/group
fi
if ! id luminor_cdr_writer >/dev/null 2>&1; then
    cp /etc/passwd "$work/passwd"
    printf 'luminor_cdr_writer:x:%s:%s::/nonexistent:/usr/sbin/nologin\n' "$fixture_id" "$(id -g opensips)" >>"$work/passwd"
    chmod 0644 "$work/passwd"
    mount --bind "$work/passwd" /etc/passwd
fi
for stream in cdr routing; do
    install -d -m 0750 -o opensips -g luminor-sbc-evi "$work/journals/$stream"
    install -m 0640 -o opensips -g luminor-sbc-evi /dev/null "$work/journals/$stream/events.log"
    printf 'fixture %s predecessor\n' "$stream" >"$work/journals/$stream/events.log"
done
for state in luminor-cdr-spool luminor-cdr-routing; do
    install -d -m 0700 -o luminor_cdr_writer "/var/lib/$state"
done
cursor() {
    local path=$1 state=$2
    local file=/var/lib/$state/.evi-journal-cursor
    printf '{"Device":%s,"Inode":%s,"Offset":%s}\n' $(stat -c '%d %i %s' -- "$path") >"$file"
    chown luminor_cdr_writer "$file"
}
cursor "$work/journals/cdr/events.log" luminor-cdr-spool
cursor "$work/journals/routing/events.log" luminor-cdr-routing
printf 'LUMINOR_OBSERVABILITY_NODE=fixture-node\nLUMINOR_OBSERVABILITY_CDR_JOURNAL=%s/cdr/events.log\nLUMINOR_OBSERVABILITY_ROUTING_JOURNAL=%s/routing/events.log\n' \
    "$work/journals" "$work/journals" >/etc/luminor/sbc/observability-compiler.env
ip link set lo up
stock=/usr/lib/x86_64-linux-gnu/opensips/modules
cat >"$work/config/opensips.cfg" <<CFG
stderror_enabled=yes
loadmodule "$stock/proto_bin.so"
socket=bin:127.0.0.1:15060
route { exit; }
CFG
chmod 0644 "$work/config/opensips.cfg"
export LUMINOR_OBSERVABILITY_STORAGE=$work/journals LUMINOR_OBSERVABILITY_WRITER_LOCK=$lock
setsid setpriv --reuid opensips --regid opensips --init-groups \
    "$runtime" --activate "$work/config/opensips.cfg" "$work/runtime/opensips.cfg" >"$work/writer.log" 2>&1 &
writer=$!
for _ in {1..35}; do
    if ss -Hltn 'sport = :15060' | grep -q '127.0.0.1:15060'; then break; fi
    sleep .2
done
if ! ss -Hltn 'sport = :15060' | grep -q '127.0.0.1:15060'; then cat "$work/writer.log"; exit 1; fi
if "$tool" rotate cdr >"$work/refusal.log" 2>&1; then exit 1; fi
grep -q 'Resource temporarily unavailable' "$work/refusal.log"
kill -TERM -- "-$writer"
wait "$writer" || true
writer=
echo 'PASS writer exclusion with OpenSIPS running under opensips UID'
for state in luminor-cdr-spool luminor-cdr-routing; do
    (
        flock --exclusive --nonblock 8
        if "$tool" rotate routing >"$work/refusal.log" 2>&1; then exit 1; fi
        grep -q 'Resource temporarily unavailable' "$work/refusal.log"
    ) 8<"/var/lib/$state"
done
echo 'PASS Routing Trace maintenance excludes both spool state locks'

journal=$work/journals/cdr/events.log
set +e
python3 - "$tool" "$journal" <<'PY'
import pathlib, runpy, sys
cli = runpy.run_path(sys.argv[1])
cli["rotation"].resume(pathlib.Path(sys.argv[2]), cli["OFFLINE_WRITER"], cli["rename"], lambda _: None, cut="pending")
PY
cut=$?
set -e
[[ $cut == 137 && -f "$journal.pending" ]]
printf 'fixture after writer restart\n' >>"$journal"
for stream in cdr routing; do
    journal=$work/journals/$stream/events.log
    state=luminor-cdr-spool
    suffix=cdr
    if [[ $stream == routing ]]; then state=luminor-cdr-routing; suffix=r1; fi
    digest=$(sha256sum <"$journal")
    "$tool" rotate "$stream" >"$work/rotation"
    id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$work/rotation")
    if "$tool" archive "$stream" "$id" --archive-root "$work/archive" >"$work/refusal.log" 2>&1; then exit 1; fi
    grep -q 'checkpoint has not reached the successor' "$work/refusal.log"
    [[ $(sha256sum <"$journal.sealed") == "$digest" ]]
    printf 'fixture %s successor\n' "$stream" >"$journal"
    cursor "$journal" "$state"
    "$tool" archive "$stream" "$id" --archive-root "$work/archive" >"$work/receipt"
    "$tool" archive "$stream" "$id" --archive-root "$work/archive" | cmp - "$work/receipt"
    [[ $(sha256sum <"$work/archive/$stream/$id.$suffix") == "$digest" && ! -e "$journal.sealed" ]]
    python3 -c 'import json,sys; receipt=json.load(open(sys.argv[2])); print(sys.argv[1], receipt["bytes"], receipt["sha256"])' "$stream" "$work/receipt"
done
echo 'PASS interrupted rotation, successor checkpoint, verified archive and idempotence'

if "$tool" rotate rtcp-window >"$work/refusal.log" 2>&1; then exit 1; fi
grep -Fq 'journal stream is not provisioned: rtcp-window' "$work/refusal.log"
stream=rtcp-window
state=luminor-cdr-rtcp-window
journal=$work/journals/$stream/events.log
install -d -m 0750 -o opensips -g luminor-sbc-evi "$(dirname "$journal")"
install -m 0640 -o opensips -g luminor-sbc-evi /dev/null "$journal"
printf 'fixture W2 predecessor\n' >"$journal"
install -d -m 0700 -o luminor_cdr_writer "/var/lib/$state"
cursor "$journal" "$state"
printf 'LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL=%s\n' "$journal" >>/etc/luminor/sbc/observability-compiler.env
(
    flock --exclusive --nonblock 8
    if "$tool" rotate routing >"$work/refusal.log" 2>&1; then exit 1; fi
    grep -Fq 'Resource temporarily unavailable' "$work/refusal.log"
) 8<"/var/lib/$state"
touch "/var/lib/$state/queued"
if "$tool" rotate "$stream" >"$work/refusal.log" 2>&1; then exit 1; fi
grep -Fq 'spool must be drained' "$work/refusal.log"
rm -- "/var/lib/$state/queued"
digest=$(sha256sum <"$journal")
"$tool" rotate "$stream" >"$work/rotation"
id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$work/rotation")
if "$tool" archive "$stream" "$id" --archive-root "$work/archive" >"$work/refusal.log" 2>&1; then exit 1; fi
grep -Fq 'checkpoint has not reached the successor' "$work/refusal.log"
[[ $(sha256sum <"$journal.sealed") == "$digest" ]]
printf 'fixture W2 successor\n' >"$journal"
cursor "$journal" "$state"
"$tool" archive "$stream" "$id" --archive-root "$work/archive" >"$work/receipt"
"$tool" archive "$stream" "$id" --archive-root "$work/archive" | cmp - "$work/receipt"
[[ $(sha256sum <"$work/archive/$stream/$id.r1") == "$digest" && ! -e "$journal.sealed" ]]
printf 'PASS RTCP W2 opt-in, exclusion, drained state, successor checkpoint and verified archive %s\n' "$digest"

old_id=$id
old_payload=$work/archive/$stream/$old_id.r1
old_receipt=$work/archive/$stream/$old_id.json
expired_receipt=$work/archive/$stream/$old_id.expired.json
"$tool" rotate "$stream" >"$work/rotation"
id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$work/rotation")
printf 'fixture W2 current generation\n' >"$journal"
cursor "$journal" "$state"
"$tool" archive "$stream" "$id" --archive-root "$work/archive" >"$work/fresh-receipt"
fresh_payload=$work/archive/$stream/$id.r1
fresh_receipt=$work/archive/$stream/$id.json
checkpoint=/var/lib/$state/.evi-journal-cursor
stat -c '%d:%i %n' "$journal" "$checkpoint" >"$work/live-identity"
find "$work/archive/cdr" "$work/archive/routing" -type f -print0 | sort -z |
    xargs -0 sha256sum >"$work/other-streams.sha256"
sha256sum "$journal" "$checkpoint" "$fresh_payload" "$fresh_receipt" >>"$work/other-streams.sha256"

policy=/etc/luminor/sbc/rtcp-window-archive-retention.json
restore=/etc/luminor/sbc/observability-restore.pending
if "$tool" expire-rtcp-window >"$work/refusal.log" 2>&1; then exit 1; fi
grep -Fq 'No such file or directory' "$work/refusal.log"
printf '{"archive_root":"%s","max_age_seconds":120,"receipt_max_age_seconds":120}\n' "$work/journals" >"$policy"
if "$tool" expire-rtcp-window >"$work/refusal.log" 2>&1; then exit 1; fi
grep -Fq 'different dedicated mount' "$work/refusal.log"
printf '{"archive_root":"%s","max_age_seconds":120,"receipt_max_age_seconds":120}\n' "$work/archive" >"$policy"
python3 - "$old_receipt" <<'PY'
import json, pathlib, sys, time
path = pathlib.Path(sys.argv[1])
receipt = json.loads(path.read_bytes())
receipt["archived_at_ns"] = time.time_ns() - 300_000_000_000
path.write_text(json.dumps(receipt), encoding="ascii")
PY
touch "$restore"
if "$tool" expire-rtcp-window >"$work/refusal.log" 2>&1; then exit 1; fi
grep -Fq 'suspended during an observability restore' "$work/refusal.log"
rm -- "$restore"
(
    flock --exclusive --nonblock 8
    if "$tool" expire-rtcp-window >"$work/refusal.log" 2>&1; then exit 1; fi
    grep -Fq 'Resource temporarily unavailable' "$work/refusal.log"
) 8</etc/luminor/sbc/opensips.cfg.deployment-lock
[[ -f $old_payload && -f $old_receipt && ! -e $expired_receipt ]]
cp -p -- "$old_payload" "$work/payload-copy"
printf '%s\n' 'damage in archived predecessor' >>"$old_payload"
if "$tool" expire-rtcp-window >"$work/refusal.log" 2>&1; then exit 1; fi
grep -Fq 'cannot verify archive copy and receipt' "$work/refusal.log"
[[ -f $old_payload && -f $old_receipt && ! -e $expired_receipt ]]
cp -p -- "$work/payload-copy" "$old_payload"
"$tool" expire-rtcp-window >"$work/sweep.json"
[[ ! -e $old_payload && ! -e $old_receipt && -f $expired_receipt ]]
python3 - "$work/sweep.json" "$expired_receipt" "$old_id" <<'PY'
import json, pathlib, sys, time
sweep, path = (pathlib.Path(arg) for arg in sys.argv[1:3])
assert json.loads(sweep.read_bytes()) == {"expired": [sys.argv[3]], "purged_receipts": []}
receipt = json.loads(path.read_bytes())
assert receipt["archived_at_ns"] <= receipt["expired_at_ns"] <= time.time_ns()
PY
"$tool" expire-rtcp-window | grep -Fx '{"expired": [], "purged_receipts": []}'
[[ -f $expired_receipt ]]
python3 - "$expired_receipt" <<'PY'
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
receipt = json.loads(path.read_bytes())
receipt["expired_at_ns"] = receipt["archived_at_ns"]
path.write_text(json.dumps(receipt), encoding="ascii")
PY
"$tool" expire-rtcp-window | grep -Fx "{\"expired\": [], \"purged_receipts\": [\"$old_id\"]}"
[[ ! -e $expired_receipt && ! -e $old_payload ]]
stat -c '%d:%i %n' "$journal" "$checkpoint" | cmp - "$work/live-identity"
sha256sum --quiet --check "$work/other-streams.sha256"
echo 'PASS W2 retention preserves live journal, checkpoint, recent W2 archive and other streams'

if [[ $recovery != 0 ]]; then
    mkdir -p "$work/spool-deployment/bin"
    chmod 0755 "$work/spool-deployment" "$work/spool-deployment/bin"
    install -m 0755 "$input/$spool_binary" "$work/spool-deployment/bin/luminor-cdr-spool"
    mount --bind "$work/spool-deployment" /opt/luminor/sbc
    journal=$work/journals/cdr/events.log
    prefix=$(printf 'fixture-node|%032d|%064d|opensips|0|cdr.started|1|1728000000|0|0|-|0' 1 1)
    next=$(printf 'fixture-node|%032d|%064d|opensips|0|cdr.answered|2|1728000001|0|200|-|0' 1 1)
    printf '%s\n' "$prefix" >"$journal"
    cursor "$journal" luminor-cdr-spool
    printf '%.64s' "$prefix" >>"$journal"
    resume=$(stat -c %s "$journal")
    printf '%s\n' "$next" >>"$journal"
    digest=$(sha256sum "$journal" | cut -d' ' -f1)
    if "$tool" recover-cdr --segment-sha256 "$digest" --resume-offset "$((resume-1))" >"$work/refusal.log" 2>&1; then exit 1; fi
    grep -Fq 'CDR journal recovery preflight failed' "$work/refusal.log"
    [[ ! -e $journal.sealed && ! -e $work/journals/cdr.recovery.json ]]
    "$tool" recover-cdr --segment-sha256 "$digest" --resume-offset "$resume" >"$work/recovery"
    "$tool" recover-cdr --segment-sha256 "$digest" --resume-offset "$resume" | cmp - "$work/recovery"
    id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$work/recovery")
    if "$tool" archive cdr "$id" --archive-root "$work/archive" >"$work/refusal.log" 2>&1; then exit 1; fi
    grep -Fq 'checkpoint has not reached the successor' "$work/refusal.log"
    cursor "$journal" luminor-cdr-spool
    "$tool" archive cdr "$id" --archive-root "$work/archive" >"$work/receipt"
    "$tool" archive cdr "$id" --archive-root "$work/archive" | cmp - "$work/receipt"
    [[ $(sha256sum "$work/archive/cdr/$id.cdr" | cut -d' ' -f1) == "$digest" ]]
    [[ -s $work/archive/cdr/$id.recovery.json && ! -e $work/journals/cdr.recovery.json ]]
    printf 'PASS recovery preflight, boundary refusal, preserved source and receipt %s\n' "$digest"
fi

if [[ $recovery == 2 ]]; then
    journal=$work/journals/cdr/events.log
    state=luminor-cdr-spool
    body='fixture-node|00000000000000000000000000000001|0000000000000000000000000000000000000000000000000000000000000001|opensips|0|cdr.started|1|1728000000|0|0|-|0'
    checksum=$(printf '%s' "$body" | sha256sum | cut -d' ' -f1)
    printf '@LUMINOR-CDR/2@|%s|%s|@END!' "$checksum" "$body" >"$journal"
    digest=$(sha256sum "$journal" | cut -d' ' -f1)
    cursor "$journal" "$state"
    if "$tool" rotate cdr >"$work/refusal.log" 2>&1; then exit 1; fi
    grep -Fq 'cannot seal a partial journal record' "$work/refusal.log"
    [[ -f $journal.pending && ! -e $journal.sealed ]]
    python3 - "/var/lib/$state/.evi-journal-cursor" <<'PY'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
checkpoint = json.loads(p.read_bytes())
checkpoint["FrameSeparatorPending"] = True
p.write_text(json.dumps(checkpoint))
PY
    "$tool" rotate cdr >"$work/frame-rotation"
    id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$work/frame-rotation")
    [[ $(sha256sum "$journal.sealed" | cut -d' ' -f1) == "$digest" ]]
    cursor "$journal" "$state"
    "$tool" archive cdr "$id" --archive-root "$work/archive" >"$work/frame-receipt"
    [[ $(sha256sum "$work/archive/cdr/$id.cdr" | cut -d' ' -f1) == "$digest" ]]
    printf 'PASS confirmed CDR frame without LF sealed and archived %s\n' "$digest"
fi

if [[ $recovery == 3 ]]; then
    cdr_file=$work/journals/cdr/events.log
    capability_cfg=$work/config/frame-activation.cfg
    {
        printf '# luminor-requires: cdr-journal-frame-v2\n'
        cat "$work/config/opensips.cfg"
        printf 'loadmodule "%s/event_flatstore.so"\n' "$stock"
        printf 'modparam("event_flatstore", "suppress_event_name", 1)\n'
        printf 'startup_route {\n    xlog("L_INFO", "fixture startup");\n    subscribe_event("E_LUMINOR_CDR_JOURNAL", "flatstore:%s");\n}\n' "$cdr_file"
    } >"$capability_cfg"
    chmod 0644 "$capability_cfg"
    if "$runtime" --prepare "$capability_cfg" "$work/runtime/opensips.cfg" >"$work/refusal.log" 2>&1; then exit 1; fi
    grep -Fq 'Framed CDR journal requires guarded signaling activation' "$work/refusal.log"
    start_writer() {
        setsid setpriv --reuid opensips --regid opensips --init-groups \
            "$runtime" --activate "$capability_cfg" "$work/runtime/opensips.cfg" >"$work/frame-writer.log" 2>&1 &
        writer=$!
        for _ in {1..60}; do
            if ss -Hltn 'sport = :15060' | grep -q '127.0.0.1:15060'; then return; fi
            sleep .12
        done
        cat "$work/frame-writer.log" >&2
        return 1
    }
    stop_writer() {
        kill -TERM -- "-$writer"
        wait "$writer" || true
        writer=
    }
    start_writer
    grep -Fq 'could not confirm reader capability, journal identity or an append boundary' "$work/frame-writer.log"
    if grep -Fq 'subscribe_event("E_LUMINOR_CDR_JOURNAL"' "$work/runtime/opensips.cfg"; then exit 1; fi
    stop_writer
    echo 'PASS boot without spool kept signaling and suppressed the framed journal'

    user_uid=$(id -u luminor_cdr_writer)
    opensips_uid=$(id -u opensips)
    opensips_gid=$(id -g opensips)
    evi_gid=$(getent group luminor-sbc-evi | cut -d: -f3)
    install -d -m 0700 -o "$user_uid" -g "$opensips_gid" \
        /run/luminor-cdr-metrics "$work/admission" "$work/evi" /var/lib/frame-spool
    printf 'host=%s dbname=fixture user=fixture sslmode=disable\n' "$work/no-postgres" >"$work/frame-dsn"
    chown "$user_uid" "$work/frame-dsn"
    setsid bash -c 'sleep 1.2; exec "$@"' -- setpriv \
        --reuid "$user_uid" --regid "$opensips_gid" --groups "$evi_gid" \
        /opt/luminor/sbc/bin/luminor-cdr-spool --node fixture-node --state-dir /var/lib/frame-spool \
        --admission-socket "$work/admission/admission.sock" --evi-socket "$work/evi/events.sock" \
        --evi-journal "$cdr_file" --evi-uid "$opensips_uid" --evi-gid "$evi_gid" \
        --db-url-file "$work/frame-dsn" --metrics-socket /run/luminor-cdr-metrics/metrics.sock \
        >"$work/frame-spool.log" 2>&1 &
    capability_pid=$!
    start_writer
    if ! /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-journal-v2 "$cdr_file" ||
        ! grep -Fq 'subscribe_event("E_LUMINOR_CDR_JOURNAL"' "$work/runtime/opensips.cfg"; then
        cat "$work/frame-spool.log" "$work/frame-writer.log" >&2
        exit 1
    fi
    stop_writer
    kill -TERM -- "-$capability_pid"
    wait "$capability_pid"
    capability_pid=
    echo 'PASS guarded activation waited for the live spool and matched the journal inode'
fi
