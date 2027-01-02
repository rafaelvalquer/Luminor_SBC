# Run only in the isolated second-boot guest after validating retained state.
set -euo pipefail
umask 077
export PATH=/usr/lib/postgresql/17/bin:/usr/sbin:/usr/bin:/bin
grep -qw 'luminor.rc1_reboot_state=1' /proc/cmdline
test "$(cat /proc/1/comm)" = systemd
test "$(ip -o link show | awk -F ': ' '{print $2}')" = lo
work=/tmp/rc1-queue-pg
export PGHOST=$work/socket PGUSER=postgres PGDATABASE=rc1_reboot
storage=/var/lib/luminor-observability
fixture=/opt/luminor-rc1
sip=luminor-sbc-signaling.service
media=luminor-sbc-media.service
spool=luminor-sbc-cdr-spool.service
query() {
    runuser -u postgres -- psql -XqAt -v ON_ERROR_STOP=1 "$@"
}

automatic=${LUMINOR_RC1_REBOOT_AUTOMATIC:-0}
prep_only=${LUMINOR_RC1_REBOOT_PREP_ONLY:-0}
if [[ $automatic == 0 || $prep_only == 1 ]]; then
for ((attempt=0; attempt<100; attempt++)); do
    [[ ! -b /dev/vdc ]] || break
    sleep .2
done
[[ $(blockdev --getro /dev/vdc) == 1 ]]
mkdir -p "$fixture" /repo /runtime /proof
mount -t ext4 -o ro,noload,nodev,nosuid /dev/vdc "$fixture"
mount --bind "$fixture/repo" /repo
mount --bind "$fixture/runtime" /runtime
(cd "$fixture" && sha256sum --strict --quiet -c fixture-qualification.sha256)
seal=/var/lib/luminor-rc1-lab/fixture-ordinary-manifest.json
[[ -s $seal && ! -L $seal && $(stat -c "%u:%a" "$seal") == 0:444 ]]
mount --bind "$seal" "$fixture/return-runtime.json"
mount -o remount,bind,ro "$fixture/return-runtime.json"
ip link set lo up
for addr in 10 20 30 101 102 103 151 152 153; do ip addr add "192.168.56.$addr/32" dev lo; done

