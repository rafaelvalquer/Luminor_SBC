"""Exercise the lab-only RC.1 HTTP route with a real Node Agent and PostgreSQL."""
from contextlib import closing
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import runpy
import secrets
import subprocess
import time


EVIDENCE = Path("/evidence")
WORK = Path("/tmp/rc1-queue-pg")
BASE = Path("/repo/research/performance-lab-v3/candidate")


def post(route, body, expected, token=None):
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    with closing(HTTPConnection("127.0.0.1", 8080, timeout=10)) as connection:
        connection.request("POST", "/api/v1/" + route, json.dumps(body), headers)
        response = connection.getresponse()
        result = json.loads(response.read())
        if response.status != expected:
            raise RuntimeError(f"{route}: HTTP {response.status}, esperado {expected}")
        print(route, response.status, flush=True)
        return result


def get(route, token):
    with closing(HTTPConnection("127.0.0.1", 8080, timeout=10)) as connection:
        connection.request("GET", "/api/v1/" + route, headers={"Authorization": "Bearer " + token})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"{route}: HTTP {response.status}, esperado 200")
        return json.loads(response.read())


def login(user, password):
    time.sleep(0.3)
    return post("auth/login", {"username": user, "password": password}, 200)["access_token"]


def sql(statement, **parameters):
    variables = [item for key, value in parameters.items() for item in ("-v", f"{key}={value}")]
    return subprocess.check_output(
        ["psql", "-XqAt", "-v", "ON_ERROR_STOP=1", *variables], input=statement, text=True, timeout=10
    ).strip()


def claim(phase, deployment_id=0):
    subprocess.run(["/evidence/queue-test", "-test.run", "^TestRC1LabQueueClaim$", "-test.v"], check=True,
                   env={**os.environ, "LUMINOR_LAB_RC1_QUEUE_PHASE": phase,
                        "LUMINOR_LAB_RC1_DEPLOYMENT_ID": str(deployment_id)}, timeout=15)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def register_generations(profile_bytes, artifact, revision, validation, baseline):
    stage = EVIDENCE / "generations-proof"
    compile_input = stage / "compiler-input"
    compile_input.mkdir(parents=True)
    (compile_input / "profile.json").write_bytes(profile_bytes)
    (compile_input / "opensips.base.cfg").write_bytes(b'mpath="/runtime/modules/"\n' + artifact.encode())
    inputs = {
        "compile_trunks": Path("/repo/engines/opensips/compile-trunks.py"),
        "g729_encoder_lib": Path("/runtime/lib/libbcg729.so.0"),
        "opensips": Path("/runtime/bin/opensips"),
        "rtpengine": Path("/runtime/bin/rtpengine"),
    }
    (compile_input / "result.json").write_text(json.dumps({
        "hashes_inputs": {name: digest(path.read_bytes()) for name, path in inputs.items()}
    }))
    runtime = stage / "runtime"
    runtime.mkdir()
    for name, dest in {
        "bin": "/runtime/bin", "lib": "/runtime/lib", "modules": "/runtime/modules",
        "lab-bcg729.so": "/runtime/lib/libbcg729.so.0", "mi_datagram.so": "/evidence/mi_datagram.so"
    }.items():
        (runtime / name).symlink_to(dest)
    Path("/opt/luminor-rc1/runtime").symlink_to(runtime)
    builder = runpy.run_path(str(BASE / "systemd/prepare-fixture.py"))
    builder["write_generations"](
        stage, compile_input, Path("/usr/lib/x86_64-linux-gnu/opensips/modules/cfgutils.so")
    )
    ids = json.loads((stage / "revisions.json").read_bytes())
    for instances, generation in ids.items():
        config = stage / "generations" / generation
        with (stage / f"parser-{instances}.log").open("x") as log:
            subprocess.run(
                ["/runtime/bin/opensips", "-C", "-f", str(config / "opensips.cfg")],
                env={**os.environ, "LD_LIBRARY_PATH": "/runtime/lib:/runtime/modules"},
                stdout=log, stderr=subprocess.STDOUT, check=True, timeout=8
            )
        sql("""
        INSERT INTO luminor.configuration_rc1_generations
            (generation_sha256, revision_id, validation_id, base_opensips_sha256, sealed_opensips_sha256)
        VALUES (:'generation', :'revision', :'validation', :'base', :'sealed');
        """, generation=generation, revision=revision, validation=validation, base=digest(artifact.encode()),
            sealed=digest((config / "opensips.rc1.cfg").read_bytes()))
    sql("""
    INSERT INTO luminor.configuration_rc1_baselines(deployment_id, generation_sha256)
    VALUES (:'deployment', :'generation');
    """, deployment=baseline, generation=ids["1"])
    return ids


