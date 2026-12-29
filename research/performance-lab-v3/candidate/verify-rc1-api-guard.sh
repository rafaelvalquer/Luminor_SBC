#!/usr/bin/env bash
# Run inside the disposable Debian 13 rootfs, with isolated loopback and a fresh /tmp.
set -euo pipefail
umask 077
export PATH=/usr/lib/postgresql/17/bin:/usr/sbin:/usr/bin:/bin
export PGHOST=/tmp/rc1-pg/socket PGUSER=postgres PGDATABASE=rc1_contract
[[ $(ip -o link show | wc -l) == 1 && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
[[ -f /.luminor-profile-f-root && ! -e /tmp/rc1-pg ]]
install -d -m 0711 /tmp/rc1-pg
install -d -m 0755 -o postgres -g postgres "$PGHOST"
install -d -m 0700 -o postgres -g postgres /tmp/rc1-pg/db
runuser -u postgres -- initdb -D /tmp/rc1-pg/db --auth-local=trust --auth-host=reject --no-locale >/dev/null
runuser -u postgres -- pg_ctl -D /tmp/rc1-pg/db -o "-h '' -k $PGHOST" -l /tmp/rc1-pg/db/server.log -w start >/dev/null
api=
cleanup() {
    if [[ -n $api ]]; then kill -TERM "$api" 2>/dev/null || true; wait "$api" || true; fi
    runuser -u postgres -- pg_ctl -D /tmp/rc1-pg/db -m fast -w stop >/dev/null
}
trap cleanup EXIT
install -m 0600 -o postgres -g postgres /evidence/rc1-opensips.cfg /tmp/rc1-pg/db/lab-opensips.cfg
createdb "$PGDATABASE"
for migration in /repo/database/migrations/*.sql; do
    if grep -q '^-- +goose NO TRANSACTION' "$migration"; then set --; else set -- --single-transaction; fi
    awk '/^-- \+goose Down/ {exit} {print}' "$migration" | psql -Xq -v ON_ERROR_STOP=1 "$@" -f -
done
openssl rand -hex 24 > /tmp/rc1-pg/admin-password
/evidence/admin-bootstrap --username admin < /tmp/rc1-pg/admin-password >/dev/null
openssl rand -hex 32 > /tmp/rc1-pg/totp-key
printf 'host=%s dbname=%s user=postgres sslmode=disable\n' "$PGHOST" "$PGDATABASE" > /tmp/rc1-pg/db-url
psql -XAt -v ON_ERROR_STOP=1 > /tmp/rc1-pg/revision-ids <<'SQL'
WITH items(profile, config) AS (
    VALUES (convert_to('{}', 'UTF8'), pg_read_file('/tmp/rc1-pg/db/lab-opensips.cfg')),
           (convert_to('{}', 'UTF8'), '# ordinary signaling fixture')
), revisions AS (
    INSERT INTO luminor.configuration_revisions (description, profile, profile_sha256, opensips_config, opensips_sha256)
    SELECT 'RC.1 HTTP guard fixture', profile, encode(sha256(profile), 'hex'),
           config, encode(sha256(convert_to(config, 'UTF8')), 'hex') FROM items
    RETURNING id, opensips_config
), approved AS (
    INSERT INTO luminor.configuration_validations (revision_id, result)
    SELECT id, 'approved' FROM revisions RETURNING revision_id
)
SELECT id, position('rc1-g729-lab-v1' in opensips_config) > 0 FROM revisions ORDER BY id;
SQL
/evidence/management-api --db-url-file /tmp/rc1-pg/db-url --totp-key-file /tmp/rc1-pg/totp-key \
    --agent-socket /tmp/rc1-pg/unused-agent.sock > /tmp/rc1-pg/api.log 2>&1 &
api=$!
python3 -B - <<'PY'
import json
from pathlib import Path
import time
from urllib import error, request

base = "http://127.0.0.1:8080/api/v1"
data = Path("/tmp/rc1-pg")

def submit(route, payload, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    call = request.Request(base + route, data=json.dumps(payload).encode(), headers=headers)
    try:
        with request.urlopen(call, timeout=3) as response:
            return response.status, json.load(response)
    except error.HTTPError as response:
        with response:
            return response.code, json.load(response)

for _ in range(30):
    try:
        status, body = submit("/auth/login", {"username": "admin",
                                             "password": (data / "admin-password").read_text().strip()})
        break
    except error.URLError:
        time.sleep(.1)
else:
    raise SystemExit("management API did not start")
assert status == 200
token = body["access_token"]
ids = {marker: int(id_) for id_, marker in
       (line.split("|") for line in (data / "revision-ids").read_text().splitlines())}
for operation in ("publish", "rollback"):
    status, body = submit("/config/" + operation, {"revision_id": ids["t"], "restart_authorized": True,
                                                  "expected_active_deployment_id": 0}, token)
    assert (status, body.get("code")) == (409, "rc1_media_draft"), (status, body.get("code"))
    print(operation, status, body["code"])
status, body = submit("/config/publish", {"revision_id": ids["f"], "restart_authorized": True,
                                         "expected_active_deployment_id": 0}, token)
assert status == 202 and body["status"] == "pending", (status, body.get("status"))
print("ordinary_publish", status, body["status"])
PY
[[ $(psql -XAt -v ON_ERROR_STOP=1 -c 'SELECT count(*) FROM luminor.configuration_deployments') == 1 ]]
[[ $(psql -XAt -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM luminor.configuration_deployments d
    JOIN luminor.configuration_revisions r ON r.id=d.revision_id WHERE r.opensips_config LIKE '%rc1-g729-lab-v1%'") == 0 ]]
echo "deployment_rows=1 rc1_deployment_rows=0"
