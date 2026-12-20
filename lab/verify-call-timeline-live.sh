#!/bin/bash
# Run in the disposable Debian 13 fixture with /src read-only and /proof writable.
set -Eeuo pipefail
umask 077
cd /proof
sha256sum --check binaries.sha256
[[ $EUID == 0 && -e /.dockerenv && $(ip -o link show | wc -l) == 1 ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
ip -o link show
work=/run/luminor-timeline
install -d -m 0755 "$work"
quality=${LUMINOR_CALL_TIMELINE_REPLAY_QUALITY:-0}
provenance=${LUMINOR_CALL_TIMELINE_ROUTING_PROVENANCE:-0}
if [[ $provenance == 1 ]]; then [[ $quality == 0 ]]; fi
expected='7|2|0'
if [[ $quality == 1 ]]; then
    (cd /proof/capture; sha256sum --check --strict input.sha256)
    python3 -B /src/lab/call_quality_replay_fixture.py prepare /proof
    install -m 0640 /proof/capture/journal "$work/journal"
    expected='14|4|4'
else
    dpkg-deb -x /proof/luminor-sbc-opensips-modules_0.1.0-lab18.1_amd64.deb /
    cp /usr/lib/luminor/sbc/opensips/modules/*.so /usr/lib/x86_64-linux-gnu/opensips/modules/
    dpkg-deb -x /proof/luminor-sbc-rtpengine_0.1.0-lab18.1_amd64.deb /
    ln -s /usr/lib/luminor/sbc/rtpengine/rtpengine /usr/local/bin/rtpengine
    if [[ $provenance == 1 ]]; then
        LUMINOR_LADDER_JOURNAL_COPY_DIR="$work" LUMINOR_LADDER_ROUTING_PROVENANCE=1 \
            LUMINOR_LADDER_SCENARIO=failover bash /src/lab/verify-sip-ladder-native.sh 2>&1 | tee /proof/wire.log
        grep -Eq '^routing_provenance=r2 attempts=2 profile_sha256=[0-9a-f]{64}$' /proof/wire.log
        cp "$work/profile.sha256" /proof/
    else
        LUMINOR_LADDER_JOURNAL_COPY_DIR="$work" LUMINOR_LADDER_DECLARED_PROFILE=1 \
            LUMINOR_LADDER_SCENARIO=failover bash /src/lab/verify-sip-ladder-native.sh 2>&1 | tee /proof/wire.log
        grep -Fxq 'observability=standard routing_attempts=2' /proof/wire.log
    fi
fi
chown opensips:opensips "$work/journal" "$work/routing"
chmod 0640 "$work/journal" "$work/routing"
cp "$work/journal" "$work/routing" /proof/
pg_ctlcluster 17 main start
runuser -u postgres -- createdb timeline
runuser -u postgres -- /proof/goose -dir /src/database/migrations postgres 'host=/var/run/postgresql dbname=timeline sslmode=disable' up
for role in timeline_api timeline_spool; do useradd --system --no-create-home "$role"; done
pg() { runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 -d timeline "$@"; }
pg -q <<'SQL'
CREATE ROLE timeline_api LOGIN;
CREATE ROLE timeline_spool LOGIN;
GRANT USAGE ON SCHEMA luminor TO timeline_api, timeline_spool;
GRANT SELECT ON luminor.users,luminor.sessions,luminor.role_permissions,luminor.cdr_milestone,luminor.sip_trace,luminor.call_routing_attempt TO timeline_api;
GRANT SELECT ON luminor.call_media_attempt TO timeline_api;
GRANT SELECT,INSERT ON luminor.call_media_attempt TO timeline_spool;
GRANT SELECT (node,boot,logical_call) ON luminor.commercial_session TO timeline_api;
GRANT SELECT,INSERT ON luminor.cdr_event,luminor.commercial_session,luminor.cdr_milestone,luminor.call_routing_attempt TO timeline_spool;
GRANT UPDATE (observed_us,sip_response,producer_sequence) ON luminor.cdr_milestone TO timeline_spool;
SQL
chmod 0755 "$work"
install -d -m 0750 -o opensips -g opensips "$work/journals"
mv "$work/journal" "$work/routing" "$work/journals/"
install -d -m 0700 -o timeline_spool -g timeline_spool "$work/socket" "$work/evi-socket" "$work/state" "$work/routing-state"
install -d -m 0700 -o timeline_api -g timeline_api "$work/api-config"
printf 'host=/var/run/postgresql dbname=timeline user=timeline_spool sslmode=disable\n' >"$work/spool-dsn"
printf 'host=/var/run/postgresql dbname=timeline user=timeline_api sslmode=disable\n' >"$work/api-config/dsn"
openssl rand -hex 32 >"$work/api-config/totp"
chown timeline_spool:timeline_spool "$work/spool-dsn"
chown timeline_api:timeline_api "$work/api-config/dsn" "$work/api-config/totp"
usermod -aG opensips timeline_spool
runuser -u timeline_spool -- /proof/luminor-cdr-spool --node fixture-node --state-dir "$work/state" \
    --admission-socket "$work/socket/admission.sock" --evi-socket "$work/evi-socket/evi.sock" \
    --evi-uid "$(id -u opensips)" --evi-gid "$(id -g opensips)" --db-url-file "$work/spool-dsn" \
    --evi-journal "$work/journals/journal" --routing-journal "$work/journals/routing" --routing-state-dir "$work/routing-state" \
    > /proof/spool.log 2>&1 &
spool=$!
ready() { pg -qAt -c 'select (select count(*) from luminor.cdr_event),(select count(*) from luminor.call_routing_attempt),(select count(*) from luminor.call_media_attempt)'; }
for _ in {1..60}; do
    [[ $(ready) == "$expected" ]] && break
    kill -0 "$spool"
    sleep .2
done
ready | tee /proof/projections.txt | grep -Fx "$expected"
if [[ $quality != 1 ]]; then
    pg -qAt -c "select json_build_object('node',node,'boot',boot,'logical_call',logical_call) from luminor.commercial_session" >"$work/identity.json"
fi
cp "$work/identity.json" /proof/
runuser -u timeline_api -- /proof/luminor-management-api --db-url-file "$work/api-config/dsn" \
    --totp-key-file "$work/api-config/totp" > /proof/api.log 2>&1 &
api=$!
for _ in {1..60}; do
    if ss -Hltn 'sport = :8080' | grep -q '127.0.0.1:8080'; then break; fi
    kill -0 "$api"
    sleep .2
done
ss -Hltn 'sport = :8080' | grep -q '127.0.0.1:8080'
python3 -B /src/lab/call_timeline_browser_fixture.py init | tee /proof/api-controls.log
if [[ $quality == 1 ]]; then
    python3 -B /src/lab/call_quality_replay_fixture.py api /proof | tee -a /proof/api-controls.log
fi
printf 'TIMELINE FIXTURE READY\n'
wait "$api"
