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
import sys
import time


EVIDENCE = Path("/evidence")
WORK = Path("/tmp/rc1-queue-pg")
BASE = Path("/repo/research/performance-lab-v3/candidate")
SYSTEMD = os.environ.get("LUMINOR_LAB_RC1_SYSTEMD") == "1"
CDR_SPOOL = Path("/opt/luminor-rc1/bin/cdr-spool")
EXPAND_G729 = Path("/opt/luminor-rc1/rc1-c1640")
CDR_JOURNAL = EVIDENCE / "cdr/calls.log"
CDR_STATE = Path("/var/lib/luminor-rc1-lab-cdr")
NATIVE = os.environ.get("LUMINOR_LAB_RC1_TARGET") == "native"
SIPP_CANARY = NATIVE and os.environ.get("LUMINOR_LAB_RC1_SIPP_CANARY") == "1"
C1640_PREFLIGHT = NATIVE and os.environ.get("LUMINOR_LAB_RC1_C1640_PREFLIGHT") == "1"
LOAD_C1640 = NATIVE and os.environ.get("LUMINOR_LAB_RC1_LOAD_C1640") == "1"
CONSOLE_CANARY = NATIVE and os.environ.get("LUMINOR_LAB_RC1_CONSOLE_CANARY") == "1"
PACKAGE = os.environ.get("LUMINOR_LAB_RC1_PACKAGE", "luminor-sbc-rc1-lab")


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
    if not SYSTEMD:
        Path("/opt/luminor-rc1/runtime").symlink_to(runtime)
    builder = runpy.run_path(str(BASE / "systemd/prepare-fixture.py"))
    use_spool = SYSTEMD and CDR_SPOOL.is_file()
    builder["write_generations"](
        stage, compile_input, Path("/usr/lib/x86_64-linux-gnu/opensips/modules/cfgutils.so"),
        cdr_spool=CDR_SPOOL if use_spool else None, expand_g729=SYSTEMD and EXPAND_G729.is_file(),
        cpus=sorted(os.sched_getaffinity(0)) if NATIVE else (0, 1, 2, 3)
    )
    ids = json.loads((stage / "revisions.json").read_bytes())
    for instances, generation in ids.items():
        config = stage / "generations" / generation
        if SYSTEMD:
            for directory in (stage, config.parent, config):
                directory.chmod(0o755)
            for asset in config.iterdir():
                asset.chmod(0o644)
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


def runtime_executor(*args):
    output = subprocess.check_output(
        [str(EVIDENCE / "config-deploy"), "rc1-lab", *args],
        env={**os.environ, "CREDENTIALS_DIRECTORY": str(WORK)}, text=True, timeout=115
    )
    return json.loads(output)


def deployment_status(id_):
    return sql("SELECT status FROM luminor.configuration_deployments WHERE id=:'id';", id=id_)


