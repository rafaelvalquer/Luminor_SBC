#!/bin/sh
# Execute como root em contêiner Debian 13 descartável com rede Docker desativada.
set -eu
umask 077
repo=$1
bin=$2
ctl=$repo/docs/development/cli-v2/artifacts/luminorctl-linux-amd64
mode=${3-}
case "$mode" in
    "") test -f /.dockerenv ;;
    --executor)
        test "$(systemd-detect-virt --vm)" = qemu
        test "$(cat /proc/1/comm)" = systemd
        test "$(cat /etc/luminor-cli-vm-fixture)" = luminor-cli-v2
        ;;
    *) exit 2 ;;
esac
test "$(id -u)" = 0
test "$(ip -o link show | wc -l)" = 1
ip -o link show dev lo >/dev/null
test -z "$(ip -4 route show default)"
test -z "$(ip -6 route show default)"
work=$(mktemp -d)
export PATH="/usr/lib/postgresql/17/bin:$PATH"
cleanup() {
    if [ -n "${ladder_fixture-}" ]; then
        systemctl stop luminor-sbc-sip-trace.service || :
    fi
    if [ -n "${spool_fixture-}" ]; then
        systemctl stop luminor-sbc-cdr-spool.service || :
    fi
    for pid in "${api-}" "${agent-}"; do
        test -z "$pid" || kill -TERM "$pid" 2>/dev/null || :
    done
    runuser -u postgres -- pg_ctl -D "$work/db" -m fast -w stop >/dev/null 2>&1 || :
    rm -rf -- "$work"
}
trap cleanup EXIT
chmod 0711 "$work"
install -m 0755 "$ctl" "$work/luminorctl-peer-fixture"
install -d -m 0700 -o postgres -g postgres "$work/db"
runuser -u postgres -- initdb -D "$work/db" --auth-host=trust --auth-local=peer >/dev/null
install -d -m 2775 -o postgres -g postgres /var/run/postgresql
runuser -u postgres -- pg_ctl -D "$work/db" -o "-h 127.0.0.1 -k /var/run/postgresql" -l "$work/db/postgres.log" -w start >/dev/null
export PGHOST=127.0.0.1 PGUSER=postgres PGDATABASE=luminor_cli
createdb "$PGDATABASE"
psql -Xq -v ON_ERROR_STOP=1 -c 'CREATE ROLE root LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE'
for migration in "$repo"/database/migrations/*.sql; do
    if grep -q '^-- +goose NO TRANSACTION' "$migration"; then
        awk '/^-- \+goose Down/ {exit} {print}' "$migration" | psql -Xq -v ON_ERROR_STOP=1 -f -
    else
        awk '/^-- \+goose Down/ {exit} {print}' "$migration" | psql -1 -Xq -v ON_ERROR_STOP=1 -f -
    fi
done
if [ "$mode" = --executor ] && [ -f /etc/luminor-cli-vm-ladder ]; then
    printf 'host=/var/run/postgresql dbname=luminor_cli user=root sslmode=disable\n' >"$work/ladder-dsn"
    psql -Xq -v ON_ERROR_STOP=1 <<'SQL'
GRANT USAGE ON SCHEMA luminor TO root;
GRANT SELECT, INSERT, UPDATE (first_us, last_us, partial), DELETE ON luminor.sip_trace TO root;
GRANT SELECT, INSERT, UPDATE (expired_us), DELETE ON luminor.sip_trace_expired TO root;
GRANT SELECT, INSERT ON luminor.sip_trace_message TO root;
GRANT USAGE ON SEQUENCE luminor.sip_trace_message_id_seq TO root;
SQL
    systemd-run --quiet --unit=luminor-sbc-sip-trace --property=Type=exec "$bin/luminor-sip-trace-collector" \
        --node fixture-ladder --sip-listeners 192.0.2.20:5060 --listen 127.0.0.1:9060 --queue 1 --db-url-file "$work/ladder-dsn"
    ladder_fixture=1
fi
password=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
printf '%s\n' "$password" | "$bin/luminor-admin-bootstrap" --username admin
psql -Xq -v ON_ERROR_STOP=1 -c "INSERT INTO luminor.users (username,password_hash,role_name) SELECT 'fixture-operator',password_hash,'operator' FROM luminor.users WHERE username='admin'"
if [ "$mode" = --executor ]; then
    psql -Xq -v ON_ERROR_STOP=1 -c "INSERT INTO luminor.users (username,password_hash,role_name) SELECT 'fixture-viewer',password_hash,'viewer' FROM luminor.users WHERE username='admin'"
fi
printf 'postgresql://postgres@127.0.0.1/luminor_cli?sslmode=disable\n' >"$work/db-url"
od -An -N32 -tx1 /dev/urandom | tr -d ' \n' >"$work/totp-key"
printf '%s\n' "$password" >"$work/password"
unset password
install -d /opt/luminor/sbc/lib /run/luminor-sbc-agent
cp -r "$repo/engines/opensips" /opt/luminor/sbc/lib/opensips
install -D -m 0755 "$repo/installer/opensips-runtime.sh" /usr/lib/luminor/sbc/opensips-runtime.sh
proof_modules=/opt/luminor-cli-vm/engine-proof/usr/lib/luminor/sbc/opensips/modules
if [ "$mode" = --executor ] && [ -f /etc/luminor-cli-vm-security-wire ] && [ -d "$proof_modules" ]; then
    export LUMINOR_PATCHED_MODULE_DIR=$proof_modules
    export LUMINOR_MODULES_MANIFEST=$proof_modules/module-sha256.txt
    (cd "$proof_modules" && sha256sum --check --strict module-sha256.txt)
    printf 'CLI_SIP_POLICY_MODULES=lab26\n'
else
    export LUMINOR_PATCHED_MODULE_DIR=/usr/lib/x86_64-linux-gnu/opensips/modules
    export LUMINOR_MODULES_MANIFEST=$work/stock.sha256
    (cd "$LUMINOR_PATCHED_MODULE_DIR" && sha256sum tm.so rtp_relay.so b2b_logic.so >"$LUMINOR_MODULES_MANIFEST")
fi
if [ "$mode" = --executor ]; then
    install -d -m 0700 "$work/agent-health"
    export LUMINOR_SBC_HEALTH_STATE_DIR="$work/agent-health"
fi
"$bin/luminor-node-agent" >"$work/agent.log" 2>&1 &
agent=$!
if [ "$mode" = --executor ] && [ -f /etc/luminor-cli-vm-cdr ]; then
    install -d -m 0700 "$work/cdr-admission" "$work/cdr-state" "$work/cdr-metrics"
    printf 'host=/var/run/postgresql dbname=luminor_cli user=root sslmode=disable\n' >"$work/cdr-dsn"
    export LUMINOR_SBC_CDR_METRICS_SOCKET="$work/cdr-metrics/metrics.sock"
    systemd-run --quiet --unit=luminor-sbc-cdr-spool --property=Type=exec "$bin/luminor-cdr-spool" \
        --node cli-fixture --state-dir "$work/cdr-state" --admission-socket "$work/cdr-admission/events.sock" \
        --metrics-socket "$LUMINOR_SBC_CDR_METRICS_SOCKET" --max-events 1 --db-url-file "$work/cdr-dsn"
    spool_fixture=1
    printf 'luminor-cdr-metrics-' >"$work/cdr_metrics_token"
    od -An -N32 -tx1 /dev/urandom | tr -d ' \n' >>"$work/cdr_metrics_token"
    export CREDENTIALS_DIRECTORY="$work"
fi
"$bin/luminor-management-api" --db-url-file "$work/db-url" --totp-key-file "$work/totp-key" >"$work/api.log" 2>&1 &
api=$!

if [ "$mode" = --executor ]; then
    cp "$work/db-url" "$work/postgres-dsn"
    install -D -m 0644 "$repo/engines/opensips/templates/p0.cfg" /etc/luminor/sbc/opensips.cfg
    cat >/run/luminor-cli-opensips.env <<CONFIG
LUMINOR_PATCHED_MODULE_DIR=$LUMINOR_PATCHED_MODULE_DIR
LUMINOR_MODULES_MANIFEST=$LUMINOR_MODULES_MANIFEST
CONFIG
    cat >/run/systemd/system/luminor-sbc-signaling.service.d/call.conf <<'UNIT'
[Service]
EnvironmentFile=/run/luminor-cli-opensips.env
ExecStart=
ExecStartPre=/usr/lib/luminor/sbc/opensips-runtime.sh --prepare /etc/luminor/sbc/opensips.cfg /run/luminor-cli-active.cfg
ExecStart=/usr/sbin/opensips -F -P /run/luminor-cli-opensips.pid -f /run/luminor-cli-active.cfg
UNIT
    systemctl daemon-reload
    systemctl restart luminor-sbc-signaling.service
fi
python3 -E - "$ctl" "$work" "$bin" "$mode" "$repo" <<'PY'
import hashlib
import json
import os
import socket
import ssl
from pathlib import Path
import subprocess
import tarfile
import sys
import time
import urllib.error
import urllib.request

ctl, work, binaries, mode = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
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

def observe_api_http():
    run = subprocess.run([ctl, "--json", "doctor"], text=True, capture_output=True, timeout=12)
    assert run.returncode in (0, 1), run.stderr
    return next(row for row in json.loads(run.stdout)["checks"] if row["id"] == "management-api-http")

http_check = observe_api_http()
assert http_check["result"] == "PASS" and http_check["evidence"] == 401, http_check
print("PASS 10.2 HTTP: Management API real recusou a consulta sem credencial", flush=True)

admin, admin_token = login("admin")
time.sleep(1)
_, operator_token = login("fixture-operator")

def roles_from_cli(token_file=None):
    args = [ctl, "--json", "security", "status"]
    if token_file:
        args.extend(["--roles-token-file", str(token_file)])
    result = subprocess.run(args, text=True, capture_output=True, timeout=12)
    assert result.returncode in (0, 1)
    assert admin not in result.stdout and admin not in result.stderr
    document = json.loads(result.stdout)
    assert "known_port_listeners" in document
    observed = document.get("administrative_policy")
    if observed and observed["state"] != "observed":
        assert result.returncode == 1
    return observed

assert roles_from_cli() is None
roles = roles_from_cli(admin_token)
assert roles["state"] == "observed" and roles["other_role_count"] == 0
role_permissions = {role["name"]: set(role["permissions"]) for role in roles["roles"]}
assert set(role_permissions) == {"admin", "operator", "viewer"}
assert {"users:manage", "config:deploy"} <= role_permissions["admin"]
assert "users:manage" not in role_permissions["operator"] and "config:read" in role_permissions["operator"]
assert all(role["other_permission_count"] == 0 for role in roles["roles"])
assert roles_from_cli(operator_token) == {"state": "forbidden"}
invalid_roles = work / "invalid-roles"
invalid_roles.write_text("synthetic-invalid-session\n")
assert roles_from_cli(invalid_roles) == {"state": "unauthorized"}
print("PASS 16 política administrativa: catálogo protegido por users:manage e recusas 401 e 403", flush=True)

legacy = Path("/opt/luminor-cli-vm/luminorctl-legacy")

def cli(area, name, token_file, *args, expected=0, http_code=None, program=ctl):
    run = subprocess.run([program, "--json", area, name, "--token-file", token_file, *args],
                         text=True, capture_output=True, timeout=10)
    assert run.returncode == expected, (area, name, run.returncode, run.stderr)
    if http_code is not None:
        assert not run.stdout and f"HTTP {http_code}" in run.stderr, (area, name, run.stdout, run.stderr)
    return json.loads(run.stdout) if run.stdout else None

profile = json.loads(Path("/opt/luminor/sbc/lib/opensips/templates/p1-trunks.example.json").read_text())
revision = str(post("config/drafts", {"description": "verificação CLI", "profile": profile}, admin)["id"])
versions = cli("config", "versions", operator_token)
assert versions[0]["id"] == int(revision)
if mode == "--executor" and legacy.is_file():
    assert cli("config", "versions", operator_token, program=legacy) == versions
trunks = cli("sip", "trunks", operator_token, "--revision", revision)
assert len(trunks["trunks"]) == 3 and trunks["trunks"][0]["availability"] is None
test = cli("routing", "test", operator_token, "--revision", revision, "--inbound", "pbx", "--destination", "7000")
assert test["decision"]["selected"]["outbound"] == "operator_a"
assert cli("config", "deployment", operator_token, "--current") == {"active": None, "latest": None}

preview_profile = json.loads(json.dumps(profile))
preview_profile["header_rules"] = [
    {"name": "preview-request", "priority": 10, "direction": "outbound", "message": "request", "method": "INVITE",
     "inbound": "pbx", "prefix": "70", "header": "X-Preview-Request", "operation": "add", "value": "checked", "enabled": True},
    {"name": "preview-response", "priority": 10, "direction": "inbound", "message": "response", "method": "INVITE",
     "inbound": "pbx", "prefix": "70", "header": "X-Preview-Response", "operation": "add", "value": "checked",
     "status_codes": [200], "enabled": True},
]
preview_revision = str(post("config/drafts", {"description": "prévia de cabeçalhos", "profile": preview_profile}, admin)["id"])
headers = ("From: <sip:6000@pbx.test>;tag=fixture\r\n"
           "Call-ID: fixture-preview\r\nCSeq: 1 INVITE\r\nContent-Length: 0\r\n\r\n")
invite = "INVITE sip:7000@sbc.test SIP/2.0\r\nTo: <sip:7000@sbc.test>\r\n" + headers
answer = "SIP/2.0 200 OK\r\nTo: <sip:7000@sbc.test>;tag=answer\r\n" + headers
invite_path, answer_path = work / "invite.sip", work / "answer.sip"
invite_path.write_bytes(invite.encode())
answer_path.write_bytes(answer.encode())
header_args = ("--revision", preview_revision, "--inbound", "pbx")
preview = cli("routing", "test", operator_token, *header_args, "--message-file", str(invite_path),
              "--at", "2026-12-14T21:00:00-03:00")
assert preview["revision_id"] == int(preview_revision)
assert preview["decision"]["original"] == invite and preview["decision"]["added"][0]["header"] == "x-preview-request"
assert "x-preview-request: checked" in preview["decision"]["result"]
decision = cli("routing", "test", operator_token, *header_args, "--message-file", str(answer_path),
               "--destination", "7000", "--source", "6000", "--call-id", "fixture-preview")["decision"]
assert decision["original"] == answer and decision["added"][0]["header"] == "x-preview-response"
assert decision["profile_sha256"] == preview["decision"]["profile_sha256"]
assert decision["artifact_sha256"] == preview["decision"]["artifact_sha256"]
cli("routing", "test", operator_token, *header_args, "--message-file", str(answer_path), expected=1, http_code=422)
cli("routing", "test", operator_token, *header_args, "--message-file", str(invite_path), "--source", "6000", expected=2)

v2_profile = json.loads(json.dumps(profile))
v2_profile.pop("routes")
pbx, = (trunk for trunk in v2_profile["trunks"] if trunk["id"] == "pbx")
pbx["caller_id"] = {"allowed": ["6000", "6100"]}
v2_profile["media_profiles"] = {"plain": {"caller": "rtp", "callee": "rtp"}}
v2_profile["routing_v2"] = {"routes": [{
    "id": "preview-v2-regression", "name": "Simulação numérica V2", "description": "", "enabled": True,
    "priority": 10, "period": {}, "direction": "outbound", "inbound": "pbx",
    "target": {"trunk": "operator_b"}, "media_profile": "plain",
    "a": {"filter": {"source": "original", "kind": "exact", "value": "6000"},
          "manipulation": {"source": "original", "kind": "replace", "value": "6100"}},
    "b": {"filter": {"source": "original", "kind": "exact", "value": "7000"},
          "manipulation": {"source": "original", "kind": "replace", "value": "7100"}},
}]}
v2_revision = str(post("config/drafts", {"description": "simulação numérica V2", "profile": v2_profile}, admin)["id"])
v2 = cli("routing", "test", operator_token, "--revision", v2_revision, "--inbound", "pbx",
         "--source", "6000", "--destination", "7000", "--call-id", "fixture-v2")["decision"]
assert v2["selected"] == "preview-v2-regression" and v2["attempts"][0]["outbound"] == "operator_b" and v2["call_id"] == "fixture-v2"
assert v2["a"]["original"] == "6000" and v2["b"]["original"] == "7000"
assert v2["a"]["egress"] == "6100" and v2["b"]["egress"] == "7100"
assert cli("config", "deployment", operator_token, "--current") == {"active": None, "latest": None}
print("PASS 13 prévia SIP: INVITE, resposta, validação 422, revisão conferida e simulações numéricas preservadas", flush=True)

cli("config", "apply", operator_token, revision, expected=1, http_code=403)
cli("config", "validate", operator_token, revision, expected=1, http_code=403)
invalid = work / "invalid"
invalid.write_text("synthetic-invalid-session\n")
cli("routing", "test", str(invalid), *header_args, "--message-file", str(invite_path), expected=1, http_code=401)
cli("config", "versions", str(invalid), expected=1, http_code=401)
approved = cli("config", "validate", admin_token, revision)
assert approved["result"] == "approved"
cli("config", "apply", admin_token, "--expected-active", "20", revision, expected=1, http_code=409)
def deployment(id):
    current = cli("config", "deployment", admin_token, str(id))
    if mode == "--executor" and legacy.is_file():
        assert cli("config", "deployment", admin_token, str(id), program=legacy) == current
    return current

def active():
    return cli("config", "deployment", admin_token, "--current")["active"]

def execute_deployment(expected, *args):
    environment = dict(os.environ, CREDENTIALS_DIRECTORY=str(work))
    run = subprocess.run([binaries / "luminor-config-deploy", *args], env=environment, text=True, capture_output=True, timeout=40)
    assert run.returncode == expected, (run.returncode, run.stderr)
    return run.stderr

def doctor_cdr(token_path=None):
    args = [ctl, "--json", "doctor"]
    if token_path:
        args += ["--cdr-token-file", str(token_path)]
    run = subprocess.run(args, text=True, capture_output=True, timeout=10)
    assert run.returncode in (0, 1), (run.returncode, run.stderr)
    checks = {item["id"]: item for item in json.loads(run.stdout)["checks"]}
    if token_path:
        assert Path(token_path).read_text().strip() not in run.stdout + run.stderr
    assert "cdr-fixture-call" not in run.stdout + run.stderr
    return checks.get("cdr-spool-queue")

if mode == "--executor" and Path("/etc/luminor-cli-vm-cdr").is_file():
    assert doctor_cdr() is None
    assert doctor_cdr(invalid)["result"] == "UNKNOWN" and doctor_cdr(invalid)["evidence"] is None
    descriptor = work / "cdr-admission/admission.json"
    for _ in range(40):
        if descriptor.is_file():
            break
        time.sleep(.1)
    endpoint_data = json.loads(descriptor.read_text())
    available = doctor_cdr(operator_token)
    assert available["result"] == "PASS" and available["evidence"]["pending_events"] == 0, available
    assert available["evidence"]["limit_events"] == 1
    scrape_token = work / "cdr_metrics_token"
    assert doctor_cdr(scrape_token)["result"] == "PASS"
    packet = json.dumps({
        "Identity": {"Node": endpoint_data["node"], "Boot": endpoint_data["generation"],
                     "Call": "cdr-fixture-call", "Sequence": 1},
        "Leg": "", "Attempt": 0, "Kind": "test", "CDR": {"fixture": 1},
    }, separators=(",", ":")).encode()
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as conn:
        conn.settimeout(5)
        conn.connect(endpoint_data["socket"])
        conn.sendall(packet)
        assert conn.recv(32) == b"CDR-SPOOL/1 ACCEPTED\n"
    full = doctor_cdr(operator_token)
    assert full["result"] == "FAIL" and full["evidence"]["pending_events"] == 1, full
    assert 0 < full["evidence"]["pending_bytes"] < full["evidence"]["limit_bytes"]
    subprocess.run(["psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-c",
                    "GRANT USAGE ON SCHEMA luminor TO root; "
                    "GRANT SELECT, INSERT ON luminor.cdr_event, luminor.commercial_session TO root"],
                   check=True, timeout=5)
    drained = doctor_cdr(operator_token)
    for _ in range(6):
        if drained["result"] == "PASS":
            break
        drained = doctor_cdr(operator_token)
    assert drained["result"] == "PASS" and drained["evidence"]["pending_events"] == 0, drained
    saved = subprocess.check_output(["psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-c",
                                     "SELECT count(*) FROM luminor.commercial_session "
                                     "WHERE logical_call = 'cdr-fixture-call'"], text=True, timeout=5)
    assert saved.strip() == "1", saved
    subprocess.run(["systemctl", "stop", "luminor-sbc-cdr-spool.service"], check=True, timeout=15)
    unavailable = doctor_cdr(operator_token)
    assert unavailable["result"] == "UNKNOWN" and unavailable["evidence"] is None, unavailable
    print("PASS 10.2 CDR: leitura autorizada, saturação real, replay confirmado no PostgreSQL e origem indisponível", flush=True)

def doctor_postgres(database=None, user=None):
    args = [ctl, "--json", "doctor"]
    if database is not None:
        args += ["--postgres-database", database]
    if user is not None:
        args = ["runuser", "-u", user, "--", str(work / "luminorctl-peer-fixture"), *args[1:]]
    run = subprocess.run(args, text=True, capture_output=True, timeout=10,
                         env=dict(os.environ, PGHOST="192.0.2.1", PGUSER="ambient-marker"))
    assert run.returncode in (0, 1), (run.returncode, run.stderr)
    checks = {item["id"]: item for item in json.loads(run.stdout)["checks"]}
    assert "ambient-marker" not in run.stdout + run.stderr
    if database is not None:
        assert database not in run.stdout + run.stderr
    return checks

assert "postgresql-query" not in doctor_postgres()
assert doctor_postgres("luminor_cli")["postgresql-query"]["result"] == "PASS"
assert doctor_postgres("absent_cli_db")["postgresql-query"]["result"] == "FAIL"
assert doctor_postgres("host=192.0.2.1")["postgresql-query"]["result"] == "UNKNOWN"
unauthorized = doctor_postgres("luminor_cli", user="nobody")
assert unauthorized["postgresql-ready"]["result"] == "PASS"
assert unauthorized["postgresql-query"]["result"] == "FAIL"
print("PASS 10.2: consulta PostgreSQL local via peer, com prontidão preservada sem autorização", flush=True)

def doctor_integrity(token_path=None, check_id="opensips-config-integrity"):
    args = [ctl, "--json", "doctor"]
    if token_path is not None:
        args += ["--token-file", token_path]
    run = subprocess.run(args, text=True, capture_output=True, timeout=10)
    assert run.returncode in (0, 1), (run.returncode, run.stderr)
    checks = {check["id"]: check for check in json.loads(run.stdout)["checks"]}
    return checks.get(check_id)

active_file = Path("/etc/luminor/sbc/opensips.cfg")
def active_security(token_path=None):
    args = [ctl, "--json", "security", "status"]
    if token_path is not None:
        args += ["--token-file", token_path]
    run = subprocess.run(args, text=True, capture_output=True, timeout=10)
    assert run.returncode in (0, 1), run.returncode
    if token_path is not None:
        assert Path(token_path).read_text().strip() not in run.stdout + run.stderr
    return json.loads(run.stdout).get("active_policy")

tls_check = "opensips-config-tls-certificates"
queue_check = "config-deployment-queue"

def verify_queue(expected, operation=None, occupied=False, active_deployment=None):
    check = doctor_integrity(operator_token, queue_check)
    assert check["result"] == expected, check
    state = check["evidence"]
    assert state["slot_occupied"] == occupied and state.get("active_deployment_id") == active_deployment, check
    if operation is None:
        assert state["latest"] is None, check
        return
    latest = state["latest"]
    assert (latest["deployment_id"], latest["revision_id"], latest["operation"], latest["status"]) == (
        operation["id"], operation["revision_id"], operation["operation"], operation["status"]), check
    assert latest["requested_at"] == operation["requested_at"], check
    assert latest.get("finished_at") == operation.get("finished_at"), check
if mode == "--executor":
    assert doctor_integrity() is None
    assert active_security() is None
    assert active_security(operator_token)["integrity_status"] == "SKIPPED"
    refused_policy = active_security(str(invalid))
    assert refused_policy["integrity_status"] == "UNKNOWN" and "declarations" not in refused_policy
    assert doctor_integrity(check_id=tls_check) is None
    assert doctor_integrity(check_id=queue_check) is None
    verify_queue("PASS")
    denied = doctor_integrity(str(invalid), queue_check)
    assert denied["result"] == "UNKNOWN" and denied["evidence"] is None, denied
    assert doctor_integrity(operator_token, tls_check)["result"] == "SKIPPED"
    assert doctor_integrity(str(invalid), tls_check)["result"] == "UNKNOWN"
    assert doctor_integrity(operator_token)["result"] == "SKIPPED"
    refused = doctor_integrity(str(invalid))
    assert refused["result"] == "UNKNOWN" and refused["evidence"] is None
    original = active_file.read_bytes()
    unconfirmed = cli("config", "apply", admin_token, "--expected-active", "0", revision)
    assert unconfirmed["status"] == "pending" and not unconfirmed["restart_authorized"]
    verify_queue("WARN", unconfirmed, occupied=True)
    cli("config", "apply", admin_token, "--expected-active", "0", "--restart", revision, expected=1, http_code=409)
    assert "explicit restart authorization" in execute_deployment(1)
    failed = deployment(unconfirmed["id"])
    assert failed["status"] == "failed"
    verify_queue("FAIL", failed)
    assert active() is None and active_file.read_bytes() == original
    inconsistent = json.loads(json.dumps(profile))
    inconsistent["routes"][0]["outbound"] = "missing_trunk"
    try:
        post("config/drafts", {"description": "perfil inconsistente", "profile": inconsistent}, admin)
    except urllib.error.HTTPError as rejected:
        assert rejected.code == 422, rejected.code
    else:
        raise AssertionError("rascunho inconsistente aceito")

queued = cli("config", "apply", admin_token, "--expected-active", "0", "--restart", revision)
assert queued["status"] == "pending" and queued["restart_authorized"]
assert cli("config", "deployment", admin_token, str(queued["id"]))["status"] == "pending"
assert active() is None
if mode == "--executor":
    def verify_active(operation, target):
        assert deployment(operation["id"])["status"] == "applied"
        assert active()["id"] == operation["id"] and active()["revision_id"] == int(target)
        versions = cli("config", "versions", admin_token)
        digest = next(item["opensips_sha256"] for item in versions if item["id"] == int(target))
        assert hashlib.sha256(active_file.read_bytes()).hexdigest() == digest

    execute_deployment(0)
    verify_active(queued, revision)
    profile["routes"][0]["number"] = "7002"
    wire_fixture = Path("/etc/luminor-cli-vm-security-wire").is_file()
    profile["global_max_caps"] = 2 if wire_fixture else 18
    if wire_fixture:
        subprocess.run(["ip", "addr", "add", "192.168.56.11/32", "dev", "lo"], check=True, timeout=5)
        profile["trunks"].append({"id": "pbx_secondary", "direction": "inbound", "address": "192.168.56.11", "port": 5060})
        profile["routes"].append({"inbound": "pbx_secondary", "outbound": "operator_a", "number": "7002"})
    profile["trunks"][0]["max_caps"] = 1
    quota_fixture = wire_fixture and Path(
        "/opt/luminor-cli-vm/engine-proof/usr/lib/luminor/sbc/opensips/modules/module-sha256.txt"
    ).is_file()
    if quota_fixture:
        profile["trunks"][0]["max_sessions"] = 1
    next_revision = str(post("config/drafts", {"description": "segunda revisão", "profile": profile}, admin)["id"])
    assert cli("config", "validate", admin_token, next_revision)["result"] == "approved"
    changed = cli("config", "apply", admin_token, "--expected-active", str(queued["id"]), "--restart", next_revision)
    execute_deployment(0)
    verify_active(changed, next_revision)
    policy = active_security(operator_token)
    assert policy["integrity_status"] == "PASS", policy
    assert policy["generation"]["revision_id"] == int(next_revision), policy
    declared = policy["declarations"]
    assert declared["ingress_source_rules"] == (2 if wire_fixture else 1) and declared["unmatched_source_denied"], declared
    assert declared["call_rate_limits_caps"] == {
        "global": {"count": 1, "min": profile["global_max_caps"], "max": profile["global_max_caps"]},
        "ingress": {"count": 1, "min": 1, "max": 1},
    }, declared
    assert "192.168.56.10" not in json.dumps(declared)
    if quota_fixture:
        assert declared["session_policies"] == 1, declared
        assert declared["session_quotas"] == {"count": 1, "min": 1, "max": 1}, declared
    if wire_fixture:
        wire_args = ["--trunk-quota"] if quota_fixture else []
        subprocess.run([sys.executable, "-E", "-B", str(Path(sys.argv[5]) / "docs/development/cli-v2/verify-sip-security-policy.py"),
                        *wire_args], check=True, timeout=30)
    restored = cli("config", "rollback", admin_token, "--expected-active", str(changed["id"]), "--restart", revision)
    execute_deployment(0)
    verify_active(restored, revision)
    report = cli("network", "check", operator_token, "--revision", revision)
    expected = report["expected_revision"]
    assert expected["revision_id"] == int(revision)
    assert {(row["address"], row["port"]) for row in expected["sockets"]} == {
        ("192.168.56.20", 5060), ("127.0.0.1", 15060)
    }, expected
    assert all(row["in_local_inventory"] is True and row["observed_socket"] == "exact"
               for row in expected["sockets"]), expected
    alternate = {**profile, "listener": "192.168.56.99"}
    absent_id = str(post("config/drafts", {"description": "listener divergente", "profile": alternate}, admin)["id"])
    different = cli("network", "check", operator_token, "--revision", absent_id, expected=1)
    divergent, = (row for row in different["expected_revision"]["sockets"] if row["port"] == 5060)
    assert divergent["in_local_inventory"] is False and divergent["observed_socket"] == "absent", divergent
    assert active()["id"] == restored["id"]
    refused = cli("network", "check", str(invalid), "--revision", revision, expected=1)
    assert "expected_revision" not in refused and refused["inventory"] is not None
    assert "expected_revision" in refused["unavailable"]
    print("PASS 15: sockets da revisão conferidos, divergência e sessão inválida detectadas")
    def bundle_revision(token_file=None):
        command = [ctl, "--json", "support-bundle", "--output-dir", str(work)]
        if token_file is not None:
            command.extend(["--token-file", token_file])
        report = json.loads(subprocess.check_output(command, text=True, timeout=12))
        with tarfile.open(report["path"], "r:gz") as archive:
            manifest = json.load(archive.extractfile("manifest.json"))
            for entry, digest in manifest["sha256"].items():
                assert hashlib.sha256(archive.extractfile(entry).read()).hexdigest() == digest
            name = "configuration/applied-revision.json"
            content = json.load(archive.extractfile(name)) if name in archive.getnames() else None
            if token_file and content is None:
                assert name in report["unavailable"] and name in manifest["unavailable"]
            return content

    viewer, viewer_token = login("fixture-viewer")
    cli("config", "versions", viewer_token, expected=1, http_code=403)
    assert bundle_revision() is None
    assert bundle_revision(viewer_token) is None
    assert bundle_revision(operator_token) == {"deployment_id": restored["id"], "revision_id": int(revision)}
    post("auth/logout", {}, viewer)
    matched = doctor_integrity(operator_token)
    assert matched["result"] == "PASS", matched
    assert matched["evidence"]["deployment_id"] == restored["id"]
    assert matched["evidence"]["revision_id"] == int(revision)
    assert matched["evidence"]["latest_status"] == "applied"
    verified = active_file.read_bytes()
    marker = b"# Doctor fixture: byte drift without runtime reload"
    try:
        active_file.write_bytes(verified + b"\n" + marker + b"\n")
        drift = doctor_integrity(operator_token)
        assert drift["result"] == "FAIL" and drift["evidence"] == matched["evidence"], drift
        assert marker not in json.dumps(drift).encode()
        assert active_file.read_bytes().endswith(marker + b"\n")
        assert bundle_revision(operator_token) is None
        drift_policy = active_security(operator_token)
        assert drift_policy["integrity_status"] == "FAIL" and "declarations" not in drift_policy, drift_policy
    finally:
        active_file.write_bytes(verified)
    assert doctor_integrity(operator_token)["result"] == "PASS"
    print("PASS 19 bundle: revisão autorizada, omissão sem token, HTTP 403 e ausência com configuração divergente")
    print("PASS 10.5: Doctor conferiu revisão aplicada, recusou sessão inválida e detectou divergência no arquivo ativo")
    assert doctor_integrity(operator_token, tls_check)["result"] == "SKIPPED"
    verify_queue("PASS", deployment(restored["id"]), active_deployment=restored["id"])
    recovery = cli("config", "apply", admin_token, "--expected-active", str(restored["id"]), "--restart", next_revision)
    backup = active_file.with_name(active_file.name + ".before-" + str(recovery["id"]))
    backup.write_bytes(verified)
    try:
        active_file.write_bytes(verified + b"\n# fixture recovery drift\n")
        assert "differs from the last applied revision" in execute_deployment(1)
        unresolved = deployment(recovery["id"])
        assert unresolved["status"] == "recovery_required", unresolved
        verify_queue("FAIL", unresolved, occupied=True, active_deployment=restored["id"])
        cli("config", "apply", admin_token, "--expected-active", str(restored["id"]), "--restart",
            next_revision, expected=1, http_code=409)
    finally:
        active_file.write_bytes(verified)
    execute_deployment(0, "recover", str(recovery["id"]))
    recovered = deployment(recovery["id"])
    assert recovered["status"] == "failed" and active()["id"] == restored["id"]
    assert active_file.read_bytes() == verified
    verify_queue("WARN", recovered, active_deployment=restored["id"])
    print("PASS fila de implantação: slot livre, pendência, falha, rollback e recuperação real pelo executor", flush=True)
    print("PASS 22–26: perfil inconsistente recusado, reinício sem confirmação recusado pelo executor, duas publicações e rollback validados por hash")
if mode == "--executor" and Path("/etc/luminor-cli-vm-tls").is_file():
    def openssl(*args):
        subprocess.run(["openssl", *args], cwd=work, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=5)

    openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
            "-nodes", "-keyout", "root-key.pem", "-out", "root.pem", "-days", "2",
            "-subj", "/CN=Luminor CLI Lab CA", "-addext", "basicConstraints=critical,CA:TRUE")
    for peer in ("listener", "client"):
        openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                "-nodes", "-keyout", peer + "-key.pem", "-out", peer + ".csr",
                "-subj", "/CN=" + peer + ".cli.test")
        extensions = "subjectAltName=DNS:" + peer + ".cli.test\n"
        (work / "extensions").write_text(extensions)
        openssl("x509", "-req", "-in", peer + ".csr", "-CA", "root.pem", "-CAkey", "root-key.pem",
                "-CAcreateserial", "-out", peer + ".pem", "-days", "1", "-extfile", "extensions")
    tls_profile = json.loads(json.dumps(profile))
    for trunk in tls_profile["trunks"]:
        trunk.update(transport="tls", port=5061)
    tls_profile["tls"] = {
        "certificate": str(work / "listener.pem"),
        "private_key": str(work / "listener-key.pem"),
        "ingress_ca": str(work / "root.pem"),
        "egress_ca": str(work / "root.pem"),
    }
    tls_revision = str(post("config/drafts", {"description": "prova TLS da CLI", "profile": tls_profile}, admin)["id"])
    assert cli("config", "validate", admin_token, tls_revision)["result"] == "approved"
    tls_deploy = cli("config", "apply", admin_token, "--expected-active", str(restored["id"]), "--restart", tls_revision)
    execute_deployment(0)
    verify_active(tls_deploy, tls_revision)

    report = doctor_integrity(operator_token, tls_check)
    assert report["result"] == "PASS", report
    server, = report["evidence"]
    assert server["domain"] == "p1_ingress" and server["period"]["state"] == "within_period"
    assert str(work) not in json.dumps(report) and "PRIVATE KEY" not in json.dumps(report)
    tls_policy = active_security(operator_token)
    assert tls_policy["tls_certificate_status"] == "PASS" and tls_policy["tls_certificates"] == report["evidence"]
    assert str(work) not in json.dumps(tls_policy) and "PRIVATE KEY" not in json.dumps(tls_policy)
    print("PASS 16: política compilada de ingresso, limites CAPS e PEM verificados na revisão aplicada", flush=True)

    public = work / "listener.pem"
    trusted = ssl.create_default_context(cafile=str(work / "root.pem"))
    trusted.load_cert_chain(work / "client.pem", work / "client-key.pem")
    with socket.create_connection(("192.168.56.20", 5061), timeout=3) as sock:
        with trusted.wrap_socket(sock, server_hostname="listener.cli.test") as conn:
            assert conn.getpeercert(binary_form=True) == ssl.PEM_cert_to_DER_cert(public.read_text())

    combined = work / "client-identity.pem"
    combined.write_bytes((work / "client.pem").read_bytes() + (work / "client-key.pem").read_bytes())
    combined.chmod(0o600)
    fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(public.read_text())).hexdigest()

    def inspect_listener(name, root, identity):
        args = [ctl, "--json", "security", "status", "--tls-target", "192.168.56.20:5061",
                "--tls-name", name, "--tls-ca", str(root), "--tls-client-pem", str(identity)]
        result = subprocess.run(args, text=True, capture_output=True, timeout=12)
        assert result.returncode in (0, 1)
        for marker in (str(work), "PRIVATE KEY", "listener.cli.test"):
            assert marker not in result.stdout and marker not in result.stderr
        document = json.loads(result.stdout)
        assert "known_port_listeners" in document
        return result.returncode, document["local_tls"]

    _, observation = inspect_listener("listener.cli.test", work / "root.pem", combined)
    assert observation["state"] == "observed" and observation["peer_sha256"] == fingerprint
    assert observation["version"] in ("TLS 1.2", "TLS 1.3") and observation["cipher_suite"]
    assert observation["peer_validity"]["state"] == "within_period"
    assert inspect_listener("wrong.cli.test", work / "root.pem", combined) == (1, {"state": "handshake_failed"})
    assert inspect_listener("listener.cli.test", work / "client.pem", combined) == (1, {"state": "handshake_failed"})
    combined.chmod(0o644)
    assert inspect_listener("listener.cli.test", work / "root.pem", combined) == (1, {"state": "invalid_client_identity"})
    combined.chmod(0o600)
    print("PASS 16 TLS local: certificado servido, cadeia, nome, cifra e recusas conferidos", flush=True)

    saved = work / "saved.pem"
    public.rename(saved)
    try:
        public.symlink_to(saved)
        assert doctor_integrity(operator_token, tls_check)["result"] == "UNKNOWN"
    finally:
        public.unlink(missing_ok=True)
        saved.rename(public)
    assert doctor_integrity(operator_token, tls_check)["result"] == "PASS"
    print("PASS 10.5 TLS: revisão aplicada, datas do PEM e certificado servido coincidiram na prova mTLS", flush=True)
post("auth/logout", {}, admin)
cli("config", "versions", admin_token, expected=1, http_code=401)
if mode == "--executor" and legacy.is_file():
    cli("config", "versions", admin_token, expected=1, http_code=401, program=legacy)
    print("PASS 34 comparativo: revisões, consultas de implantação e sessão revogada na API real")
print("PASS API, Node Agent, PostgreSQL, compilador OpenSIPS, autenticação, RBAC, trunks, simulação e fila")
PY

if [ -n "${ladder_fixture-}" ]; then
    python3 -B "$repo/docs/development/cli-v2/verify-sip-ladder-counters.py" "$ctl"
fi

if [ "$mode" = --executor ]; then
    kill -TERM "$api"
    wait "$api"
    api=
    python3 -E - "$ctl" <<'PY'
import json
import subprocess
import sys

run = subprocess.run([sys.argv[1], "--json", "doctor"], text=True, capture_output=True, timeout=12)
assert run.returncode in (0, 1), run.stderr
checks = {row["id"]: row for row in json.loads(run.stdout)["checks"]}
http = checks["management-api-http"]
assert http["result"] == "UNKNOWN" and http["evidence"] is None, http
assert checks["rtpengine-ng"]["result"] == "PASS", checks["rtpengine-ng"]
print("PASS 10.2 HTTP: Management API encerrada, HTTP desconhecido e NG saudável", flush=True)
PY

    # The guest's console user reaches the real agent through the socket group.
    printf 'ENABLED=yes\nMODE=full\n' >/etc/luminor/sbc/banner.conf
    socket=/run/luminor-sbc-agent/control.sock
    test -S "$socket"
    test "$(stat -c %a "$socket")" = 660
    banner() {
        TERM=dumb runuser -u cli-console -- script -q -e -c '/opt/luminor/sbc/bin/luminorctl banner --login' /dev/null
    }
    expect_banner() {
        line=$1
        for retry in $(seq 1 26); do
            if banner >"$work/banner-capture" &&
                grep -q 'SESSION BORDER CONTROLLER' "$work/banner-capture" &&
                grep -Eq "$line" "$work/banner-capture"; then
                return 0
            fi
            sleep 1
        done
        printf 'FAIL 29.9: estado esperado no banner: %s\n' "$line" >&2
        cat "$work/banner-capture" >&2
        return 1
    }

    if runuser -u cli-console -- test -w "$socket"; then
        printf 'FAIL 29.9: usuário comum já tem acesso ao socket da fixture\n' >&2
        exit 1
    fi
    expect_banner '^RTPengine +Unknown +Unknown'
    chgrp cli-console "$socket"
    runuser -u cli-console -- test -w "$socket"
    expect_banner '^RTPengine +Running +Healthy'
    systemctl stop luminor-sbc-media.service
    media_result=0
    expect_banner '^RTPengine +Stopped +Unavailable' || media_result=$?
    systemctl start luminor-sbc-media.service
    test "$media_result" -eq 0
    expect_banner '^RTPengine +Running +Healthy'

    kill -TERM "$agent"
    wait "$agent"
    agent=
    test ! -S "$socket"
    expect_banner '^RTPengine +Unknown +Unknown'
    printf 'PASS 29.9: banner operacional para usuário comum, socket restrito, RTPengine indisponível e recuperado, Node Agent desligado\n'
fi
