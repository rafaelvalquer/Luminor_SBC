#!/usr/bin/env bash
# Start the disposable real API/collector fixture for the browser trace export regression.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ $EUID == 0 && -f /.dockerenv && $(ip -o link show | wc -l) == 1 ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
cd /proof
sha256sum --check --strict binaries.sha256
dpkg-deb -x luminor-sbc-opensips-modules_0.1.0-lab18.1_amd64.deb /
cp /usr/lib/luminor/sbc/opensips/modules/*.so /usr/lib/x86_64-linux-gnu/opensips/modules/
dpkg-deb -x luminor-sbc-rtpengine_0.1.0-lab18.1_amd64.deb /
ln -s /usr/lib/luminor/sbc/rtpengine/rtpengine /usr/local/bin/rtpengine

pg_ctlcluster 17 main start
runuser -u postgres -- createdb trace_export_live
runuser -u postgres -- /proof/goose -dir /src/database/migrations postgres \
    'host=/var/run/postgresql dbname=trace_export_live sslmode=disable' up
pg() { runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 -d trace_export_live "$@"; }
for role in trace_export_api trace_export_spool trace_export_collector; do
    useradd --system --no-create-home "$role"
done
usermod -aG opensips trace_export_spool
pg -q <<'SQL'
CREATE ROLE trace_export_api LOGIN;
CREATE ROLE trace_export_spool LOGIN;
CREATE ROLE trace_export_collector LOGIN;
GRANT USAGE ON SCHEMA luminor TO trace_export_api, trace_export_spool, trace_export_collector;
GRANT SELECT ON luminor.users,luminor.sessions,luminor.role_permissions,luminor.sip_trace,
    luminor.sip_trace_expired,luminor.cdr_milestone TO trace_export_api;
GRANT SELECT (trace_id,id,observed_us,leg,direction,attempt,method,cseq,status,diagnostic_transport,diagnostic_sip_bytes)
    ON luminor.sip_trace_message TO trace_export_api;
GRANT SELECT,INSERT ON luminor.cdr_event,luminor.commercial_session,luminor.cdr_milestone TO trace_export_spool;
GRANT UPDATE (observed_us,sip_response,producer_sequence) ON luminor.cdr_milestone TO trace_export_spool;
GRANT SELECT,INSERT,UPDATE (first_us,last_us,partial),DELETE ON luminor.sip_trace TO trace_export_collector;
SELECT 'GRANT UPDATE (capture_gap) ON luminor.sip_trace TO trace_export_collector'
WHERE EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'luminor.sip_trace'::regclass
              AND attname = 'capture_gap' AND NOT attisdropped) \gexec
GRANT SELECT,INSERT,UPDATE (expired_us),DELETE ON luminor.sip_trace_expired TO trace_export_collector;
GRANT SELECT,INSERT,UPDATE (leg,attempt) ON luminor.sip_trace_message TO trace_export_collector;
GRANT USAGE ON SEQUENCE luminor.sip_trace_message_id_seq TO trace_export_collector;
SQL

work=/run/luminor-ladder-export
install -d -m 0755 "$work"
install -d -m 0750 -o trace_export_spool -g opensips /run/luminor-ladder-e2e
install -d -m 0700 -o trace_export_spool -g trace_export_spool "$work/state" "$work/admission"
for role in trace_export_api trace_export_spool trace_export_collector; do
    install -d -m 0700 -o "$role" -g "$role" "$work/$role"
    printf 'host=/var/run/postgresql dbname=trace_export_live user=%s sslmode=disable\n' "$role" >"$work/$role/dsn"
    chown "$role:$role" "$work/$role/dsn"
done
openssl rand -hex 32 >"$work/trace_export_api/totp"
chown trace_export_api:trace_export_api "$work/trace_export_api/totp"
collector= spool= api=
cleanup() {
    for pid in "$api" "$spool" "$collector"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
trap 'exit 0' TERM INT
runuser -u trace_export_collector -- /proof/luminor-sip-trace-collector --node fixture-node \
    --sip-listeners 192.168.56.20:5060 --db-url-file "$work/trace_export_collector/dsn" >/proof/collector.log 2>&1 &
collector=$!
runuser -u trace_export_spool -- /proof/luminor-cdr-spool --node fixture-node --state-dir "$work/state" \
    --admission-socket "$work/admission/admission.sock" --evi-socket /run/luminor-ladder-e2e/evi.sock \
    --evi-uid "$(id -u opensips)" --evi-gid "$(id -g opensips)" \
    --db-url-file "$work/trace_export_spool/dsn" >/proof/spool.log 2>&1 &
spool=$!
for _ in {1..80}; do
    [[ -S /run/luminor-ladder-e2e/evi.sock ]] && ss -Hlun 'sport = :9060' | grep -q '127.0.0.1:9060' && break
    kill -0 "$collector" "$spool"
    sleep .2
done
[[ -S /run/luminor-ladder-e2e/evi.sock ]]
ss -Hlun 'sport = :9060' | grep -q '127.0.0.1:9060'
export LUMINOR_LADDER_PASSIVE=1 LUMINOR_LADDER_EXTERNAL_CDR=1
LUMINOR_LADDER_SCENARIO=failover bash /src/lab/verify-sip-ladder-native.sh >/proof/failover.log 2>&1
LUMINOR_LADDER_SCENARIO=reinvite bash /src/lab/verify-sip-ladder-native.sh >/proof/reinvite.log 2>&1
counts() { pg -qAt -c 'SELECT (SELECT count(*) FROM luminor.sip_trace),(SELECT count(*) FROM luminor.sip_trace_message),(SELECT count(*) FROM luminor.commercial_session),(SELECT count(*) FROM luminor.cdr_event)'; }
for _ in {1..100}; do
    result=$(counts)
    [[ $result == '2|30|2|12' ]] && break
    kill -0 "$collector" "$spool"
    sleep .2
done
counts | tee /proof/projections.txt | grep -Fx '2|30|2|12'
pg -qAt -c 'SELECT count(*) FROM luminor.sip_trace t JOIN luminor.commercial_session s ON (t.node,t.boot,t.id)=(s.node,s.boot,s.logical_call)' | grep -Fx 2
[[ $(pg -qAt -c 'SELECT count(*) FROM luminor.sip_trace_message GROUP BY trace_id ORDER BY count(*)') == $'13\n17' ]]

runuser -u trace_export_api -- /proof/luminor-management-api --db-url-file "$work/trace_export_api/dsn" \
    --totp-key-file "$work/trace_export_api/totp" >/proof/api.log 2>&1 &
api=$!
for _ in {1..100}; do
    ss -Hltn 'sport = :8080' | grep -q '127.0.0.1:8080' && break
    kill -0 "$api"
    sleep .2
done
ss -Hltn 'sport = :8080' | grep -q '127.0.0.1:8080'
# Only the synthetic operator session in this unnetworked container is used by the browser driver.
install -d -m 0700 /lab
python3 -B - <<'PY'
import hashlib
import secrets
import subprocess
from pathlib import Path

token = secrets.token_urlsafe(32)
digest = hashlib.sha256(token.encode()).hexdigest()
subprocess.run(["runuser", "-u", "postgres", "--", "psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-d", "trace_export_live"],
               input=f"""
INSERT INTO luminor.users(username,password_hash,role_name)
VALUES ('fixture-trace-export','$argon2id$fixture','operator');
INSERT INTO luminor.sessions(token_hash,user_id,expires_at)
SELECT decode('{digest}','hex'),id,now()+interval '20 minutes'
FROM luminor.users WHERE username='fixture-trace-export';
""", text=True, check=True)
Path("/lab/e2e-header").write_text(f"Authorization: Bearer {token}\n", encoding="ascii")
PY
printf 'TRACE EXPORT FIXTURE READY\n'
wait "$api"
