#!/bin/sh
# Execute como root em contêiner Debian 13 descartável com rede Docker desativada.
set -eu
umask 077
repo=$1
bin=$2
ctl=$repo/docs/development/cli-v2/artifacts/luminorctl-linux-amd64
test -f /.dockerenv
test "$(id -u)" = 0
test "$(ip -o link show | wc -l)" = 1
test -z "$(ip route show default)"
work=$(mktemp -d)
export PATH="/usr/lib/postgresql/17/bin:$PATH"
cleanup() {
    for pid in "${api-}" "${agent-}"; do
        test -z "$pid" || kill -TERM "$pid" 2>/dev/null || :
    done
    runuser -u postgres -- pg_ctl -D "$work/db" -m fast -w stop >/dev/null 2>&1 || :
    rm -rf -- "$work"
}
trap cleanup EXIT
chmod 0711 "$work"
install -d -m 0700 -o postgres -g postgres "$work/db"
runuser -u postgres -- initdb -D "$work/db" --auth-host=trust --auth-local=peer >/dev/null
runuser -u postgres -- pg_ctl -D "$work/db" -o "-h 127.0.0.1 -k $work/db" -l "$work/db/postgres.log" -w start >/dev/null
export PGHOST=127.0.0.1 PGUSER=postgres PGDATABASE=luminor_cli
createdb "$PGDATABASE"
for migration in "$repo"/database/migrations/*.sql; do
    if grep -q '^-- +goose NO TRANSACTION' "$migration"; then
        awk '/^-- \+goose Down/ {exit} {print}' "$migration" | psql -Xq -v ON_ERROR_STOP=1 -f -
    else
        awk '/^-- \+goose Down/ {exit} {print}' "$migration" | psql -1 -Xq -v ON_ERROR_STOP=1 -f -
    fi
done
password=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
printf '%s\n' "$password" | "$bin/luminor-admin-bootstrap" --username admin
psql -Xq -v ON_ERROR_STOP=1 -c "INSERT INTO luminor.users (username,password_hash,role_name) SELECT 'fixture-operator',password_hash,'operator' FROM luminor.users WHERE username='admin'"
printf 'postgresql://postgres@127.0.0.1/luminor_cli?sslmode=disable\n' >"$work/db-url"
od -An -N32 -tx1 /dev/urandom | tr -d ' \n' >"$work/totp-key"
printf '%s\n' "$password" >"$work/password"
unset password
install -d /opt/luminor/sbc/lib /run/luminor-sbc-agent
cp -r "$repo/engines/opensips" /opt/luminor/sbc/lib/opensips
install -D -m 0755 "$repo/installer/opensips-runtime.sh" /usr/lib/luminor/sbc/opensips-runtime.sh
# Este ensaio valida o compilador com módulos Debian da imagem. A combinação
# de módulos Luminor homologados depende do empacotamento da versão.
export LUMINOR_PATCHED_MODULE_DIR=/usr/lib/x86_64-linux-gnu/opensips/modules
export LUMINOR_MODULES_MANIFEST=$work/stock.sha256
(cd "$LUMINOR_PATCHED_MODULE_DIR" && sha256sum tm.so rtp_relay.so b2b_logic.so >"$LUMINOR_MODULES_MANIFEST")
"$bin/luminor-node-agent" >"$work/agent.log" 2>&1 &
agent=$!
"$bin/luminor-management-api" --db-url-file "$work/db-url" --totp-key-file "$work/totp-key" >"$work/api.log" 2>&1 &
api=$!

python3 - "$ctl" "$work" <<'PY'
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

ctl, work = sys.argv[1], Path(sys.argv[2])
endpoint = "http://127.0.0.1:8080/api/v1/"
def post(path, payload, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(endpoint + path, json.dumps(payload).encode(), headers)
    with urllib.request.urlopen(request, timeout=4) as response:
        return json.load(response) if response.status != 204 else None

for _ in range(40):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8080/", timeout=0.5):
            break
    except urllib.error.HTTPError:
        break
    except OSError:
        time.sleep(0.1)

def login(username):
    token = post("auth/login", {"username": username, "password": (work / "password").read_text().strip()})["access_token"]
    token_file = work / username
    token_file.write_text(token + "\n")
    return token, str(token_file)

admin, admin_token = login("admin")
time.sleep(1)
_, operator_token = login("fixture-operator")

def cli(area, name, token_file, *args, expected=0):
    run = subprocess.run([ctl, "--json", area, name, "--token-file", token_file, *args],
                         text=True, capture_output=True, timeout=10)
    assert run.returncode == expected, (area, name, run.returncode, run.stderr)
    return json.loads(run.stdout) if run.stdout else None

profile = json.loads(Path("/opt/luminor/sbc/lib/opensips/templates/p1-trunks.example.json").read_text())
revision = str(post("config/drafts", {"description": "verificação CLI", "profile": profile}, admin)["id"])
versions = cli("config", "versions", operator_token)
assert versions[0]["id"] == int(revision)
trunks = cli("sip", "trunks", operator_token, "--revision", revision)
assert len(trunks["trunks"]) == 3 and trunks["trunks"][0]["availability"] is None
test = cli("routing", "test", operator_token, "--revision", revision, "--inbound", "pbx", "--destination", "7000")
assert test["decision"]["selected"]["outbound"] == "operator_a"
assert cli("config", "deployment", operator_token, "--current") == {"active": None, "latest": None}

cli("config", "apply", operator_token, revision, expected=1)
cli("config", "validate", operator_token, revision, expected=1)
invalid = work / "invalid"
invalid.write_text("synthetic-invalid-session\n")
cli("config", "versions", str(invalid), expected=1)
approved = cli("config", "validate", admin_token, revision)
assert approved["result"] == "approved"
cli("config", "apply", admin_token, "--expected-active", "20", revision, expected=1)
queued = cli("config", "apply", admin_token, "--expected-active", "0", "--restart", revision)
assert queued["status"] == "pending" and queued["restart_authorized"]
assert cli("config", "deployment", admin_token, str(queued["id"]))["status"] == "pending"
assert cli("config", "deployment", admin_token, "--current")["active"] is None
post("auth/logout", {}, admin)
cli("config", "versions", admin_token, expected=1)
print("PASS API, Node Agent, PostgreSQL, compilador OpenSIPS, autenticação, RBAC, trunks, simulação e fila sem executor")
PY
