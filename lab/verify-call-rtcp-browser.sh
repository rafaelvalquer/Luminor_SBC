#!/usr/bin/env bash
# Offline Chromium bridge. Mount /src and /captures read-only and test binaries in /proof.
set -Eeuo pipefail
umask 077
[[ $EUID == 0 && -e /.dockerenv && $(ip -o link show | wc -l) == 1 ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
bin=/usr/lib/postgresql/17/bin
install -d -m 0700 -o postgres -g postgres /tmp/rtcp-pg /tmp/rtcp-socket /tmp/rtcp-config
for name in api.test goose luminor-management-api; do install -m 0755 "/proof/$name" "/tmp/$name"; done
runuser -u postgres -- "$bin/initdb" -D /tmp/rtcp-pg -A trust --no-instructions >/proof/initdb.log
runuser -u postgres -- "$bin/pg_ctl" -D /tmp/rtcp-pg -l /tmp/rtcp-pg/server.log \
    -o '-k /tmp/rtcp-socket -c listen_addresses= -c fsync=on -c cluster_name=luminor-rtcp-api-proof' -w start
api=
cleanup() {
    if [[ -n $api ]]; then kill -TERM "$api" 2>/dev/null || true; wait "$api" || true; fi
    runuser -u postgres -- "$bin/pg_ctl" -D /tmp/rtcp-pg -m fast -w stop
}
trap cleanup EXIT
runuser -u postgres -- "$bin/createdb" -h /tmp/rtcp-socket timeline
dsn='host=/tmp/rtcp-socket dbname=timeline user=postgres sslmode=disable'
pg() { "$bin/psql" "$dsn" -Xq -v ON_ERROR_STOP=1 "$@"; }
pg -c 'CREATE ROLE luminor_alpha_api LOGIN'
/tmp/goose -dir /src/database/migrations postgres "$dsn" up >/proof/migrations.log 2>&1
pg <<'SQL'
GRANT USAGE ON SCHEMA luminor TO luminor_alpha_api;
GRANT SELECT ON luminor.users,luminor.sessions,luminor.role_permissions,luminor.sip_trace,luminor.cdr_milestone,luminor.call_media_attempt TO luminor_alpha_api;
GRANT SELECT (node,boot,logical_call) ON luminor.commercial_session TO luminor_alpha_api;
SQL
runuser -u postgres -- env LUMINOR_LAB_RTCP_HISTORY_DSN="$dsn" LUMINOR_RTCP_HEP_ATTEMPT_DIR=/captures \
    /tmp/api.test -test.v -test.run '^TestPostgresRTCPHistoryReplay$' >/proof/database-replay.log
python3 -B /src/lab/call_rtcp_console_fixture.py prepare
printf '%s\n' 'host=/tmp/rtcp-socket dbname=timeline user=luminor_alpha_api sslmode=disable' >/tmp/rtcp-config/dsn
openssl rand -hex 32 >/tmp/rtcp-config/totp
chown postgres:postgres /tmp/rtcp-config/dsn /tmp/rtcp-config/totp
runuser -u postgres -- /tmp/luminor-management-api --db-url-file /tmp/rtcp-config/dsn --totp-key-file /tmp/rtcp-config/totp \
    >/proof/api.log 2>&1 &
api=$!
for _ in {1..60}; do
    if ss -Hltn 'sport = :8080' | grep -q '127.0.0.1:8080'; then break; fi
    kill -0 "$api"
    sleep .2
done
ss -Hltn 'sport = :8080' | grep -q '127.0.0.1:8080'
echo 'RTCP BROWSER FIXTURE READY'
wait "$api"
