#!/usr/bin/env bash
# Restore an Alpha backup in a disposable PostgreSQL 17 cluster.
set -euo pipefail
umask 077

inside=0
if [[ ${1:-} == --inside ]]; then inside=1; shift; fi
if (( EUID != 0 || ( $# != 1 && $# != 5 ) )) ||
   [[ $# == 5 && $2 != --runtime && $2 != --runtime-totp ]]; then
    echo 'Usage: sudo bash lab/verify-alpha-restore.sh BACKUP [--runtime|--runtime-totp RELEASE CREDENTIALS PROOF_JSON]' >&2
    exit 2
fi
backup=$(realpath -e -- "$1")
test -f "$backup"

runtime=0 mfa=0
if [[ $# == 5 ]]; then
    runtime=1
    if [[ $2 == --runtime-totp ]]; then mfa=1; fi
    release=$(realpath -e -- "$3")
    credentials=$(realpath -e -- "$4")
    proof=$(realpath -e -- "$5")
    [[ -x $release/bin/luminor-management-api && -x $release/bin/luminor-node-agent &&
       -r $release/opensips/compile-trunks.py && -f $proof ]]
    [[ ! -L $4 && -d $credentials && $(stat -c '%u:%a' "$credentials") =~ ^0:(500|700)$ ]]
    for file in totp-key initial-admin-password; do
        [[ ! -L $credentials/$file && -f $credentials/$file &&
           $(stat -c '%u:%a' "$credentials/$file") =~ ^0:(400|600)$ ]]
    done
fi
if (( ! inside )); then
    if (( runtime )); then
        exec unshare --net --mount --propagation private -- "$BASH" "$0" --inside \
            "$backup" "$2" "$release" "$credentials" "$proof"
    fi
    exec unshare --net -- "$BASH" "$0" --inside "$backup"
fi
[[ $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) -eq 1 && -z $(ip route show default) && -z $(ip -6 route show default) ]]
if (( runtime )); then
    [[ $(readlink /proc/self/ns/mnt) != "$(readlink /proc/1/ns/mnt)" ]]
    mount --make-rprivate /
fi

pg=/usr/lib/postgresql/17/bin
work=$(mktemp -d /var/tmp/luminor-alpha-restore.XXXXXXXX)
data="$work/data"
starting=0 api= agent= compiler_mounted=0 runtime_mounted=0
compiler_path=/opt/luminor/sbc/lib/opensips
stop_postgres() {
    if (( starting )) && [[ -f $data/postmaster.pid ]]; then
        runuser -u postgres -- "$pg/pg_ctl" -D "$data" -m fast -w stop >/dev/null || return 1
    fi
    starting=0
}
cleanup() {
    local status=$?
    set +e
    for pid in "$api" "$agent"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; fi
    done
    rm -f -- "$work/enrolled.dump" || status=1
    if (( compiler_mounted )); then umount "$compiler_path" || status=1; fi
    if ! stop_postgres; then
        rm -f -- "$work/runtime/password" "$work/runtime/totp-key" "$work/runtime/db-url" "$work/runtime/mfa-client.json"
        echo "Could not stop the disposable PostgreSQL cluster in $work" >&2
        exit 1
    fi
    if (( runtime_mounted )); then
        rm -f -- "$work/runtime/password" "$work/runtime/totp-key" "$work/runtime/db-url" "$work/runtime/mfa-client.json"
        umount "$work/runtime" || status=1
    fi
    rm -rf -- "$work" || status=1
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
chmod 0711 "$work"
install -d -o postgres -g postgres -m 0700 "$work/socket"
socket="$work/socket"
if (( runtime )); then
    api_id=208000 agent_id=208001
    for id in "$api_id" "$agent_id"; do
        if getent passwd "$id" >/dev/null || getent group "$id" >/dev/null ||
           ps -eo uid=,gid= | awk -v id="$id" '$1==id || $2==id {found=1} END {exit !found}'; then
            echo "Restore runtime identity $id is already in use" >&2
            exit 1
        fi
    done
    mkdir "$work/runtime"
    mount -t tmpfs -o size=2m,mode=0711,nosuid,nodev,noexec tmpfs "$work/runtime"
    runtime_mounted=1
    socket="$work/runtime/pg"
    install -d -o postgres -g "$api_id" -m 0750 "$socket"
    install -d -o "$agent_id" -g "$agent_id" -m 0750 "$work/runtime/agent"
    install -o "$api_id" -g "$api_id" -m 0400 "$credentials/totp-key" "$work/runtime/totp-key"
    install -o root -g root -m 0600 "$credentials/initial-admin-password" "$work/runtime/password"
    db_password=$(openssl rand -hex 32)
    printf 'host=%s port=55432 dbname=luminor_alpha_restore user=luminor_alpha_api password=%s\n' \
        "$socket" "$db_password" > "$work/runtime/db-url"
    chown "$api_id:$api_id" "$work/runtime/db-url"
    chmod 0400 "$work/runtime/db-url"
fi

pg_run() {
    local command=$1
    shift
    runuser -u postgres -- env -i PATH=/usr/bin:/bin PGHOST="$socket" PGPORT=55432 \
        PGUSER=postgres "$pg/$command" "$@"
}
restore_database() {
    local archive=$1 pg_hba=
    install -d -o postgres -g postgres -m 0700 "$data"
    runuser -u postgres -- "$pg/initdb" -D "$data" -A peer --no-instructions >/dev/null
    if (( runtime )); then
        printf 'local luminor_alpha_restore luminor_alpha_api scram-sha-256\n' > "$work/pg_hba.conf"
        cat "$data/pg_hba.conf" >> "$work/pg_hba.conf"
        chmod 0644 "$work/pg_hba.conf"
        pg_hba=" -c hba_file=$work/pg_hba.conf"
    fi
    starting=1
    runuser -u postgres -- "$pg/pg_ctl" -D "$data" -l "$data/server.log" -w start \
        -o "-c listen_addresses='' -c unix_socket_directories=$socket -p 55432 -c shared_buffers=16MB$pg_hba" >/dev/null
    pg_run psql -X -v ON_ERROR_STOP=1 -d postgres -qAt -c 'CREATE ROLE luminor_alpha_api NOLOGIN'
    pg_run createdb -T template0 luminor_alpha_restore
    if ! pg_run pg_restore --exit-on-error --single-transaction --dbname=luminor_alpha_restore \
        <"$archive" 2>"$work/restore.log"; then
        echo 'Restore failed in the disposable cluster.' >&2
        return 1
    fi
}
restore_database "$backup"

pg_run psql -X -v ON_ERROR_STOP=1 -d luminor_alpha_restore -qAt <<'SQL'
DO $$
BEGIN
    IF current_setting('listen_addresses') <> ''
       OR NOT EXISTS (SELECT FROM public.goose_db_version WHERE is_applied AND version_id > 0)
       OR NOT EXISTS (SELECT FROM luminor.users WHERE role_name = 'admin' AND enabled)
       OR NOT EXISTS (SELECT FROM luminor.configuration_revisions)
       OR NOT has_table_privilege('luminor_alpha_api', 'luminor.configuration_revisions', 'SELECT')
       OR EXISTS (
           SELECT FROM luminor.configuration_revisions
           WHERE encode(sha256(profile), 'hex') <> profile_sha256
              OR encode(sha256(convert_to(opensips_config, 'UTF8')), 'hex') <> opensips_sha256
       ) THEN
        RAISE EXCEPTION 'Restored identity, grants or revision hashes did not match';
    END IF;
END
$$;
SELECT 'schema=' || max(version_id) FROM public.goose_db_version WHERE is_applied;
SELECT 'revisions_verified=' || count(*) FROM luminor.configuration_revisions;
SQL
start_api() {
    {
        printf "\\set restore_password '%s'\n" "$db_password"
        printf '%s\n' "SET password_encryption = 'scram-sha-256';" "ALTER ROLE luminor_alpha_api LOGIN PASSWORD :'restore_password';"
    } | pg_run psql -X -v ON_ERROR_STOP=1 -d postgres -qAt
    [[ -z $(ss -H -ltn '( sport = :8080 )') ]]
    "${api_run[@]}" "$release/bin/luminor-management-api" --agent-socket "$work/runtime/agent/agent.sock" \
        --db-url-file "$work/runtime/db-url" --totp-key-file "$work/runtime/totp-key" \
        --web-root "$release/web" > "$work/api.log" 2>&1 &
    api=$!
    local ready=0
    for _ in {1..50}; do
        kill -0 "$api" "$agent"
        if [[ -S $work/runtime/agent/agent.sock ]] && curl -fsS --max-time 1 -o /dev/null http://127.0.0.1:8080/; then
            ready=1
            break
        fi
        sleep .1
    done
    [[ $ready == 1 ]]
}
totp_state() {
    pg_run psql -X -v ON_ERROR_STOP=1 -d luminor_alpha_restore -qAt -v username="$totp_user" <<'SQL'
SELECT encode(sha256(t.sealed_secret), 'hex') || '|' || t.last_step::text
FROM luminor.user_totp t JOIN luminor.users u ON u.id = t.user_id
WHERE u.username = :'username' AND t.enabled_at IS NOT NULL;
SQL
}
if (( runtime )); then
    test -d "$compiler_path"
    mount --bind "$release/opensips" "$compiler_path"
    compiler_mounted=1
    mount -o remount,bind,ro "$compiler_path"
    ip link set lo up
    agent_run=(setpriv --no-new-privs --reuid "$agent_id" --regid "$agent_id" --clear-groups -- env -i PATH=/usr/bin:/bin)
    api_run=(setpriv --no-new-privs --reuid "$api_id" --regid "$api_id" --groups "$agent_id" -- env -i PATH=/usr/bin:/bin)
    "${api_run[@]}" test -r "$work/runtime/totp-key"
    "${agent_run[@]}" test ! -r "$work/runtime/totp-key"
    "${agent_run[@]}" test ! -r "$work/runtime/db-url"
    "${agent_run[@]}" test ! -x "$socket"
    "${agent_run[@]}" "$release/bin/luminor-node-agent" --socket "$work/runtime/agent/agent.sock" > "$work/agent.log" 2>&1 &
    agent=$!
    start_api
    echo 'PASS: distinct runtime users and API-only database and TOTP credentials'
    verify_script="$(dirname -- "$0")/verify-alpha-restore-runtime.py"
    python3 -B "$verify_script" "$work/runtime/password" "$proof"
    if (( mfa )); then
        client="$work/runtime/mfa-client.json"
        python3 -B "$verify_script" --enroll-totp "$work/runtime/password" "$client"
        totp_user=$(python3 -B -c 'import json, sys; print(json.load(open(sys.argv[1]))["username"])' "$client")
        enrolled=$(totp_state)
        [[ $enrolled =~ ^[0-9a-f]{64}\|[0-9]+$ ]]
        kill -TERM "$api"
        wait "$api"
        api=
        pg_run pg_dump --format=custom --dbname=luminor_alpha_restore > "$work/enrolled.dump"
        first_pid=$(head -n 1 "$data/postmaster.pid")
        stop_postgres
        data="$work/data-enrolled"
        restore_database "$work/enrolled.dump"
        rm -f -- "$work/enrolled.dump"
        [[ $(head -n 1 "$data/postmaster.pid") != "$first_pid" ]]
        [[ $(totp_state) == "$enrolled" ]]
        echo 'PASS: restored encrypted TOTP record and consumed counter in a new PostgreSQL instance'
        start_api
        python3 -B "$verify_script" --verify-totp "$client"
        python3 -B "$verify_script" "$work/runtime/password" "$proof"
    fi
    unset db_password
fi
sha256sum -- "$backup" | awk '{print "archive_sha256=" $1}'
echo 'PASS: restored administrator, API grants and configuration hashes'
