"""Assert P4 identity and diagnostic behavior without writing secrets to logs."""

import base64
from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
import hmac
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import tempfile
import time
from urllib.parse import parse_qs, urlsplit


HMR_MESSAGE = ("INVITE sip:7000@192.168.56.20 SIP/2.0\r\nTo: <sip:7000@192.168.56.20>\r\n"
               "CSeq: 1 INVITE\r\nCall-ID: hmr-lab@192.168.56.10\r\nContent-Length: 0\r\n\r\n")


def call(method, path, expected, payload=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    connection = HTTPConnection("127.0.0.1", 8080, timeout=8)
    try:
        connection.request(method, "/api/v1/" + path, json.dumps(payload) if payload is not None else None, headers)
        response = connection.getresponse()
        body = response.read()
        print(f"{method} {path.split('?')[0]} -> {response.status}", flush=True)
        if isinstance(expected, tuple):
            if response.status not in expected:
                raise RuntimeError(f"expected HTTP {expected} for {path}, received {response.status}")
            return response.status, json.loads(body) if body else None
        if response.status != expected:
            raise RuntimeError(f"expected HTTP {expected} for {path}, received {response.status}")
        return json.loads(body) if body else None
    finally:
        connection.close()


def login(username, password, expected=200, otp=None):
    time.sleep(0.3)  # The API limits login starts to one every 250 ms.
    payload = {"username": username, "password": password}
    if otp is not None:
        payload["otp"] = otp
    result = call("POST", "auth/login", expected, payload)
    return result["access_token"] if expected == 200 else None


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def totp(secret, step):
    digest = hmac.digest(secret, step.to_bytes(8, "big"), "sha1")
    offset = digest[-1] & 15
    value = int.from_bytes(digest[offset:offset + 4], "big") & 0x7fffffff
    return f"{value % 1000000:06d}"


def verify_totp(password):
    token = login("labviewer", password)
    call("POST", "auth/totp/setup", 401, {"password": "invalid"}, token)
    enrollment = call("POST", "auth/totp/setup", 201, {"password": password}, token)
    uri = urlsplit(enrollment["enrollment_uri"])
    require((uri.scheme, uri.netloc) == ("otpauth", "totp"), "invalid enrollment URI")
    secret = base64.b32decode(parse_qs(uri.query)["secret"][0])
    while time.time() % 30 > 25:
        time.sleep(0.25)
    step = int(time.time()) // 30
    call("POST", "auth/totp/confirm", 204, {"otp": totp(secret, step - 1)}, token)
    call("GET", "system/health", 401, token=token)
    login("labviewer", password, 401)
    otp = totp(secret, step)
    token = login("labviewer", password, otp=otp)
    login("labviewer", password, 401, otp)
    call("POST", "auth/totp/setup", 409, {"password": password}, token)
    row = subprocess.check_output(["psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-c",
                                  "SELECT octet_length(sealed_secret), enabled_at IS NOT NULL "
                                  "FROM luminor.user_totp"], text=True)
    require(row.strip() == "48|t", "expected an enabled account with a sealed TOTP secret")


def verify_revision(admin, viewer, operator):
    profile = json.loads(Path(os.environ["LUMINOR_LAB_PROFILE"]).read_text(encoding="utf-8"))
    profile["route_groups"] = {"dated": {"strategy": "least_cost", "currency": "BRL", "members": [
        {"trunk": "operator_a", "priority": 10, "cost_micros_per_minute": 200},
        {"trunk": "operator_b", "priority": 20, "cost_micros_per_minute": 100},
    ]}}
    profile["routes"].append({"inbound": "pbx", "route_group": "dated", "prefix": "78"})
    profile["route_groups"]["weighted"] = {"strategy": "weighted", "currency": "BRL", "members": [
        {"trunk": "operator_a", "priority": 10, "cost_micros_per_minute": 200, "weight": 1},
        {"trunk": "operator_b", "priority": 20, "cost_micros_per_minute": 100, "weight": 3},
    ]}
    profile["routes"].append({"inbound": "pbx", "route_group": "weighted", "number": "7600"})
    profile["header_rules"] = [
        {"name": "marker", "priority": 10, "direction": "outbound", "message": "request", "method": "INVITE",
         "inbound": "pbx", "prefix": "7000", "header": "X-Lab-Marker", "operation": "add", "value": "SBC", "enabled": True}
    ]
    profile["header_rules"].append({**profile["header_rules"][0], "name": "reply", "direction": "inbound",
                                    "message": "response", "header": "X-Lab-Reply", "value": "approved"})
    profile["header_rules"].append({**profile["header_rules"][-1], "name": "ringing", "priority": 5,
                                    "status_codes": [180], "value": "alerting"})
    executor = os.environ.get("LUMINOR_LAB_EXECUTOR")
    if executor:
        profile["listener"] = "172.26.2.110"
    payload = {"description": "isolated acceptance revision", "profile": profile}
    call("POST", "config/drafts", 403, payload, viewer)
    call("POST", "config/drafts", 422, {**payload, "profile": {"listener": "invalid"}}, admin)
    header = "route_group,trunk,prefix,valid_from,valid_until,cost_micros_per_minute\n"
    row = "dated,operator_a,78,2020-01-01T00:00:00Z,2021-01-01T00:00:00Z,50\n"
    for invalid in ("invalid,header\n", header, header + row.replace("operator_a", "unknown"),
                    header + row + row, header + row.replace(",50\n", ",1.5\n")):
        call("POST", "config/drafts", 422, {**payload, "tariff_csv": invalid}, admin)
    revision = call("POST", "config/drafts", 201, {**payload, "tariff_csv": header + row}, admin)
    profile["route_groups"]["dated"]["members"][0]["tariffs"] = [
        {"prefix": "78", "valid_from": "2020-01-01T00:00:00Z", "valid_until": "2021-01-01T00:00:00Z",
         "cost_micros_per_minute": 50}]
    revision_id = revision["id"]
    require(call("GET", "config/versions", 200, token=admin) == [revision], "unexpected revisions")
    path = f"config/versions/{revision_id}"
    stored = call("GET", path, 200, token=admin)
    require(stored["profile"] == profile, "stored profile differs")
    canonical = json.dumps(profile, sort_keys=True, separators=(",", ":")).encode()
    require(hashlib.sha256(canonical).hexdigest() == revision["profile_sha256"], "profile hash differs")
    require(hashlib.sha256(stored["opensips_config"].encode()).hexdigest() == revision["opensips_sha256"],
            "artifact hash differs")
    simulation = {"revision_id": revision_id, "inbound": "pbx", "number": "7000"}
    result = call("POST", "routing/simulate", 200, simulation, operator)
    decision = result["decision"]
    require(result["revision_id"] == revision_id and decision["profile_sha256"] == revision["profile_sha256"]
            and decision["artifact_sha256"] == revision["opensips_sha256"], "simulation revision or hashes differ")
    require(decision["selected"]["outbound"] == "operator_a"
            and decision["selected"]["uri"] == "sip:7000@192.168.56.30:5060", "unexpected simulated route")
    for instant, trunk, price in (("2020-01-01T00:00:00Z", "operator_a", 50),
                                  ("2021-01-01T00:00:00Z", "operator_b", 100)):
        dated = call("POST", "routing/simulate", 200, {**simulation, "number": "7800", "at": instant}, operator)
        selected = dated["decision"]["selected"]
        require(selected["outbound"] == trunk and selected["group"]["cost_micros_per_minute"] == price,
                "simulation time selected the wrong tariff")
        require(dated["decision"]["artifact_sha256"] == revision["opensips_sha256"],
                "simulation time changed the immutable artifact")
    call("POST", "routing/simulate", 400, {**simulation, "at": "2020-01-01"}, operator)
    weighted = {**simulation, "number": "7600", "call_id": "weighted-1@192.168.56.10"}
    weighted_result = call("POST", "routing/simulate", 200, weighted, operator)
    balance = weighted_result["decision"]["selected"]["balance"]
    require(balance["key_source"] == "call_id" and balance["total_weight"] == 4,
            "weighted simulation did not use the supplied Call-ID")
    require(call("POST", "routing/simulate", 200, weighted, operator) == weighted_result,
            "weighted route changed for the same Call-ID")
    call("POST", "routing/simulate", 400, {**weighted, "call_id": "invalid call id"}, operator)
    require(call("POST", "routing/simulate", 200, {**simulation, "number": "7999"}, operator)["decision"]["selected"] is None,
            "unmatched number unexpectedly selected a route")
    call("POST", "routing/simulate", 403, simulation, viewer)
    call("POST", "routing/simulate", 404, {**simulation, "revision_id": 9223372036854775807}, operator)
    preview_request = {"revision_id": revision_id, "inbound": "pbx", "message": HMR_MESSAGE}
    preview = call("POST", "routing/simulate-headers", 200, preview_request, operator)
    changes = preview["decision"]
    require(preview["revision_id"] == revision_id and changes["artifact_sha256"] == revision["opensips_sha256"]
            and changes["profile_sha256"] == revision["profile_sha256"], "HMR preview was not bound to its revision")
    require(changes["original"] == HMR_MESSAGE and changes["result"] ==
            HMR_MESSAGE.replace("\r\n\r\n", "\r\nx-lab-marker: SBC\r\n\r\n"), "HMR preview altered unexpected fields")
    require(changes["added"] == [{"header": "x-lab-marker", "before": [], "after": ["SBC"], "rule": "marker"}],
            "HMR preview did not report the addition")
    sip_response = ("SIP/2.0 200 OK\r\nTo: <sip:7000@example.test>;tag=lab\r\n"
                    "CSeq: 1 INVITE\r\nContent-Length: 0\r\n\r\n")
    response_request = {**preview_request, "number": "7000", "message": sip_response}
    response_preview = call("POST", "routing/simulate-headers", 200, response_request, operator)
    response_decision = response_preview["decision"]
    require(response_preview["revision_id"] == revision_id
            and response_decision["artifact_sha256"] == revision["opensips_sha256"]
            and response_decision["profile_sha256"] == revision["profile_sha256"],
            "response preview was not bound to its revision")
    require(response_decision["original"] == sip_response and response_decision["result"] ==
            sip_response.replace("\r\n\r\n", "\r\nx-lab-reply: approved\r\n\r\n"),
            "response preview altered unexpected fields")
    call("POST", "routing/simulate-headers", 403, response_request, viewer)
    call("POST", "routing/simulate-headers", 400, {**response_request, "number": "abc"}, operator)
    provisional = call("POST", "routing/simulate-headers", 200,
                       {**response_request, "message": sip_response.replace("200 OK", "180 Ringing")}, operator)
    require(provisional["decision"]["added"] ==
            [{"header": "x-lab-reply", "before": [], "after": ["alerting"], "rule": "ringing"}],
            "provisional response preview chose the wrong rule")
    rejected = call("POST", "routing/simulate-headers", 422,
                    {**response_request, "message": sip_response.replace("200 OK", "100 Trying")}, operator)
    require(rejected.get("errors"), "response preview omitted validation details")
    bad_preview = call("POST", "routing/simulate-headers", 422, {**preview_request, "message": "invalid"}, operator)
    require(bad_preview.get("errors"), "HMR preview did not return validation details")
    call("POST", "routing/simulate-headers", 400, {**preview_request, "message": "a" * 65536}, operator)
    call("POST", "routing/simulate-headers", 403, preview_request, viewer)
    call("POST", "routing/simulate-headers", 404, {**preview_request, "revision_id": 9223372036854775807}, operator)
    same = call("GET", f"{path}/compare?base={revision_id}", 200, token=admin)
    require(same["removed"] == same["added"] == [] and not same["restart_required"],
            "identical comparison requires no restart")
    profile["routes"][0]["number"] = "7002"
    profile["route_groups"]["dated"]["members"][0]["tariffs"][0]["cost_micros_per_minute"] = 60
    target = call("POST", "config/drafts", 201, payload, admin)
    target_path = f"config/versions/{target['id']}"
    compare = call("GET", f"{target_path}/compare?base={revision_id}", 200, token=admin)
    line = compare["first_changed_line"] - 1
    before = stored["opensips_config"].split("\n")
    removed, added = compare["removed"], compare["added"]
    require(compare["base"] == revision and compare["target"] == target and compare["restart_required"],
            "comparison identifies both revisions and requires restart")
    require(line >= 0 and before[line:line + len(removed)] == removed and
            any("7000" in item for item in removed) and any("7002" in item for item in added),
            "comparison must show the changed dialed number")
    after = call("GET", target_path, 200, token=admin)["opensips_config"]
    require("\n".join(before[:line] + added + before[line + len(removed):]) == after,
            "comparison does not reconstruct the target")
    previous = call("GET", path, 200, token=admin)
    require(previous["profile"]["route_groups"]["dated"]["members"][0]["tariffs"][0]["cost_micros_per_minute"] == 50,
            "new tariff revision rewrote its predecessor")
    call("GET", f"{target_path}/compare?base=0", 400, token=admin)
    call("GET", f"{target_path}/compare?base={target['id'] + 1}", 404, token=admin)
    call("GET", f"{target_path}/compare?base={revision_id}", 403, token=viewer)
    request = {"revision_id": revision_id}
    require(call("POST", "config/validate", 200, request, admin)["result"] == "approved", "expected approval")
    deployment_path = verify_deployment_request(admin, viewer, revision_id, target["id"])
    active = Path("/etc/luminor/sbc/opensips.cfg")
    if executor:
        subprocess.run([executor], check=True, timeout=90)
        applied = call("GET", deployment_path, 200, token=admin)
        require(applied["status"] == "applied" and applied.get("finished_at"), "executor did not apply revision")
        require(active.read_bytes() == stored["opensips_config"].encode(), "executor installed different bytes")
        print("Executor applied exact artifact and passed local SIP readiness", flush=True)
        verify_readiness_socket()
        verify_rollback(admin, executor, active, revision_id, target["id"], after.encode())
        verify_readiness_timeout(admin, executor, active, target["id"], after.encode())
        unavailable_revision = verify_activation_failure(admin, executor, active, profile)
        verify_recovery(admin, executor, active, revision_id, unavailable_revision)
        verify_interrupted_executor(admin, executor, active, revision_id, unavailable_revision)
        verify_native_rejection(admin, active, profile)
    # Simulate compiler drift in the disposable database only.
    subprocess.run(["psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-v", f"revision={revision_id}"],
                   input="UPDATE luminor.configuration_revisions SET opensips_sha256=repeat('0', 64) "
                         "WHERE id=:'revision';\n", text=True, check=True)
    require(call("POST", "config/validate", 409, request, admin)["result"] == "artifact_changed",
            "expected artifact divergence")
    call("POST", "routing/simulate", 409, simulation, operator)
    call("POST", "routing/simulate-headers", 409, preview_request, operator)
    return revision_id


def verify_native_rejection(admin, active, profile):
    original = active.read_bytes()
    template = Path("/opt/luminor/sbc/lib/opensips/templates/p0.cfg")
    with tempfile.TemporaryDirectory(prefix="luminor-invalid-template-") as directory:
        fixture = Path(directory) / "p0.cfg"
        fixture.write_bytes(template.read_bytes() + b"\nloadmodule\n")
        subprocess.run(["mount", "--bind", str(fixture), str(template)], check=True)
        try:
            revision = call("POST", "config/drafts", 201,
                            {"description": "native parser rejection fixture", "profile": profile}, admin)
            request = {"revision_id": revision["id"]}
            require(call("POST", "config/validate", 422, request, admin)["result"] == "rejected",
                    "OpenSIPS must reject the syntactically invalid artifact")
            history = call("GET", f"config/versions/{revision['id']}/validations", 200, token=admin)
            require([item["result"] for item in history] == ["rejected"], "native rejection missing from history")
        finally:
            subprocess.run(["umount", str(template)], check=True)
    require(active.read_bytes() == original, "native validation changed active configuration")


def verify_readiness_socket():
    listeners = subprocess.check_output(["ss", "-H", "-lun", "sport = :15060"], text=True).splitlines()
    require(listeners and all(row.split()[3] == "127.0.0.1:15060" for row in listeners),
            "readiness socket must bind only to loopback")
    print("UDP 15060 listens only on 127.0.0.1", flush=True)
    for method, status in (("OPTIONS", 200), ("MESSAGE", 403), ("OPTIONS", 403)):
        tag = secrets.token_hex(8)
        call_id = f"{tag}@127.0.0.1"
        to_tag = ";tag=existing" if method == "OPTIONS" and status == 403 else ""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.settimeout(3)
            client.bind(("127.0.0.1", 0))
            client.connect(("127.0.0.1", 15060))
            port = client.getsockname()[1]
            request = (f"{method} sip:127.0.0.1:15060 SIP/2.0\r\n"
                       f"Via: SIP/2.0/UDP 127.0.0.1:{port};branch=z9hG4bK{tag};rport\r\n"
                       f"From: <sip:lab@127.0.0.1>;tag={tag}\r\n"
                       f"To: <sip:127.0.0.1:15060>{to_tag}\r\n"
                       f"Call-ID: {call_id}\r\nCSeq: 1 {method}\r\n"
                       "Max-Forwards: 1\r\nContent-Length: 0\r\n\r\n")
            client.send(request.encode("ascii"))
            response = client.recv(4096).decode("ascii").split("\r\n")
        require(response[0].startswith(f"SIP/2.0 {status} "), f"unexpected SIP status for {method}")
        require(f"call-id: {call_id}" in [line.lower() for line in response[1:]], "SIP Call-ID mismatch")
        print(f"Loopback {method}{' with To-tag' if to_tag else ''} -> {status}, Call-ID matched", flush=True)


def verify_readiness_timeout(admin, executor, active, target_id, artifact):
    original = active.read_bytes()
    operation = call("POST", "config/publish", 202,
                     {"revision_id": target_id, "restart_authorized": True}, admin)
    unit = ["systemctl", "show", "-p", "MainPID", "--value", "luminor-sbc-signaling.service"]
    original_pid = subprocess.check_output(unit).strip()
    rules = """table inet luminor_lab_readiness {
        chain probe { type filter hook input priority 0; policy accept;
            iifname "lo" ip daddr 127.0.0.1 udp dport 15060 counter drop
        }
    }"""
    subprocess.run(["nft", "-f", "-"], input=rules, text=True, check=True)
    worker = None
    ran_with_probe_blocked = False
    try:
        worker = subprocess.Popen([executor], stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 12
        while worker.poll() is None and time.monotonic() < deadline:
            if active.read_bytes() == artifact:
                pid = subprocess.check_output(unit).strip()
                if pid not in (b"0", original_pid):
                    listeners = subprocess.check_output(["ss", "-H", "-lun", "sport = :15060"], text=True)
                    if "127.0.0.1:15060" in listeners:
                        ran_with_probe_blocked = True
            elif ran_with_probe_blocked and active.read_bytes() == original:
                break
            time.sleep(0.05)
        counters = subprocess.check_output(["nft", "list", "table", "inet", "luminor_lab_readiness"], text=True)
    finally:
        subprocess.run(["nft", "delete", "table", "inet", "luminor_lab_readiness"], check=True)
        if worker is not None:
            _, stderr = worker.communicate(timeout=140)
    require(ran_with_probe_blocked and "counter packets 0 " not in counters,
            "OpenSIPS must start and receive blocked probes before compensation")
    require(worker.returncode != 0 and "activation failed and the previous configuration was restored" in stderr,
            "readiness timeout did not trigger compensation")
    state = call("GET", f"config/deployments/{operation['id']}", 200, token=admin)
    require(state["status"] == "failed" and active.read_bytes() == original,
            "readiness compensation did not restore the active revision")
    print("Readiness probe expired while OpenSIPS was active; executor restored previous artifact", flush=True)


def verify_rollback(admin, executor, active, original_id, target_id, target_artifact):
    original = active.read_bytes()
    require(run_cli(admin, "validate", target_id)["result"] == "approved", "CLI validation failed")
    request = {"revision_id": target_id, "restart_authorized": False}
    denied = call("POST", "config/publish", 202, request, admin)
    result = subprocess.run([executor], capture_output=True, text=True, timeout=90)
    require(result.returncode != 0 and "requires explicit restart authorization" in result.stderr,
            "executor must require explicit authorization")
    state = call("GET", f"config/deployments/{denied['id']}", 200, token=admin)
    require(state["status"] == "failed" and active.read_bytes() == original,
            "refused publication changed active configuration")
    for action, revision, expected in (("apply", target_id, target_artifact), ("rollback", original_id, original)):
        operation = run_cli(admin, action, revision, ["--restart"])
        require(operation["status"] == "pending" and operation["restart_authorized"],
                "CLI did not queue an authorized operation")
        subprocess.run([executor], check=True, timeout=90)
        state = run_cli(admin, "deployment", operation["id"])
        require(state["status"] == "applied" and active.read_bytes() == expected,
                f"{action} did not activate expected artifact")
        print(f"Executor {action} activated expected artifact", flush=True)


def run_cli(token, command, operation_id=None, options=(), expected=0):
    with tempfile.NamedTemporaryFile(mode="w", encoding="ascii") as token_file:
        token_file.write(token + "\n")
        token_file.flush()
        arguments = [os.environ["LUMINOR_LAB_CLI"], "--json", "config", command,
                     "--token-file", token_file.name, *options]
        if operation_id is not None:
            arguments.append(str(operation_id))
        result = subprocess.run(arguments, capture_output=True, text=True, timeout=10)
    print(f"luminorctl config {command} -> exit {result.returncode}", flush=True)
    require(token not in result.stdout and token not in result.stderr, "CLI printed its access token")
    require(result.returncode == expected, f"unexpected CLI exit code for {command}")
    return json.loads(result.stdout) if expected == 0 else None


def verify_activation_failure(admin, executor, active, profile):
    original = active.read_bytes()
    # This private address is absent from the isolated namespace.
    revision = call("POST", "config/drafts", 201,
                    {"description": "listener unavailable during activation",
                     "profile": {**profile, "listener": "192.168.56.20"}}, admin)
    request = {"revision_id": revision["id"]}
    call("POST", "config/validate", 200, request, admin)
    operation = call("POST", "config/publish", 202, {**request, "restart_authorized": True}, admin)
    result = subprocess.run([executor], capture_output=True, text=True, timeout=140)
    print(result.stderr.strip(), flush=True)
    require(result.returncode != 0 and "activation failed and the previous configuration was restored" in result.stderr,
            "executor did not compensate for failed activation")
    state = call("GET", f"config/deployments/{operation['id']}", 200, token=admin)
    require(state["status"] == "failed" and state.get("finished_at") and active.read_bytes() == original,
            "compensation did not preserve the previous active revision")
    return revision["id"]


def verify_recovery(admin, executor, active, original_id, unavailable_revision):
    original = active.read_bytes()
    operation = call("POST", "config/publish", 202,
                     {"revision_id": unavailable_revision, "restart_authorized": True}, admin)
    operation_id = str(operation["id"])
    path = f"config/deployments/{operation_id}"
    # The runner verifies that lo is the sole interface in the test namespace.
    change_address = ["ip", "address"]
    address = ["172.26.2.110/32", "dev", "lo"]
    subprocess.run([*change_address, "del", *address], check=True)
    try:
        result = subprocess.run([executor], capture_output=True, text=True, timeout=140)
        require(result.returncode != 0, "activation and restoration should fail without their listeners")
        state = call("GET", path, 200, token=admin)
        require(state["status"] == "recovery_required" and not state.get("finished_at"),
                "failed restoration must require recovery")
        call("POST", "config/publish", 409, {"revision_id": original_id, "restart_authorized": True}, admin)
    finally:
        subprocess.run([*change_address, "add", *address], check=True)

    recovery = [executor, "recover", operation_id]
    backup = active.with_name(f"{active.name}.before-{operation_id}")
    hidden = backup.with_suffix(backup.suffix + ".lab-hidden")
    backup.rename(hidden)
    try:
        result = subprocess.run(recovery, capture_output=True, text=True, timeout=90)
        require(result.returncode != 0 and "backup is unavailable" in result.stderr,
                "recovery must require a backup")
    finally:
        hidden.rename(backup)
    divergent = original + b"\n# External change during recovery test\n"
    active.write_bytes(divergent)
    try:
        result = subprocess.run(recovery, capture_output=True, text=True, timeout=90)
        require(result.returncode != 0 and "differs from both known versions" in result.stderr
                and active.read_bytes() == divergent, "recovery must preserve divergent configuration")
    finally:
        active.write_bytes(original)
    with active.with_name(active.name + ".deployment-lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = subprocess.run(recovery, capture_output=True, text=True, timeout=90)
        require(result.returncode != 0 and "cannot lock local deployment" in result.stderr,
                "recovery must respect another executor's lock")
    require(call("GET", path, 200, token=admin)["status"] == "recovery_required",
            "refused recovery changed the operation")
    subprocess.run(recovery, check=True, timeout=140)
    state = call("GET", path, 200, token=admin)
    require(state["status"] == "failed" and state.get("finished_at") and active.read_bytes() == original,
            "recovery did not restore the prior revision and close the operation")
    print("Executor restored signaling after recovery_required and verified exact artifact", flush=True)


def verify_interrupted_executor(admin, executor, active, original_id, unavailable_revision):
    original = active.read_bytes()
    operation = call("POST", "config/publish", 202,
                     {"revision_id": unavailable_revision, "restart_authorized": True}, admin)
    operation_id = str(operation["id"])
    path = f"config/deployments/{operation_id}"
    with subprocess.Popen([executor]) as worker:
        try:
            deadline = time.monotonic() + 5
            while active.read_bytes() == original and worker.poll() is None and time.monotonic() < deadline:
                time.sleep(0.01)
            require(active.read_bytes() != original and worker.poll() is None,
                    "executor must still be applying after replacing the active file")
        finally:
            if worker.poll() is None:
                worker.kill()
        require(worker.wait(timeout=10) == -signal.SIGKILL, "executor did not exit by SIGKILL")
    require(call("GET", path, 200, token=admin)["status"] == "applying", "interrupted operation lost its reservation")
    call("POST", "config/publish", 409, {"revision_id": original_id, "restart_authorized": True}, admin)
    subprocess.run([executor, "recover", operation_id], check=True, timeout=140)
    state = call("GET", path, 200, token=admin)
    require(state["status"] == "failed" and state.get("finished_at") and active.read_bytes() == original,
            "recovery after interruption did not restore the previous configuration")
    print("Executor recovered an applying revision after SIGKILL", flush=True)


def verify_deployment_request(admin, viewer, revision_id, unapproved_id):
    request = {"revision_id": revision_id, "restart_authorized": True}
    call("POST", "config/publish", 403, request, viewer)
    call("POST", "config/publish", 409, {**request, "revision_id": unapproved_id}, admin)
    call("POST", "config/rollback", 409, request, admin)
    with ThreadPoolExecutor(max_workers=2) as workers:
        jobs = [workers.submit(call, "POST", "config/publish", (202, 409), request, admin) for _ in range(2)]
        accepted, rejected = sorted((job.result() for job in jobs), key=lambda result: result[0])
    status, deployment = accepted
    require(status == 202 and rejected[0] == 409, "exactly one concurrent request must be accepted")
    require(deployment["status"] == "pending" and deployment["revision_id"] == revision_id
            and deployment["restart_authorized"] and deployment["operation"] == "publish",
            "incorrect persisted deployment")
    path = f"config/deployments/{deployment['id']}"
    require(call("GET", path, 200, token=admin) == deployment, "deployment lookup differs from request")
    call("GET", path, 403, token=viewer)
    return path


def verify_active_media(admin):
    report = call("GET", "media/sessions", 200, token=admin)
    require(report["calls"] == [], "expected no sessions before SIPp")
    output = Path(os.environ["LUMINOR_LAB_CALL_OUT"])
    with subprocess.Popen(["bash", os.environ["LUMINOR_LAB_CALL_SCRIPT"], str(output)]) as scenario:
        observed = []
        deadline = time.monotonic() + 10
        while scenario.poll() is None and time.monotonic() < deadline:
            observed = call("GET", "media/sessions", 200, token=admin)["calls"]
            if observed:
                break
            time.sleep(0.25)
        require(scenario.wait(timeout=45) == 0, "SIPp call failed")
    require(len(observed) == 1, f"unexpected active media session count: {len(observed)}")
    relay_id = observed[0].encode("utf-8")
    fields = subprocess.check_output(["tshark", "-r", str(output / "call.pcap"), "-Y", "udp.dstport == 2223",
                                      "-T", "fields", "-e", "udp.payload"], text=True)
    offer_id = b"7:call-id" + str(len(relay_id)).encode("ascii") + b":" + relay_id
    offers = (bytes.fromhex(field.replace(":", "")) for field in fields.splitlines() if field)
    require(any(b"7:command5:offer" in packet and offer_id in packet for packet in offers),
            "API session identifier did not match an RTPengine offer from the capture")
    require(call("GET", "media/sessions", 200, token=admin)["calls"] == [],
            "expected session release after BYE")
    print("Media API observed 0/1/0 sessions and matched the captured RTPengine offer ID", flush=True)


def main():
    admin_password = os.environ["LUMINOR_LAB_ADMIN_PASSWORD"]
    viewer_password = secrets.token_urlsafe(24)
    call("GET", "system/health", 401)
    login("admin", viewer_password, 401)
    admin = login("admin", admin_password)
    report = call("GET", "system/health", 200, token=admin)
    require(report.get("healthy") is True, "expected real engine health")
    sessions = call("GET", "media/sessions", 200, token=admin)
    require(sessions.get("calls") == [], "isolated lab should start without calls")
    inputs = {"username": "labviewer", "password": viewer_password, "role": "viewer"}
    viewer_row = call("POST", "users", 201, inputs, admin)
    call("POST", "users", 409, inputs, admin)
    users = call("GET", "users?limit=1", 200, token=admin)
    more = call("GET", f"users?after={users['users'][0]['id']}", 200, token=admin)
    require(more["users"][0]["id"] == viewer_row["id"], "viewer missing from the next page")
    require("password" not in json.dumps({"users": users, "viewer": viewer_row}), "API returned a password field")
    call("GET", "roles", 200, token=admin)
    viewer = login("labviewer", viewer_password)
    call("GET", "system/health", 200, token=viewer)
    call("GET", "media/sessions", 403, token=viewer)
    call("GET", "users", 403, token=viewer)
    active = Path("/etc/luminor/sbc/opensips.cfg")
    active_hash = hashlib.sha256(active.read_bytes()).hexdigest()
    password = secrets.token_urlsafe(24)
    call("POST", "users", 201, {"username": "laboperator", "password": password, "role": "operator"}, admin)
    operator = login("laboperator", password)
    revision_id = verify_revision(admin, viewer, operator)
    if os.environ.get("LUMINOR_LAB_EXECUTOR"):
        active_hash = hashlib.sha256(active.read_bytes()).hexdigest()
        versions = run_cli(operator, "versions", options=["--before", str(revision_id + 1)])
        require([item["id"] for item in versions] == [revision_id], "CLI cursor returned unexpected versions")
        run_cli(operator, "validate", revision_id, expected=1)
        run_cli(secrets.token_urlsafe(24), "versions", expected=1)
        run_cli(operator, "deployment", 0, expected=2)
    digest = hashlib.sha256(viewer.encode()).hexdigest()
    subprocess.run(["psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-v", f"digest={digest}"], check=True, text=True,
                   input="BEGIN;\nUPDATE luminor.users SET password_changed_at=now()-interval '3 min' "
                         "WHERE username='labviewer';\nUPDATE luminor.sessions SET created_at=now()-interval '2 min', "
                         "expires_at=now()-interval '1 min' WHERE token_hash=decode(:'digest','hex');\nCOMMIT;\n")
    call("GET", "system/health", 401, token=viewer)
    verify_totp(viewer_password)
    if os.environ.get("LUMINOR_LAB_CALL_SCRIPT"):
        verify_active_media(admin)
    os.kill(int(os.environ["LUMINOR_LAB_AGENT_PID"]), signal.SIGTERM)
    time.sleep(0.3)
    report = call("GET", "system/health", 503, token=admin)
    require(report.get("error") == "engine status unavailable", "expected agent failure")
    call("POST", "config/validate", 503, {"revision_id": revision_id}, admin)
    call("POST", "routing/simulate", 503, {"revision_id": revision_id, "inbound": "pbx", "number": "7000"}, operator)
    call("POST", "routing/simulate-headers", 503, {"revision_id": revision_id, "inbound": "pbx", "message": HMR_MESSAGE}, operator)
    history = call("GET", f"config/versions/{revision_id}/validations", 200, token=admin)
    require([item["result"] for item in history] == ["unavailable", "artifact_changed", "approved"],
            "unexpected validation history")
    require(hashlib.sha256(active.read_bytes()).hexdigest() == active_hash, "active configuration changed")
    print(f"Active configuration SHA-256 unchanged: {active_hash}", flush=True)
    call("POST", "auth/logout", 204, token=admin)
    call("GET", "system/health", 401, token=admin)


if __name__ == "__main__":
    main()