def cdr_spool_projection(expected_origins=None):
    from p4_cdr import parse_journal, read_limited, spool_drain, verify_snapshot

    journal = CDR_JOURNAL.stat()
    if expected_origins is None:
        raw = read_limited(CDR_JOURNAL)
        session_limit, event_limit = 64, 128
    else:
        session_limit = len(expected_origins)
        event_limit = session_limit * 5
        with CDR_JOURNAL.open("rb") as stream:
            raw = stream.read(event_limit * 1024 + 1)
        if len(raw) > event_limit * 1024:
            raise ValueError("journal CDR excedeu o limite do perfil c1640")
    _, rows = parse_journal(raw)
    # A série funcional é pequena. Contagens integrais tornam qualquer truncamento detectável.
    snapshot_sql = f"""
    SELECT json_build_object(
        'counts', json_build_object(
            'sessions', (SELECT count(*) FROM luminor.commercial_session),
            'events', (SELECT count(*) FROM luminor.cdr_event),
            'milestones', (SELECT count(*) FROM luminor.cdr_milestone)),
        'sessions', (SELECT coalesce(json_agg(s), '[]') FROM
            (SELECT node, boot, logical_call FROM luminor.commercial_session LIMIT {session_limit}) s),
        'events', (SELECT coalesce(json_agg(json_build_object('id', e.id, 'event', convert_from(e.payload, 'UTF8')::json)), '[]')
            FROM (SELECT id, payload FROM luminor.cdr_event LIMIT {event_limit}) e),
        'milestones', (SELECT coalesce(json_agg(m), '[]') FROM
            (SELECT * FROM luminor.cdr_milestone LIMIT {event_limit}) m));
    """
    if not rows or len(rows) > event_limit:
        raise ValueError("journal CDR fora do limite da fixture")
    if expected_origins is not None and (len(rows) != event_limit or {row["origin"] for row in rows} != expected_origins):
        raise ValueError("cardinalidade ou identidade dos eventos da campanha diverge")
    deadline = time.monotonic() + 15
    env = {**os.environ, "PGOPTIONS": "-c default_transaction_read_only=on -c statement_timeout=3000"}
    while time.monotonic() < deadline:
        raw = subprocess.check_output(["psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-c", snapshot_sql],
                                      env=env, timeout=4)
        snapshot = json.loads(raw)
        if snapshot["counts"]["events"] >= len(rows):
            verify_snapshot(snapshot, rows)
            drain = spool_drain(CDR_STATE, journal)
            if drain and drain["cursor_bytes"] == drain["journal_bytes"] and not drain["pending_events"]:
                after = CDR_JOURNAL.stat()
                if ((after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) !=
                        (journal.st_dev, journal.st_ino, journal.st_size, journal.st_mtime_ns)):
                    raise RuntimeError("journal mudou durante a prova de entrega CDR")
                return {"status": "PASS", "postgres": snapshot["counts"], "drain": drain}
        time.sleep(0.1)
    raise RuntimeError("projeção ou drenagem CDR não foi comprovada")


