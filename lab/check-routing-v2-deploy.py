#!/usr/bin/env python3
"""Publish two persisted revisions through systemd and verify SIP/RTP before and after rollback."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from prometheus_ingestion import verify_prometheus_ingestion


class UnexpectedStatus(RuntimeError):
    def __init__(self, method, path, status, expected):
        super().__init__(f"{method} {path}: HTTP {status}, expected {expected}")
        self.status = status


def call(method, path, expected, payload=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    connection = HTTPConnection("127.0.0.1", 8080, timeout=8)
    try:
        connection.request(method, "/api/v1/" + path, json.dumps(payload) if payload is not None else None, headers)
        response = connection.getresponse()
        body = response.read()
        if response.status != expected:
            raise UnexpectedStatus(method, path, response.status, expected)
        return json.loads(body) if body else None
    finally:
        connection.close()


def draft(profile, description, token):
    revision = call("POST", "config/drafts", 201, {"profile": profile, "description": description}, token)
    verdict = call("POST", "config/validate", 200, {"revision_id": revision["id"]}, token)
    assert verdict["result"] == "approved", verdict
    return revision


def publish(operation, revision, active, executor, configuration, token, requested=None):
    expected = active["id"] if active else 0
    if requested is None:
        requested = call("POST", "config/" + operation, 202, {
            "revision_id": revision["id"], "restart_authorized": True, "expected_active_deployment_id": expected,
        }, token)
    assert requested["operation"] == operation and requested["revision_id"] == revision["id"], requested
    assert requested["status"] == "pending", requested
    queued = call("GET", "config/deployments", 200, token=token)
    assert queued["latest"]["id"] == requested["id"] and queued["latest"]["status"] == "pending", queued
    assert queued["active"] == active, queued
    subprocess.run(["systemctl", "start", executor], check=True, timeout=180)
    state = call("GET", "config/deployments", 200, token=token)
    applied = call("GET", f"config/deployments/{requested['id']}", 200, token=token)
    assert state == {"active": applied, "latest": applied}, state
    assert applied["status"] == "applied" and applied["revision_id"] == revision["id"], applied
    assert applied.get("previous_revision_id") == (active["revision_id"] if active else None), applied
    assert hashlib.sha256(configuration.read_bytes()).hexdigest() == revision["opensips_sha256"], applied
    print(f"PASS {operation}: deployment {applied['id']}, revision {revision['id']}, {revision['opensips_sha256']}", flush=True)
    return applied


def wait_for_browser_request(active, token):
    until = time.monotonic() + 120
    while time.monotonic() < until:
        state = call("GET", "config/deployments", 200, token=token)
        assert state["active"] == active, state
        if state["latest"]["id"] != active["id"]:
            return state["latest"]
        time.sleep(.25)
    raise RuntimeError("No browser deployment request received")


def parse_media_metrics(body):
    prefix = "luminor_sbc_rtpengine_"
    counters = {"relayed_packets_total", "relay_errors_total", "rejected_sessions_total"}
    values = {}
    primary = {}
    standard = {}
    for line in body.decode("ascii").splitlines():
        if not line or line.startswith("#"):
            continue
        series, sample = line.split()
        assert series.startswith(prefix), line
        name, _, labels = series.removeprefix(prefix).partition("{")
        value = int(sample)
        assert name and value >= 0, line
        if "{" not in series:
            assert name not in values, line
            values[name] = value
            continue
        assert name in counters and labels in ('relay="primary"}', 'relay="standard"}'), line
        relay = primary if labels == 'relay="primary"}' else standard
        assert name not in relay, line
        relay[name] = value
    if primary or standard:
        assert primary.keys() == standard.keys() == counters
        assert not counters.intersection(values)
        # The Console stream exposes the primary counters and the combined gauges.
        values.update(primary)
    return values


def media_metrics(token, expected=200):
    connection = HTTPConnection("127.0.0.1", 8080, timeout=6)
    try:
        headers = {"Authorization": "Bearer " + token} if token else {}
        connection.request("GET", "/api/v1/media/metrics", headers=headers)
        response = connection.getresponse()
        body = response.read()
        assert response.status == expected, response.status
        if expected != 200:
            return None
        assert response.getheader("Content-Type").startswith("text/plain; version=0.0.4")
        assert response.getheader("Cache-Control") == "no-store"
        return parse_media_metrics(body)
    finally:
        connection.close()


def named_metrics(scope, token, expected=200):
    headers = {"Authorization": "Bearer " + token} if token else {}
    connection = HTTPConnection("127.0.0.1", 8080, timeout=6)
    try:
        connection.request("GET", f"/api/v1/{scope}/metrics", headers=headers)
        response = connection.getresponse()
        body = response.read()
        assert response.status == expected, response.status
        if expected != 200:
            return None
        assert response.getheader("Content-Type").startswith("text/plain; version=0.0.4")
        assert response.getheader("Cache-Control") == "no-store"
        return {key: int(value) for key, value in (line.rsplit(" ", 1)
                for line in body.decode("utf-8").splitlines() if not line.startswith("#"))}
    finally:
        connection.close()


def check_linux_sample(before, after, out):
    prefix = "luminor_sbc_linux_"
    memory_total = next(int(line.split()[1]) * 1024 for line in Path("/proc/meminfo").read_text().splitlines()
                        if line.startswith("MemTotal:"))
    for sample in (before, after):
        assert sample[prefix + "memory_total_bytes"] == memory_total, sample
        assert 0 < sample[prefix + "memory_available_bytes"] <= memory_total, sample
        interfaces = {key.split('"')[1] for key in sample if key.startswith(prefix + "network_bytes_total{")}
        assert interfaces == {"lo"}, interfaces
    idle = prefix + 'cpu_ticks_total{mode="idle"}'
    assert after[idle] > before[idle], (before, after)
    for direction in ("receive", "transmit"):
        key = prefix + f'network_bytes_total{{interface="lo",direction="{direction}"}}'
        assert after[key] > before[key], (before, after)
    (out / "linux-statistics.json").write_text(json.dumps({"before": before, "after": after}, indent=2) + "\n")
    print("PASS: Linux CPU and loopback counters advanced, memory matched /proc/meminfo", flush=True)


def signaling_invocation():
    invocation = subprocess.check_output([
        "systemctl", "show", "luminor-sbc-signaling.service", "-p", "InvocationID", "--value",
    ], text=True, timeout=5).strip()
    assert len(invocation) == 32 and int(invocation, 16), invocation
    return invocation


def wait_for_sip_exporter():
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        peer = HTTPConnection("127.0.0.1", 18888, timeout=1)
        try:
            peer.request("GET", "/metrics")
            if peer.getresponse().status == 200:
                return
        except OSError:
            pass
        finally:
            peer.close()
        time.sleep(.1)
    raise RuntimeError("OpenSIPS exporter did not become ready")


def check_collection_sip_recovery(observe, out):
    unit = "luminor-sbc-signaling.service"
    namespace = subprocess.check_output([
        "systemctl", "show", unit, "-p", "NetworkNamespacePath", "--value",
    ], text=True, timeout=5).strip()
    work = Path(os.environ["LUMINOR_LAB_PROMETHEUS_WORK"])
    expected_namespace = Path("/run/netns") / work.name
    isolated_network = Path("/proc/self/ns/net").stat().st_ino
    if Path(namespace) != expected_namespace or expected_namespace.stat().st_ino != isolated_network:
        raise RuntimeError("Refusing to stop signaling outside the suite network namespace")
    pid = int(subprocess.check_output([
        "systemctl", "show", unit, "-p", "MainPID", "--value",
    ], text=True, timeout=5))
    if pid <= 1 or Path(f"/proc/{pid}/ns/net").stat().st_ino != isolated_network:
        raise RuntimeError("Refusing to stop signaling without a process in the suite namespace")
    before_invocation = signaling_invocation()

    before = observe(True)
    try:
        subprocess.run(["systemctl", "stop", unit], check=True, timeout=20)
        failed = observe(False, before)
    finally:
        subprocess.run(["systemctl", "start", unit], check=True, timeout=20)
    wait_for_sip_exporter()
    recovered = observe(True, failed)
    recovered_invocation = signaling_invocation()
    assert recovered_invocation != before_invocation
    (out / "collection-sip-recovery.json").write_text(json.dumps({
        "before": before, "failed": failed, "recovered": recovered,
        "invocations": [before_invocation, recovered_invocation],
    }, indent=2) + "\n")
    print("PASS: continuous Prometheus scrapes observed SIP up, down and recovered", flush=True)


def wait_for_media_metrics(token, sessions, deadline):
    while time.monotonic() < deadline:
        metrics = media_metrics(token)
        if metrics["sessions"] == sessions:
            return metrics
        time.sleep(.5)
    raise RuntimeError(f"RTPengine metrics did not reach {sessions} sessions")


@contextmanager
def open_media_stream(token, expected=200):
    connection = HTTPConnection("127.0.0.1", 8080, timeout=9)
    try:
        headers = {"Authorization": "Bearer " + token} if token else {}
        connection.request("GET", "/api/v1/media/metrics/stream", headers=headers)
        response = connection.getresponse()
        assert response.status == expected, response.status
        if expected == 200:
            assert response.getheader("Content-Type").startswith("text/event-stream")
            assert response.getheader("Cache-Control") == "no-store"
        yield response
    finally:
        connection.close()


def stream_event(response):
    name, data, separator = (response.readline(2048) for _ in range(3))
    assert name.startswith(b"event: ") and data.startswith(b"data: ") and separator == b"\n"
    return name[7:].decode("ascii").strip(), json.loads(data[6:])


def wait_for_stream_sample(response, sessions):
    deadline = time.monotonic() + 9
    while time.monotonic() < deadline:
        event, sample = stream_event(response)
        assert event == "statistics", (event, sample)
        if sample["sessions"] == sessions:
            return sample
    raise RuntimeError(f"RTPengine stream did not reach {sessions} sessions")


def wire_call(directory, address, uri, from_user, *, group_media=False, metrics_token=None, use_stream=False):
    lab = Path(__file__).resolve().parent
    env = {key: value for key, value in os.environ.items() if not key.startswith("LUMINOR_LAB_")}
    scenario = []
    if group_media or metrics_token:
        template = (lab / "sipp" / "p0-uac.xml").read_text()
    if group_media:
        offer = " RTP/AVP 8\na=rtpmap:8 PCMA/8000\n"
        assert template.count(offer) == 1
        template = template.replace(offer, " RTP/AVP 8 0\na=rtpmap:8 PCMA/8000\na=rtpmap:0 PCMU/8000\n")
    if metrics_token:
        pause = '<pause milliseconds="5500"/>'
        assert template.count(pause) == 1
        template = template.replace(pause, '<pause milliseconds="11000"/>')
    if group_media or metrics_token:
        source = directory.with_suffix(".xml")
        source.write_text(template)
        scenario = [str(source)]
    command = ["bash", str(lab / "sipp" / "verify-published-call.sh"), str(directory),
               "192.168.56.20", "7000", address, *scenario]
    with directory.with_suffix(".log").open("w") as log:
        options = dict(stdout=log, stderr=subprocess.STDOUT, check=True, env=env, timeout=80)
        if use_stream:
            with open_media_stream(metrics_token) as response, ThreadPoolExecutor(max_workers=1) as pool:
                idle = wait_for_stream_sample(response, 0)
                call_result = pool.submit(subprocess.run, command, **options)
                active = wait_for_stream_sample(response, 1)
                call_result.result()
                finished = wait_for_stream_sample(response, 0)
            assert active["transcoded_media"] == 0
            assert finished["relayed_packets"] > idle["relayed_packets"], finished
            (directory / "media-stream.json").write_text(json.dumps({
                "idle": idle, "active": active, "finished": finished,
            }, indent=2) + "\n")
            print("PASS: RTPengine SSE followed 0 → 1 → 0 and packet counter advanced", flush=True)
        elif metrics_token:
            idle = wait_for_media_metrics(metrics_token, 0, time.monotonic() + 8)
            with ThreadPoolExecutor(max_workers=1) as pool:
                call_result = pool.submit(subprocess.run, command, **options)
                active = wait_for_media_metrics(metrics_token, 1, time.monotonic() + 10)
                call_result.result()
            finished = wait_for_media_metrics(metrics_token, 0, time.monotonic() + 8)
            assert active["transcoded_media"] == 0
            assert finished["relayed_packets_total"] > idle["relayed_packets_total"], finished
            (directory / "metrics.json").write_text(json.dumps({
                "idle": idle, "active": active, "finished": finished,
            }, indent=2) + "\n")
            print("PASS: authenticated RTPengine metrics followed 0 → 1 → 0 and packet counter advanced", flush=True)
        else:
            subprocess.run(command, **options)
    pcap = directory / "call.pcap"
    with (directory / "sip-setup.log").open("w") as log:
        subprocess.run([sys.executable, str(lab / "sipp" / "check-sip-dialogs.py"), str(pcap),
                        "--uas", address, "--setup-json", str(directory / "sip-setup.json")],
                       check=True, timeout=15, stdout=log, stderr=subprocess.STDOUT)
    rows = subprocess.check_output([
        "tshark", "-r", str(pcap), "-Y", 'ip.src == 192.168.56.20 && sip.Method == "INVITE"',
        "-T", "fields", "-e", "ip.dst", "-e", "sip.r-uri", "-e", "sip.from.user",
    ], text=True, timeout=15).splitlines()
    assert set(rows) == {f"{address}\t{uri}\t{from_user}"}, rows
    counts = directory.with_suffix(".log").read_text()
    for direction in ("uac", "uas"):
        assert f"received-{direction}.wav: 200 packets, 0 duplicates, 0 missing samples" in counts, direction
    sessions = subprocess.check_output([sys.executable, str(lab / "rtpengine_ng.py"), "list"],
                                       text=True, timeout=10)
    assert json.loads(sessions)["calls"] == [], sessions
    (directory / "sessions-after.json").write_text(sessions)
    (directory / "sip-numbers.tsv").write_text("\n".join(rows) + "\n")
    if group_media:
        payloads = {}
        for source, name, expected in (("192.168.56.10", "ingress", [8, 0]), ("192.168.56.20", "egress", [8])):
            offers = subprocess.check_output([
                "tshark", "-r", str(pcap), "-Y", f'ip.src == {source} && sip.Method == "INVITE"',
                "-T", "fields", "-e", "udp.payload",
            ], text=True, timeout=15).splitlines()
            assert offers, name
            for offer in offers:
                audio, = (line for line in bytes.fromhex(offer).splitlines() if line.startswith(b"m=audio "))
                payloads[name] = [int(payload) for payload in audio.split()[3:]]
                assert payloads[name] == expected, payloads
        (directory / "sip-codecs.json").write_text(json.dumps(payloads) + "\n")
    print(f"PASS SIP {directory.name}: {uri} / A={from_user} / 200 PCMA por ponta / zero sessões", flush=True)


def v2_profile(legacy):
    return {
        **{key: value for key, value in legacy.items() if key not in {"routes", "trunks"}},
        "trunks": [
            {**trunk, "caller_id": {"allowed": ["6000", "6100"]}} if trunk["id"] == "pbx" else trunk
            for trunk in legacy["trunks"]
        ],
        "media_profiles": {"plain": {"caller": "rtp", "callee": "rtp"}},
        "egress_number_policies": {"operator_b": {
            "a": {"mode": "compose", "manipulation": {"kind": "replace_prefix", "prefix": "62", "value": "61"}},
            "b": {"mode": "replace", "manipulation": {"source": "original", "kind": "affix",
                                                    "strip": 0, "prepend": "9", "append": ""}},
        }},
        "routing_v2": {"routes": [{
            "id": "publish-ab", "name": "SIP systemd validation", "description": "", "enabled": True,
            "priority": 10, "period": {}, "direction": "outbound", "inbound": "pbx",
            "target": {"trunk": "operator_b"}, "media_profile": "plain",
            "a": {"filter": {"source": "original", "kind": "exact", "value": "6000"},
                  "manipulation": {"source": "original", "kind": "replace", "value": "6200"}},
            "b": {"filter": {"source": "original", "kind": "exact", "value": "7000"},
                  "manipulation": {"source": "original", "kind": "affix", "strip": 0, "prepend": "8", "append": ""}},
        }]},
    }


def ere_profile(legacy):
    profile = v2_profile(legacy)
    profile["routing_v2"]["routes"][0]["b"] = {
        "filter": {"source": "original", "kind": "regex", "pattern": "^7[0-9]{3}$"},
        "manipulation": {"source": "original", "kind": "regex", "expression": "/^(7[0-9]{3})$/8$1/"},
    }
    profile["egress_number_policies"]["operator_b"]["b"]["manipulation"] = {
        "source": "original", "kind": "regex", "expression": "/^(7[0-9]{3})$/9$1/",
    }
    return profile


def reject_invalid_draft(profile, description, expected_field, active, token, configuration):
    versions = call("GET", "config/versions", 200, token=token)
    before = configuration.read_bytes()
    units = ["luminor-sbc-signaling.service", "luminor-sbc-media.service"]
    command = ["systemctl", "show", "--property=InvocationID,MainPID", *units]
    generations = subprocess.check_output(command, text=True, timeout=5)
    rejected = call("POST", "config/drafts", 422, {"profile": profile, "description": description}, token)
    fields = [diagnostic["field"] for diagnostic in rejected["diagnostics"]]
    assert fields == [expected_field], rejected
    assert call("GET", "config/versions", 200, token=token) == versions
    assert call("GET", "config/deployments", 200, token=token) == {"active": active, "latest": active}
    assert configuration.read_bytes() == before
    assert subprocess.check_output(command, text=True, timeout=5) == generations
    print(f"PASS: {description} rejected at {expected_field}, with active artifact and engines preserved", flush=True)


def group_media_profile(legacy):
    profile = v2_profile(legacy)
    base = profile["media_profiles"]["plain"]
    base["allowed_codecs"] = ["PCMA", "PCMU"]
    profile["media_profiles"]["pcma"] = {**base, "allowed_codecs": ["PCMA"]}
    ingress = next(trunk for trunk in profile["trunks"] if trunk["id"] == "pbx")
    ingress["caller_id"]["allowed"].append("6200")
    profile["route_groups"] = {"tariff-media": {
        "strategy": "least_cost", "currency": "BRL",
        "members": [
            {"trunk": "operator_a", "priority": 10, "cost_micros_per_minute": 20},
            {"trunk": "operator_b", "priority": 0, "cost_micros_per_minute": 30, "media_profile": "pcma",
             "tariffs": [{"prefix": "7", "cost_micros_per_minute": 10,
                          "valid_from": "2020-01-01T00:00:00Z", "valid_until": "2037-01-01T00:00:00Z"}]},
        ],
    }}
    profile["routing_v2"]["routes"][0]["target"] = {"group": "tariff-media"}
    return profile


def retry_profile(legacy):
    profile = v2_profile(legacy)
    profile["trunks"][0]["caller_id"]["allowed"].extend(["6200", "6300"])
    profile["trunks"].append({"id": "operator_c", "direction": "outbound", "address": "192.168.56.32", "port": 5060})
    members = [{"trunk": f"operator_{name}", "priority": index, "cost_micros_per_minute": 20 + index}
               for index, name in enumerate("abc", 1)]
    profile["route_groups"] = {
        "retry": {"strategy": "priority", "currency": "BRL", "members": members,
                  "failover": {"retries": 2, "responses": [503]}},
    }
    profile["routing_v2"]["routes"][0]["target"] = {"group": "retry"}
    profile["egress_number_policies"]["operator_c"] = {
        "a": {"mode": "compose", "manipulation": {"kind": "replace_prefix", "prefix": "62", "value": "63"}},
        "b": {"mode": "replace", "manipulation": {"source": "original", "kind": "affix",
                                                    "strip": 0, "prepend": "7", "append": ""}},
    }
    return profile


def signaling_generation(manifest):
    pid = int(subprocess.check_output([
        "systemctl", "show", "luminor-sbc-signaling.service", "--property=MainPID", "--value",
    ], text=True, timeout=10))
    assert pid > 0, pid
    actual = set()
    for line in Path(f"/proc/{pid}/maps").read_text().splitlines():
        parts = line.split(maxsplit=5)
        if len(parts) == 6:
            actual.add((parts[3], int(parts[4]), Path(parts[5]).name))
    for line in manifest.read_text().splitlines():
        name = line.split()[1]
        module = (manifest.parent / "opensips" / "modules" / name).stat()
        device = f"{os.major(module.st_dev):02x}:{os.minor(module.st_dev):02x}"
        assert (device, module.st_ino, name) in actual, (pid, name)
    return pid


def draft_with_compatibility_check(legacy, active, token, configuration, manifest):
    revision = call("POST", "config/drafts", 201, {
        "profile": retry_profile(legacy), "description": "Routing V2 Caller ID by retry",
    }, token)
    generation = signaling_generation(manifest)
    before = configuration.read_bytes()
    unavailable = manifest.with_suffix(".unavailable")
    manifest.rename(unavailable)
    try:
        denied = call("POST", "config/validate", 503, {"revision_id": revision["id"]}, token)
        assert denied["result"] == "unavailable", denied
        state = call("GET", "config/deployments", 200, token=token)
        assert state == {"active": active, "latest": active}, state
        assert configuration.read_bytes() == before
        assert (Path(f"/proc/{generation}") / "stat").is_file()
    finally:
        unavailable.rename(manifest)
    assert signaling_generation(manifest) == generation
    verdict = call("POST", "config/validate", 200, {"revision_id": revision["id"]}, token)
    assert verdict["result"] == "approved", verdict
    return revision, generation


def main():
    fixture, configuration, executor, out, *retry = sys.argv[1:]
    manifest = Path(retry[0]) if retry else None
    browser = os.environ.get("LUMINOR_LAB_SYSTEMD_BROWSER") == "1"
    ere = os.environ.get("LUMINOR_LAB_SYSTEMD_ERE") == "1"
    group_media = os.environ.get("LUMINOR_LAB_SYSTEMD_GROUP_MEDIA") == "1"
    stream = os.environ.get("LUMINOR_LAB_SYSTEMD_MEDIA_STREAM") == "1"
    use_collector = os.environ.get("LUMINOR_LAB_SYSTEMD_METRICS_CREDENTIAL") == "1"
    use_sip_exporter = bool(os.environ.get("LUMINOR_LAB_SYSTEMD_SIP_EXPORTER_DEB_DIR"))
    use_sip_intake = os.environ.get("LUMINOR_LAB_SYSTEMD_SIP_INTAKE") == "1"
    prometheus_bin = os.environ.get("LUMINOR_LAB_SYSTEMD_PROMETHEUS_BIN_DIR")
    metrics = use_collector or stream or os.environ.get("LUMINOR_LAB_SYSTEMD_MEDIA_METRICS") == "1"
    if sum((browser, ere, group_media, manifest is not None)) > 1:
        raise SystemExit("Select one isolated systemd executor scenario")
    out = Path(out)
    configuration = Path(configuration)
    legacy = json.loads(Path(fixture).read_text(encoding="utf-8"))
    assert legacy["listener"] == "192.168.56.20"
    password = sys.stdin.readline().rstrip("\r\n")
    if not password:
        raise SystemExit("Provide the disposable administrator password on stdin.")
    collector = sys.stdin.readline().rstrip("\r\n") if use_collector else None
    linux_collector = sys.stdin.readline().rstrip("\r\n") if use_collector else None
    sip_collector = sys.stdin.readline().rstrip("\r\n") if use_sip_exporter else None
    use_collection = os.environ.get("LUMINOR_LAB_SYSTEMD_COLLECTION_METRICS") == "1"
    collection_collector = sys.stdin.readline().rstrip("\r\n") if use_collection else None
    if use_collection and not (use_collector and prometheus_bin and collection_collector):
        raise SystemExit("Provide the disposable diagnostics collector credential and Prometheus.")
    if use_collector and not (collector and linux_collector):
        raise SystemExit("Provide both disposable collector credentials on stdin.")
    if use_sip_exporter and not sip_collector:
        raise SystemExit("Provide the disposable SIP collector credential on stdin.")
    token = call("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
    revoked = False
    try:
        if metrics:
            media_metrics(None, 401)
        if collector:
            incorrect = collector[:-1] + ("1" if collector.endswith("0") else "0")
            media_metrics(incorrect, 401)
            with open_media_stream(collector, 401):
                pass
            for path in ("media/sessions", "network/interfaces", "config/versions"):
                call("GET", path, 401, token=collector)
            call("POST", "auth/logout", 401, token=collector)
            named_metrics("system", None, 401)
            named_metrics("system", collector, 401)
            media_metrics(linux_collector, 401)
            call("GET", "network/interfaces", 401, token=linux_collector)
            named_metrics("system", token)
            linux_before = named_metrics("system", linux_collector)
        if sip_collector:
            named_metrics("sip", None, 401)
            named_metrics("sip", collector, 401)
            named_metrics("sip", linux_collector, 401)
            named_metrics("system", sip_collector, 401)
            media_metrics(sip_collector, 401)
        if collection_collector:
            collection = "system/collection"
            for unrelated in (None, collector, linux_collector, sip_collector):
                named_metrics(collection, unrelated, 401)
            named_metrics(collection, token)
            named_metrics(collection, collection_collector)
            for scope in ("media", "system", "sip"):
                named_metrics(scope, collection_collector, 401)
        if stream:
            with open_media_stream(None, 401):
                pass
        baseline = draft(legacy, "Routing V2 systemd baseline", token)
        baseline_decision = call("POST", "routing/simulate", 200, {
            "revision_id": baseline["id"], "inbound": "pbx", "number": "7000",
        }, token)["decision"]
        assert baseline_decision["artifact_sha256"] == baseline["opensips_sha256"]
        assert baseline_decision["selected"]["uri"] == "sip:7000@192.168.56.30:5060"
        applied_base = publish("publish", baseline, None, executor, configuration, token)
        if sip_collector:
            sip_baseline_invocation = signaling_invocation()
            wait_for_sip_exporter()
            sip_before = named_metrics("sip", sip_collector)
            assert sip_before["luminor_sbc_sip_tm_transactions_2xx_total"] == 0, sip_before
        wire_call(out / "baseline", "192.168.56.30", baseline_decision["selected"]["uri"], "6000",
                  metrics_token=token if metrics else None, use_stream=stream)
        if sip_collector:
            sip_after = named_metrics("sip", sip_collector)
            keys = ("uas_transactions_total", "uac_transactions_total", "transactions_2xx_total")
            assert tuple(sip_after["luminor_sbc_sip_tm_" + key] for key in keys) == (2, 3, 4), sip_after
            if use_sip_intake:
                core = "luminor_sbc_sip_core_"
                for series in ("requests_received_total", "replies_received_total"):
                    assert sip_after[core + series] > sip_before[core + series], sip_after
                # The B2BUA handles the in-dialog ACK and BYE before the main route.
                stopped = core + "requests_dropped_total"
                assert sip_after[stopped] - sip_before[stopped] == 2, (sip_before, sip_after)
                for series in ("replies_dropped_total", "requests_errors_total", "replies_errors_total"):
                    assert sip_after[core + series] == sip_before[core + series], (sip_before, sip_after)
                assert sip_after["luminor_sbc_sip_net_waiting_udp_bytes"] >= 0, sip_after
                assert len(sip_after) == 17, sip_after
            else:
                assert len(sip_after) == 10 and all(name.startswith("luminor_sbc_sip_tm_") for name in sip_after), sip_after
            sockets = subprocess.check_output(["ss", "-Hltn", "sport = :18888"], text=True, timeout=5)
            assert [line.split()[3] for line in sockets.splitlines()] == ["127.0.0.1:18888"], sockets
            assert 'modparam("prometheus",' not in configuration.read_text()
            for path in ("/", "/mi"):
                peer = HTTPConnection("127.0.0.1", 18888, timeout=2)
                try:
                    peer.request("GET", path)
                    assert peer.getresponse().status == 400, path
                finally:
                    peer.close()
            (out / "sip-exporter.json").write_text(json.dumps({"before": sip_before, "after": sip_after}, indent=2) + "\n")
            print("PASS: packaged OpenSIPS exported only the SIP metrics in the isolated loopback", flush=True)
        if collector:
            def sip_recovery(observe):
                check_collection_sip_recovery(observe, out)

            ingestion = (verify_prometheus_ingestion(Path(prometheus_bin), Path(os.environ["LUMINOR_LAB_PROMETHEUS_WORK"]), out,
                                                     sip=bool(sip_collector), sip_intake=use_sip_intake,
                                                     collection=bool(collection_collector),
                                                     sip_recovery=sip_recovery if collection_collector and sip_collector
                                                     else None)
                         if prometheus_bin else nullcontext())
            with ingestion:
                wire_call(out / "collector", "192.168.56.30", baseline_decision["selected"]["uri"], "6000",
                          metrics_token=collector)
            check_linux_sample(linux_before, named_metrics("system", linux_collector), out)

        requested = None
        if browser:
            seed = draft(v2_profile(legacy), "Routing V2 browser source", token)
            requested = wait_for_browser_request(applied_base, token)
            candidate = call("GET", f"config/versions/{requested['revision_id']}", 200, token=token)
            assert candidate["id"] > seed["id"] and candidate["description"] == "Routing V2 browser draft", candidate
        elif ere:
            invalid = ere_profile(legacy)
            invalid["routing_v2"]["routes"][0]["b"]["filter"]["pattern"] = "^(7000$"
            reject_invalid_draft(invalid, "Invalid ERE", "routing_v2.routes[0].b.filter.pattern",
                                 applied_base, token, configuration)
            wire_call(out / "after-invalid", "192.168.56.30", baseline_decision["selected"]["uri"], "6000")
            candidate = draft(ere_profile(legacy), "Routing V2 systemd ERE candidate", token)
        elif group_media:
            invalid = group_media_profile(legacy)
            invalid["media_profiles"]["pcma"]["strict_rtp_payloads"] = True
            reject_invalid_draft(invalid, "Incompatible member media policy", "routing_v2.routes[0].media_profile",
                                 applied_base, token, configuration)
            candidate = draft(group_media_profile(legacy), "Routing V2 systemd group media candidate", token)
        elif manifest is None:
            candidate = draft(v2_profile(legacy), "Routing V2 systemd candidate", token)
        else:
            candidate, base_generation = draft_with_compatibility_check(legacy, applied_base, token, configuration, manifest)
        compare = call("GET", f"config/versions/{candidate['id']}/compare?base={baseline['id']}", 200, token=token)
        assert compare["restart_required"], compare
        decision = call("POST", "routing/simulate-v2", 200, {
            "revision_id": candidate["id"], "inbound": "pbx", "number_a": "6000", "number_b": "7000",
        }, token)["decision"]
        assert decision["selected"] == "publish-ab", decision
        assert decision["artifact_sha256"] == candidate["opensips_sha256"], decision
        assert decision["profile_sha256"] == candidate["profile_sha256"], decision
        expected = [("operator_b", "6100", "97000", "192.168.56.31")] if manifest is None else [
            ("operator_a", "6200", "87000", "192.168.56.30"),
            ("operator_b", "6100", "97000", "192.168.56.31"),
            ("operator_c", "6300", "77000", "192.168.56.32"),
        ]
        if browser:
            expected = [("operator_b", "6100", "967000", "192.168.56.31")]
        for attempt, (trunk, a, b, address) in zip(decision["attempts"], expected, strict=True):
            assert (attempt["outbound"], attempt["a"], attempt["b"]) == (trunk, a, b), attempt
            assert attempt["uri"] == f"sip:{b}@{address}:5060", attempt
            assert attempt["from"] == f"<sip:{a}@192.168.56.20>", attempt
        first_attempt = decision["attempts"][0]
        assert (decision["a"]["egress"], decision["b"]["egress"]) == (first_attempt["a"], first_attempt["b"]), decision
        if ere:
            filter_trace = {"side": "b", "stage": "filter", "expression": "^7[0-9]{3}$", "matched": True}
            assert decision["evaluations"] == [
                {"route_id": "publish-ab", "reason": "selected", "expressions": [filter_trace]},
            ], decision
            assert first_attempt["expressions"] == [
                filter_trace,
                {"side": "b", "stage": "egress", "expression": "/^(7[0-9]{3})$/9$1/", "matched": True},
            ], first_attempt
            discarded = call("POST", "routing/simulate-v2", 200, {
                "revision_id": candidate["id"], "inbound": "pbx", "number_a": "6000", "number_b": "8000",
            }, token)["decision"]
            assert discarded["selected"] is None and discarded["attempts"] == [], discarded
            assert discarded["evaluations"] == [{
                "route_id": "publish-ab", "reason": "number_b_mismatch",
                "expressions": [{**filter_trace, "matched": False}],
            }], discarded
            assert discarded["rejection"] == {"code": 404, "reason": "no_matching_route"}, discarded
            assert (discarded["profile_sha256"], discarded["artifact_sha256"]) == (
                candidate["profile_sha256"], candidate["opensips_sha256"],
            ), discarded
            (out / "routing-v2-discarded-decision.json").write_text(json.dumps(discarded, indent=2) + "\n")
        if group_media:
            assert decision["media_profile"] == "pcma" and decision["group"]["id"] == "tariff-media", decision
            assert decision["group"]["tariff"]["prefix"] == "7", decision
            expired = call("POST", "routing/simulate-v2", 200, {
                "revision_id": candidate["id"], "inbound": "pbx", "number_a": "6000", "number_b": "7000",
                "at": "2037-01-01T00:00:00Z",
            }, token)["decision"]
            attempt, = expired["attempts"]
            assert (attempt["outbound"], attempt["a"], attempt["b"], expired["media_profile"]) == (
                "operator_a", "6200", "87000", "plain",
            ), expired
            assert (expired["profile_sha256"], expired["artifact_sha256"]) == (
                candidate["profile_sha256"], candidate["opensips_sha256"],
            ), expired
            assert "tariff" not in expired["group"], expired
            (out / "routing-v2-expired-tariff-decision.json").write_text(json.dumps(expired, indent=2) + "\n")
        decision_file = out / "routing-v2-decision.json"
        decision_file.write_text(json.dumps(decision, indent=2) + "\n")
        sip_before_v2 = signaling_invocation() if sip_collector else None
        applied_v2 = publish("publish", candidate, applied_base, executor, configuration, token, requested)
        if sip_collector:
            sip_v2_invocation = signaling_invocation()
            assert sip_v2_invocation != sip_before_v2
        if manifest is None:
            wire_call(out / "candidate", "192.168.56.31", first_attempt["uri"], first_attempt["a"],
                      group_media=group_media)
        else:
            candidate_generation = signaling_generation(manifest)
            assert candidate_generation != base_generation
            script = Path(__file__).resolve().parent / "sipp" / "verify-published-retry.py"
            subprocess.run([sys.executable, str(script), str(out / "candidate"), "7000", str(decision_file)],
                           check=True, timeout=90)

        requested = None
        if browser:
            requested = wait_for_browser_request(applied_v2, token)
        else:
            stale = call("POST", "config/rollback", 409, {
                "revision_id": baseline["id"], "restart_authorized": True,
                "expected_active_deployment_id": applied_base["id"],
            }, token)
            assert stale["code"] == "active_deployment_changed", stale
        restored = publish("rollback", baseline, applied_v2, executor, configuration, token, requested)
        if sip_collector:
            sip_rollback_invocation = signaling_invocation()
            assert sip_rollback_invocation not in {sip_baseline_invocation, sip_v2_invocation}
            wait_for_sip_exporter()
            sip_restored = named_metrics("sip", sip_collector)
            assert sip_restored["luminor_sbc_sip_tm_transactions_2xx_total"] == 0, sip_restored
            (out / "sip-exporter-rollback.json").write_text(json.dumps({
                "invocations": [sip_baseline_invocation, sip_v2_invocation, sip_rollback_invocation],
                "before_restored_call": sip_restored,
            }, indent=2) + "\n")
        wire_call(out / "rollback", "192.168.56.30", baseline_decision["selected"]["uri"], "6000")
        if manifest is not None:
            rollback_generation = signaling_generation(manifest)
            assert rollback_generation not in {base_generation, candidate_generation}
            (out / "signaling-generations.json").write_text(json.dumps({
                "baseline": base_generation, "candidate": candidate_generation, "rollback": rollback_generation,
            }) + "\n")
        (out / "deployment-state.json").write_text(
            json.dumps({"baseline": applied_base, "candidate": applied_v2, "rollback": restored}, indent=2) + "\n")
        if stream:
            with open_media_stream(token) as response:
                wait_for_stream_sample(response, 0)
                call("POST", "auth/logout", 204, token=token)
                revoked = True
                event, _ = stream_event(response)
                assert event == "unauthorized", event
                assert response.read() == b""
            print("PASS: open SSE stream closed after revocation", flush=True)
    finally:
        if not revoked:
            call("POST", "auth/logout", 204, token=token)
    if metrics:
        media_metrics(token, 401)
        if collector:
            assert media_metrics(collector)["sessions"] == 0
            named_metrics("system", linux_collector)
            named_metrics("system", token, 401)
            if sip_collector:
                named_metrics("sip", sip_collector)
                named_metrics("sip", token, 401)
            if collection_collector:
                named_metrics("system/collection", collection_collector)
                named_metrics("system/collection", token, 401)
            print("PASS: systemd collector credential scrapes independently of user sessions", flush=True)
        viewer = call("POST", "auth/login", 200, {"username": "viewer", "password": password})["access_token"]
        try:
            media_metrics(viewer, 403)
            if collector:
                named_metrics("system", viewer, 403)
            if sip_collector:
                named_metrics("sip", viewer)
            if stream:
                with open_media_stream(viewer, 403):
                    pass
        finally:
            call("POST", "auth/logout", 204, token=viewer)
        print("PASS: media statistics denied without media:read or with a revoked session", flush=True)
    print("PASS: Draft, Validate, Compare, Publish, Verify and Rollback via real systemd", flush=True)


if __name__ == "__main__":
    def terminate(signum, _frame):
        raise SystemExit(128 + signum)

    if os.environ.get("LUMINOR_LAB_SYSTEMD_PROMETHEUS_BIN_DIR"):
        signal.signal(signal.SIGTERM, terminate)
        signal.signal(signal.SIGHUP, terminate)
    main()