install -d -m 0711 "$work"
install -d -m 0755 -o postgres -g postgres "$PGHOST"
install -d -m 0700 -o postgres -g postgres "$work/db"
runuser -u postgres -- initdb -D "$work/db" --auth-local=peer --auth-host=reject --no-locale >/dev/null
sed -i '1i local all luminor_rc1_lab_cdr peer map=rc1_reboot' "$work/db/pg_hba.conf"
printf '%s\n' 'rc1_reboot luminor-rc1-cdr luminor_rc1_lab_cdr' >> "$work/db/pg_ident.conf"
runuser -u postgres -- pg_ctl -D "$work/db" -o "-h '' -k $PGHOST" -l "$work/db/server.log" -w start >/dev/null
cleanup() {
    local status=$?
    if ((status)); then
        journalctl -b --no-pager -n 20 -u "$sip" -u "$media" -u "$spool" || true
    fi
    systemctl stop "$sip" "$media" "$spool" || true
    runuser -u postgres -- pg_ctl -D "$work/db" -m fast -w stop >/dev/null
    return "$status"
}
trap cleanup EXIT
runuser -u postgres -- createdb "$PGDATABASE"
for migration in /repo/database/migrations/*.sql; do
    args=(--single-transaction)
    if grep -q '^-- +goose NO TRANSACTION' "$migration"; then args=(); fi
    awk '/^-- \+goose Down/ {exit} {print}' "$migration" | query "${args[@]}" -f -
done
query <<'SQL'
CREATE ROLE luminor_rc1_lab_cdr LOGIN;
GRANT USAGE ON SCHEMA luminor TO luminor_rc1_lab_cdr;
GRANT SELECT, INSERT ON luminor.cdr_event, luminor.commercial_session, luminor.cdr_milestone TO luminor_rc1_lab_cdr;
GRANT UPDATE (observed_us, sip_response, producer_sequence) ON luminor.cdr_milestone TO luminor_rc1_lab_cdr;
SQL
printf 'host=%s dbname=%s user=luminor_rc1_lab_cdr sslmode=disable\n' "$PGHOST" "$PGDATABASE" > "$work/cdr-postgres-dsn"
mount -t tmpfs -o mode=0755,nosuid,nodev,size=16m tmpfs "$storage"
mount -t tmpfs -o mode=0700,nosuid,nodev,size=16m tmpfs /var/lib/luminor-cdr-spool
install -d -m 0750 -o opensips -g luminor-sbc-evi "$storage/cdr"
install -m 0640 -o opensips -g luminor-sbc-evi /evidence/ordinary-observability/cdr/events.log "$storage/cdr/events.log"
install -d -m 0750 -o luminor-rc1-cdr -g luminor-sbc-evi /run/luminor-sbc-evi
install -m 0640 -o root -g opensips /dev/null /run/lock/luminor-sbc-journal-writer.lock
install -m 0644 "/repo/research/performance-lab-v3/candidate/systemd/$spool" "/run/systemd/system/$spool"
systemctl daemon-reload
systemctl start "$spool"
    if [[ $prep_only == 1 ]]; then
        trap - EXIT
        return 0
    fi
fi

drain() {
    for ((attempt=0; attempt<100; attempt++)); do
        systemctl is-active --quiet "$spool"
        if [[ $(query -c "SELECT (SELECT count(*) FROM luminor.commercial_session) || ':' ||
            (SELECT count(*) FROM luminor.cdr_event) || ':' || (SELECT count(*) FROM luminor.cdr_milestone)") == "$1" ]] &&
            python3 -B - "$storage/cdr/events.log" <<'PYTHON'
import json
from pathlib import Path
import sys
file = Path(sys.argv[1]).stat()
cursor = Path("/var/lib/luminor-cdr-spool/.evi-journal-cursor")
if not cursor.is_file():
    sys.exit(1)
current = json.loads(cursor.read_bytes())
sys.exit((current["Device"], current["Inode"], current["Offset"]) != (file.st_dev, file.st_ino, file.st_size))
PYTHON
        then
            return 0
        fi
        sleep .1
    done
    echo "ProjeÃ§Ã£o CDR nÃ£o atingiu $1" >&2
    return 1
}
drain 3:15:15
if [[ $automatic == 1 ]]; then
    for unit in "$sip" "$media"; do
        [[ $(systemctl show "$unit" -p UnitFileState --value) == disabled ]]
        systemctl is-active --quiet "$unit"
    done
    sip_started=$(systemctl show "$sip" -p ActiveEnterTimestampMonotonic --value)
    media_started=$(systemctl show "$media" -p ActiveEnterTimestampMonotonic --value)
    [[ $media_started =~ ^[1-9][0-9]*$ && $sip_started =~ ^[1-9][0-9]*$ ]]
    check_started=$(systemctl show luminor-rc1-reboot-check.service -p ExecMainStartTimestampMonotonic --value)
    [[ $check_started =~ ^[1-9][0-9]*$ ]]
    ((media_started <= sip_started && sip_started <= check_started))
else
    systemctl start "$sip"
fi
probe=$(python3 -B - "$fixture/exercise.py" <<'PYTHON'
import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace

suite = runpy.run_path(sys.argv[1])
runtime = suite["rc1_systemd"]
expected = json.loads(Path("/evidence/queue-result.json").read_bytes())["runtime_evidence"]["return_runtime"]["subsequent_runtime"]
def inspect():
    return runtime.SystemdGenericReturn.live_identity(SimpleNamespace(
        target_artifact_sha256=expected["artifact_sha256"]), expected["effective_sha256"])

identity = runtime.wait_runtime(inspect)
assert identity["boot_id"] != expected["boot_id"]
runtime.assert_rc1_units_stopped()
origins = set()
media = suite["smoke"]("reboot-generic", [{"ng_port": 2223}], origins)
def drained():
    inventory = suite["ng"].list_calls(port=2223)
    if inventory["calls"] or inventory["limit_reached"]:
        raise RuntimeError("sessões NG residuais após o canário")

runtime.wait_runtime(drained)
assert inspect() == identity and len(origins) == 1
print(json.dumps({"sip_dialogues": len(origins), "rtp_packets": media[0]["rtp_packets"],
                  "artifact_sha256": identity["artifact_sha256"],
                  "effective_sha256": identity["effective_sha256"], "session_residual": 0}, sort_keys=True))
PYTHON
)
drain 4:20:20
python3 -B - "$probe" "$automatic" "${sip_started:-0}" "${media_started:-0}" "${check_started:-0}" <<'PYTHON'
import json
import sys
print("RC1_REBOOT_MEDIA=" + json.dumps({
    **json.loads(sys.argv[1]), "status": "PASS_GENERIC_SIP_RTP_AFTER_REBOOT",
    "postgres_rebuilt_before_canary": {"sessions": 3, "events": 15, "milestones": 15},
    "postgres_after_canary": {"sessions": 4, "events": 20, "milestones": 20},
    "original_database_reused": False,
    "automatic_sip_media_start": sys.argv[2] == "1",
    "sip_active_enter_monotonic_us": int(sys.argv[3]),
    "media_active_enter_monotonic_us": int(sys.argv[4]),
    "check_exec_start_monotonic_us": int(sys.argv[5]),
}, sort_keys=True))
PYTHON