def verify_runtime(admin, route, request, pending, ids, state):
    backend, suite, origins = state
    old_base, old_rows = backend.validate(ids["1"])
    new_base, new_rows = backend.validate(ids["4"])
    suite["guest_guard"]()
    active = backend.ready(old_base, old_rows)
    ephemeral = Path("/proc/sys/net/ipv4/ip_local_port_range")
    original = ephemeral.read_text()
    old_end = max(row["port_max"] for row in old_rows)
    new_end = max(row["port_max"] for row in new_rows)
    conflicting = 31504 if new_end > 31503 else old_end + 1
    assert old_end < conflicting <= new_end
    assert int(original.split()[1]) > conflicting
    try:
        ephemeral.write_text(f"{conflicting} {original.split()[1]}\n")
        declined = runtime_executor("apply", "--leave-applying")
        assert declined["deployment_id"] == pending["id"] and declined["local_status"] == "rejected"
        assert deployment_status(pending["id"]) == "applying"
        assert backend.selected() == ids["1"] and backend.ready(old_base, old_rows) == active
        assert backend.mi("read") == 1
    finally:
        ephemeral.write_text(original)
    receipt = runtime_executor("reconcile", str(pending["id"]))
    assert receipt["status"] == "failed" and receipt["local_status"] == "rejected"
    assert deployment_status(pending["id"]) == "failed" and backend.ready(old_base, old_rows) == active
    suite["smoke"]("admin-baseline-after-port-rejection", old_rows, origins)
    rejected_id = pending["id"]
    pending = post(route, request, 202, admin)
    fault = Path("/run/systemd/system/luminor-rc1-lab-media@53.service.d")
    fault.mkdir()
    override = fault / "failure.conf"
    override.write_text("[Service]\nExecStartPre=/bin/false\n")
    suite["systemctl"]("daemon-reload")
    try:
        failed = runtime_executor("apply")
        assert failed["deployment_id"] == pending["id"] and failed["local_status"] == "restored"
        assert deployment_status(pending["id"]) == "failed" and backend.selected() == ids["1"]
        suite["smoke"]("admin-compensated", old_rows, origins)
    finally:
        override.unlink()
        fault.rmdir()
        suite["systemctl"]("daemon-reload")
    replacement = post(route, request, 202, admin)
    deferred = runtime_executor("apply", "--leave-applying")
    assert deferred["deployment_id"] == replacement["id"] and deferred["local_status"] == "applied"
    assert deployment_status(replacement["id"]) == "applying" and backend.selected() == ids["4"]
    suite["smoke"]("admin-candidate-before-reconcile", new_rows, origins)
    candidate_spool = suite["rc1_systemd"].cdr_spool_priority() if CDR_SPOOL.is_file() else None
    active = backend.ready(new_base, new_rows)
    receipt = runtime_executor("reconcile", str(replacement["id"]))
    assert receipt["deployment_id"] == replacement["id"] and receipt["status"] == "applied"
    assert deployment_status(replacement["id"]) == "applied" and backend.ready(new_base, new_rows) == active
    proof = {"port_conflict_rejected_id": rejected_id, "same_invocations_after_port_rejection": True,
             "compensated_id": pending["id"], "reconciled_id": replacement["id"],
             "same_invocations_after_reconcile": True}
    if LOAD_C1640:
        from p4_cdr import parse_journal

        profile = runpy.run_path(str(BASE / "systemd/native_sipp_c1640.py"))
        observation = runpy.run_path(str(BASE / "systemd/native_observation.py"))["installed_observation"]()
        assert observation is not None
        cdr_start = CDR_JOURNAL.stat().st_size
        load = profile["run_sustained"](
            EVIDENCE / "c1640-load", Path("/opt/luminor-rc1/native-c1640-reference.json"), active,
            observation, profile["CaptureAdmission"](EVIDENCE),
            lambda: {row["ng_port"]: suite["ng"].list_calls(port=row["ng_port"])["count"] for row in new_rows},
        )
        completed = sum(stats["successful_cumulative"] for name, stats in load["sipp"].items()
                        if name.startswith("uac_"))
        with CDR_JOURNAL.open("rb") as stream:
            stream.seek(cdr_start)
            raw = stream.read()
        _, rows = parse_journal(raw)
        load_origins = {row["origin"] for row in rows}
        if len(load_origins) != completed or len(rows) != completed * 5 or origins.intersection(load_origins):
            raise RuntimeError("journal não drenou um CDR novo por chamada SIPp")
        origins.update(load_origins)
        assert backend.ready(new_base, new_rows) == active
        proof["c1640_load"] = {"status": load["status"], "calls_completed": completed,
                              "measurement_sha256": digest((EVIDENCE / "c1640-load/measurement.json").read_bytes())}
    elif C1640_PREFLIGHT:
        profile = runpy.run_path(str(BASE / "systemd/native_sipp_c1640.py"))
        proof["c1640_preflight"] = profile["preflight"](
            EVIDENCE / "c1640-preflight", Path("/opt/luminor-rc1/native-c1640-reference.json"),
        )
        for row in new_rows:
            assert suite["ng"].list_calls(port=row["ng_port"])["count"] == 0
        assert backend.ready(new_base, new_rows) == active
    elif SIPP_CANARY:
        canary = runpy.run_path(str(BASE / "systemd/native_sipp_canary.py"))
        observer = runpy.run_path(str(BASE / "systemd/native_observation.py"))
        sipp = canary["run_canary"](
            EVIDENCE / "sipp", with_console=CONSOLE_CANARY,
            with_samples=os.environ.get("LUMINOR_LAB_RC1_CLOCK_CANARY") == "1",
            observation=observer["installed_observation"]() if NATIVE else None,
        )
        assert len(sipp["origins"]) == 4 and not origins.intersection(sipp["origins"])
        origins.update(sipp["origins"])
        for row in new_rows:
            assert suite["ng"].list_calls(port=row["ng_port"])["count"] == 0
        assert backend.ready(new_base, new_rows) == active
        proof["sipp_canary"] = {"calls_completed": sipp["calls_completed"], "sessions_after_bye": 0}
    if candidate_spool is not None:
        proof["candidate_spool_priority"] = candidate_spool
    return replacement, proof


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
    stored = get(f"config/versions/{revision}", admin)
    profile_bytes = json.dumps(stored["profile"], sort_keys=True, separators=(",", ":")).encode()
    artifact = stored["opensips_config"]
    assert digest(profile_bytes) == base["profile_sha256"] and digest(artifact.encode()) == base["opensips_sha256"]
    ids = register_generations(profile_bytes, artifact, revision, approval["id"], baseline["id"])
    runtime = None
    if SYSTEMD:
        sys.path.insert(0, "/repo/research/performance-lab-v3/multi-instance")
        suite = runpy.run_path("/opt/luminor-rc1/exercise.py")
        backend = suite["SystemdLab"]()
        Path("/var/lib/luminor-rc1-lab/generations").symlink_to(EVIDENCE / "generations-proof/generations")
        origins = set()
        spool_start = suite["rc1_systemd"].cdr_spool_priority() if CDR_SPOOL.is_file() else None
        backend.select(ids["1"])
        backend.start_closed(ids["1"])
        backend.open(ids["1"])
        suite["smoke"]("admin-baseline", backend.validate(ids["1"])[1], origins)
        if Path("/opt/luminor-rc1/rc1-lab.deb").is_file():
            result = subprocess.run(["dpkg", "--purge", PACKAGE],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20)
            (EVIDENCE / "package-remove-active.log").write_bytes(result.stdout)
            assert result.returncode != 0 and "ainda está em uso".encode() in result.stdout
            assert backend.selected() == ids["1"]
            suite["smoke"]("admin-baseline-after-remove-denied", backend.validate(ids["1"])[1], origins)
        Path("/var/lib/luminor-rc1-lab/managed-by-postgres").touch(mode=0o644, exist_ok=False)
        runtime = backend, suite, origins
    claim("baseline")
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
    runtime_result = None
    if SYSTEMD:
        pending, runtime_result = verify_runtime(admin, route, request, pending, ids, runtime)
    else:
        claim("candidate")
    row = sql("""
    SELECT u.username, d.status, d.validation_id, b.expected_active_deployment_id,
           b.previous_generation_sha256, b.target_generation_sha256
    FROM luminor.configuration_rc1_deployments b
    JOIN luminor.configuration_deployments d ON d.id=b.deployment_id
    JOIN luminor.users u ON u.id=d.actor_id WHERE d.id=:'id';
    """, id=pending["id"])
    publish_state = "applied" if SYSTEMD else "applying"
    assert row.split("|") == ["admin", publish_state, str(newer["id"]), str(baseline["id"]), ids["1"], ids["4"]]
    if not SYSTEMD:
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
    if SYSTEMD:
        applied = runtime_executor("apply")
        assert applied["deployment_id"] == rollback["id"] and applied["status"] == "applied"
        assert deployment_status(rollback["id"]) == "applied" and backend.selected() == ids["1"]
        suite["smoke"]("admin-rollback", backend.validate(ids["1"])[1], origins)
        Path("/var/lib/luminor-rc1-lab/managed-by-postgres").unlink()
        runtime_result["drain"] = backend.quiesce(ids["1"])
        runtime_result["teardown"] = backend.stop(ids["1"])
        runtime_result["cdr"] = suite["cdr_proof"](origins)
        if spool_start is not None:
            cdr = cdr_spool_projection(origins if LOAD_C1640 else None)
            cdr["priority"] = {"startup": spool_start, "candidate": runtime_result.pop("candidate_spool_priority"),
                               "final": suite["rc1_systemd"].cdr_spool_priority()}
            if any(p["identity"] != spool_start["identity"] for p in cdr["priority"].values()):
                raise RuntimeError("a unidade CDR reiniciou durante a troca ou retorno")
            runtime_result["cdr_spool"] = cdr
    else:
        claim("rollback")
    (EVIDENCE / "queue-result.json").write_text(json.dumps({
        "status": "PASS", "deployment_id": pending["id"], "validation_id": newer["id"], "active_id": baseline["id"],
        "actor": "admin", "generations": ids, "publish_status": publish_state,
        "rollback_id": rollback["id"], "rollback_validation_id": renewed["id"],
        "runtime_completion": "systemd" if SYSTEMD else "fixture_simulated",
        "runtime_evidence": runtime_result,
    }, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