def main():
    for _ in range(40):
        try:
            admin = login("admin", (WORK / "admin-password").read_text().strip())
            break
        except (ConnectionError, TimeoutError):
            time.sleep(0.1)
    else:
        raise RuntimeError("a API não iniciou")
    tokens = {}
    for role in ("operator", "viewer"):
        username, password = f"rc1-{role}", secrets.token_hex(24)
        post("users", {"username": username, "role": role, "password": password}, 201, admin)
        tokens[role] = login(username, password)

    profile = json.loads((EVIDENCE / "profile-input.json").read_bytes())
    base = post("config/drafts", {"profile": profile, "description": "Controle G.729 da bancada RC.1"}, 201, admin)
    revision = base["id"]
    route = "config/rc1-lab/publish"
    post(route, {"target_generation": "a" * 64, "expected_active_deployment_id": 1,
                 "restart_authorized": True}, 409, admin)
    approval = post("config/validate", {"revision_id": revision}, 200, admin)
    assert approval["result"] == "approved"
    baseline = post("config/publish", {"revision_id": revision, "restart_authorized": True,
                                       "expected_active_deployment_id": 0}, 202, admin)
    claim("baseline")
    stored = get(f"config/versions/{revision}", admin)
    profile_bytes = json.dumps(stored["profile"], sort_keys=True, separators=(",", ":")).encode()
    artifact = stored["opensips_config"]
    assert digest(profile_bytes) == base["profile_sha256"] and digest(artifact.encode()) == base["opensips_sha256"]
    ids = register_generations(profile_bytes, artifact, revision, approval["id"], baseline["id"])
    request = {"target_generation": ids["4"], "expected_active_deployment_id": baseline["id"],
               "restart_authorized": True}

    for token in tokens.values():
        post(route, request, 403, token)
        post("config/rc1-lab/rollback", request, 403, token)
    post(route, {**request, "restart_authorized": False}, 409, admin)
    post(route, {"target_generation": ids["4"], "expected_active_deployment_id": baseline["id"]}, 409, admin)
    stale = post(route, {**request, "expected_active_deployment_id": baseline["id"] + 1}, 409, admin)
    assert stale["code"] == "active_deployment_changed"
    post("config/rc1-lab/rollback", request, 409, admin)

    newer = post("config/validate", {"revision_id": revision}, 200, admin)
    assert newer["id"] > approval["id"] and newer["result"] == "approved"
    post(route, request, 409, admin)
    # The trusted registrar already checked these exact bytes in the local parser.
    sql("UPDATE luminor.configuration_rc1_generations SET validation_id=:'validation'"
        " WHERE generation_sha256=:'target';", validation=newer["id"], target=ids["4"])

    marked = sql("""
    INSERT INTO luminor.configuration_revisions(description, profile, profile_sha256, opensips_config, opensips_sha256)
    VALUES ('Rascunho negativo RC.1', convert_to('{}','UTF8'), encode(sha256(convert_to('{}','UTF8')), 'hex'),
            :'marked', encode(sha256(convert_to(:'marked','UTF8')), 'hex')) RETURNING id;
    """, marked="# luminor-requires: rc1-g729-lab-v1\n")
    for operation in ("publish", "rollback"):
        rejection = post("config/" + operation, {"revision_id": int(marked), "restart_authorized": True,
                                                 "expected_active_deployment_id": baseline["id"]}, 409, admin)
        assert rejection["code"] == "rc1_media_draft"

    pending = post(route, request, 202, admin)
    assert pending["status"] == "pending" and pending["operation"] == "rc1_publish"
    assert pending["expected_active_deployment_id"] == baseline["id"]
    assert pending["target_generation"] == ids["4"] and pending["previous_generation"] == ids["1"]
    assert pending["validation_id"] == newer["id"]
    post(route, request, 409, admin)
    claim("candidate")
    row = sql("""
    SELECT u.username, d.status, d.validation_id, b.expected_active_deployment_id,
           b.previous_generation_sha256, b.target_generation_sha256
    FROM luminor.configuration_rc1_deployments b
    JOIN luminor.configuration_deployments d ON d.id=b.deployment_id
    JOIN luminor.users u ON u.id=d.actor_id WHERE d.id=:'id';
    """, id=pending["id"])
    assert row.split("|") == ["admin", "applying", str(newer["id"]), str(baseline["id"]), ids["1"], ids["4"]]
    claim("mark-candidate-applied", pending["id"])
    post("config/publish", {"revision_id": revision, "restart_authorized": True,
                            "expected_active_deployment_id": pending["id"]}, 409, admin)
    renewed = post("config/validate", {"revision_id": revision}, 200, admin)
    assert renewed["id"] > newer["id"] and renewed["result"] == "approved"
    sql("UPDATE luminor.configuration_rc1_generations SET validation_id=:'validation';", validation=renewed["id"])
    rollback = post("config/rc1-lab/rollback", {"target_generation": ids["1"],
                    "expected_active_deployment_id": pending["id"], "restart_authorized": True}, 202, admin)
    assert rollback["previous_generation"] == ids["4"] and rollback["target_generation"] == ids["1"]
    assert rollback["validation_id"] == renewed["id"]
    claim("rollback")
    (EVIDENCE / "queue-result.json").write_text(json.dumps({
        "status": "PASS", "deployment_id": pending["id"], "validation_id": newer["id"], "active_id": baseline["id"],
        "actor": "admin", "generations": ids, "status_after_claim": "applying",
        "rollback_id": rollback["id"], "rollback_validation_id": renewed["id"],
        "runtime_completion": "fixture_simulated",
    }, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
