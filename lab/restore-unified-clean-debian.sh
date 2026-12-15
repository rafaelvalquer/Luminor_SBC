#!/usr/bin/env bash
# Restore the lab backup after a fresh installation, using the bundle telemetry helper.
set -euo pipefail
umask 077
export LC_ALL=C

verify_backup() (
    cd -- "$1" || return 1
    local expected
    expected=$(printf '%s\n' backup.dump counts.txt initial-admin-password opensips.cfg \
        profile.json revision.txt rtpengine.conf totp-key)

    # A valid checksum for a subset is insufficient before the database swap.
    [[ -z $(find . -mindepth 1 -maxdepth 1 ! \( -type f -links 1 \) -printf x -quit) ]] || return 1
    cmp -s <(printf '%s\n' "$expected" SHA256SUMS | tr '\n' '\0' | sort -z) \
        <(find . -mindepth 1 -maxdepth 1 -printf '%f\0' | sort -z) || return 1
    cmp -s <(printf '%s\n' "$expected") <(
        awk 'length($1) == 64 && $1 ~ /^[0-9a-f]+$/ && substr($0, 65, 2) == "  " {
            print substr($0, 67)
            next
        }
        { print "invalid checksum entry" }
        ' SHA256SUMS | sort
    ) || return 1
    sha256sum --check --strict --quiet SHA256SUMS
)

pg() {
    runuser -u postgres -- env -i PATH=/usr/bin:/bin \
        psql -XAtq -v ON_ERROR_STOP=1 --host=/var/run/postgresql --port=5432 \
        --username=postgres --dbname=luminor_alpha "$@"
}

counts_sql='SELECT (SELECT count(*) FROM luminor.commercial_session),(SELECT count(*) FROM luminor.cdr_milestone),(SELECT count(*) FROM luminor.sip_trace_message)'

prepare_postgres_restore() {
    # Decode the whole archive before stopping services. psql gets a complete
    # script even if pg_restore encounters a corrupt data block.
    pg_restore --clean --if-exists --no-owner --no-privileges --file=- <"$1" >"$2"
}

restore_postgres() {
    local expected=$2 check counters="$counts_sql" fields="sessions, milestones, messages"
    local -a witness=() receipt=()
    if [[ $expected =~ ^[0-9]+\|[0-9]+\|[0-9]+\|[0-9]+$ ]]; then
        counters+=',(SELECT count(*) FROM luminor.call_routing_attempt)'
        fields+=', attempts'
        witness=(--command="SELECT 'LUMINOR_RESTORE_XID=' || pg_current_xact_id()")
    elif [[ ! $expected =~ ^[0-9]+\|[0-9]+\|[0-9]+$ ]]; then
        return 1
    fi
    check=$(cat <<SQL
DO \$\$
BEGIN
    IF (SELECT concat_ws('|', $fields)
        FROM ($counters) AS restored($fields)) <> '$expected' THEN
        RAISE EXCEPTION 'restored PostgreSQL counts differ from the backup';
    END IF;
END \$\$;
SQL
)
    if [[ ${3:-} ]]; then
        [[ $3 =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] || return 1
        receipt=(--command="SET LOCAL synchronous_commit = on;
            CREATE SCHEMA IF NOT EXISTS luminor_lab_recovery;
            CREATE TABLE IF NOT EXISTS luminor_lab_recovery.observability_commit (token uuid PRIMARY KEY);
            INSERT INTO luminor_lab_recovery.observability_commit VALUES ('$3');")
    fi
    pg --single-transaction "${witness[@]}" --file=- --command="$check" "${receipt[@]}" <"$1"
}

if [[ ${BASH_SOURCE[0]} != "$0" ]]; then
    return
fi

if [[ ${1:-} == --verify-backup ]]; then
    [[ $# == 2 ]]
    verify_backup "$2"
    exit
fi

input=${1:?input directory}
evidence=${2:?evidence directory}
backup=${3:?read-only backup directory}
[[ $EUID == 0 && $(cat /proc/1/comm) == systemd ]]
[[ ${LUMINOR_CLEAN_VM:-0} == 1 && $(systemd-detect-virt --vm) == qemu ]]
[[ $backup == /opt/lab-backup && $(findmnt -n -o OPTIONS -T "$backup") =~ (^|,)ro(,|$) ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
verify_backup "$backup"
release=$(cat "$backup/revision.txt")
app=/opt/luminor/sbc/alpha/current
config=/etc/luminor/sbc
[[ $(cat "$app/COMMIT") == "$release" ]]
[[ $(cat "$config/cdr-spool.env") == LUMINOR_CDR_NODE=unified-node ]]
mapfile -t trace_env <"$config/sip-trace.env"
[[ ${#trace_env[@]} == 2 && ${trace_env[0]} == LUMINOR_SIP_TRACE_NODE=unified-node ]]
[[ ${trace_env[1]} == LUMINOR_SIP_TRACE_LISTENERS=192.168.56.20:5060,127.0.0.1:15060 ]]
listeners=${trace_env[1]#*=}
expected_counts=$(cat "$backup/counts.txt")
[[ $expected_counts =~ ^[0-9]+\|[0-9]+\|[0-9]+$ ]]
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
bundle=$work/alpha
mkdir "$bundle"
prepare_postgres_restore "$backup/backup.dump" "$work/restore.sql"
tar -xzf "$input/alpha.tar.gz" -C "$bundle"
[[ $(cat "$bundle/COMMIT") == "$release" ]]
(cd "$bundle" && sha256sum --strict --check --quiet SHA256SUMS)
systemctl stop luminor-sbc-signaling.service luminor-sbc-cdr-spool.service luminor-sbc-sip-trace.service \
    luminor-sbc-alpha.target luminor-sbc-api.service luminor-sbc-agent.service postgresql@17-main.service
systemctl start postgresql@17-main.service
[[ $(pg -c "$counts_sql") == '0|0|0' ]]
restore_postgres "$work/restore.sql" "$expected_counts"
install -m 0600 "$backup/totp-key" "$backup/initial-admin-password" "$config/alpha/"
bash "$input/lab/install-alpha-console.sh" "$release" "$bundle" >"$evidence/alpha-restored.log" 2>&1
bash "$input/installer/install-telemetry.sh" unified-node "$listeners" 1
install -m 0644 "$backup/opensips.cfg" "$backup/rtpengine.conf" "$config/"
systemctl restart luminor-sbc-media.service luminor-sbc-signaling.service
pg -c "$counts_sql" >"$evidence/restored-counts.txt"
(cd "$backup" && sha256sum backup.dump opensips.cfg rtpengine.conf profile.json) >"$evidence/restored.sha256"
