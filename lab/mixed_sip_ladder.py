"""Verify the SIP Ladder projection for the private mixed-media workload."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import re
import time


PROFILE_LEVELS = ("essential", "standard", "diagnostic")
TRACED_INGRESS = "pbx"
NODE = "fixture-node"
HEP_LISTENER = "127.0.0.1:9060"

MESSAGES = """
SELECT t.node, t.boot, t.id, t.partial, m.leg, m.direction, coalesce(m.attempt,0),
       m.method, coalesce(m.status,0), m.cseq, coalesce(m.diagnostic_transport,''),
       coalesce(m.diagnostic_sip_bytes,0)
FROM luminor.sip_trace t JOIN luminor.sip_trace_message m ON m.trace_id=t.id
"""
AUTHORIZED = """
SELECT a.node, a.boot, a.logical_call FROM luminor.call_routing_attempt a
JOIN luminor.commercial_session s USING (node, boot, logical_call)
WHERE a.attempt=1 AND a.facts->>'ingress'='pbx'
"""


def collector_command(binary, directory, level, sbc, seconds):
    command = [
        str(binary), "--listen", HEP_LISTENER, "--sip-listeners", f"{sbc}:5060",
        "--node", NODE, "--db-url-file", str(directory / "database.dsn"),
        "--observability-level", level,
    ]
    if level == "diagnostic":
        deadline = datetime.now(timezone.utc) + timedelta(seconds=seconds + 120)
        command.extend(("--diagnostic-until", deadline.strftime("%Y-%m-%dT%H:%M:%SZ")))
    return command


def wait_projection(process, database, calls):
    deadline = time.monotonic() + 15
    count = 0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("SIP Ladder collector exited before projection drained")
        count = int(database.query("SELECT count(*) FROM luminor.sip_trace_message"))
        if count >= 10 * calls:
            return
        time.sleep(.15)
    raise RuntimeError(f"SIP Ladder projection did not drain: {count}, need {10 * calls}")


def verify_projection(database, level, calls):
    trace_count = int(database.query("SELECT count(*) FROM luminor.sip_trace"))
    grouped = defaultdict(list)
    diagnostics = 0
    for row in database.query(MESSAGES).splitlines():
        node, boot, trace, partial, leg, direction, attempt, method, status, cseq, transport, size = row.split("|")
        if partial != "f" or node != NODE:
            raise RuntimeError("benchmark SIP Ladder contains a partial trace or foreign node")
        if level == "diagnostic":
            if transport != "udp" or int(size) <= 0:
                raise RuntimeError("benchmark Diagnostic message lacks UDP metadata")
            diagnostics += 1
        elif transport or size != "0":
            raise RuntimeError("benchmark persisted unexpected Diagnostic metadata")
        grouped[node, boot, trace].append((leg, direction, int(attempt), method, int(status), int(cseq)))
    if len(grouped) != calls or trace_count != calls:
        raise RuntimeError(f"unexpected benchmark SIP Ladder trace count: {trace_count}, expected {calls}")
    if not calls:
        return {"traces": 0, "messages": 0, "diagnostic_messages": 0}
    authorized = {tuple(row.split("|")) for row in database.query(AUTHORIZED).splitlines()}
    if set(grouped) != authorized:
        raise RuntimeError("benchmark SIP Ladder traces differ from the authorized inbound calls")
    for rows in grouped.values():
        for leg, request, response, attempt in (("ingress", "in", "out", 0), ("egress", "out", "in", 1)):
            events = Counter((direction, number, method, status)
                             for side, direction, number, method, status, _ in rows if side == leg)
            expected = Counter([(request, attempt, method, 0) for method in ("INVITE", "ACK", "BYE")]
                               + [(response, attempt, method, 200) for method in ("INVITE", "BYE")])
            if events != expected:
                raise RuntimeError(f"benchmark SIP Ladder message sequence differs on {leg}")
            sequences = {
                method: {cseq for side, _, _, actual, _, cseq in rows if side == leg and actual == method}
                for method in ("INVITE", "ACK", "BYE")
            }
            if sequences["INVITE"] != sequences["ACK"] or any(len(values) != 1 for values in sequences.values()):
                raise RuntimeError(f"benchmark SIP Ladder transaction CSeq differs on {leg}")
        if len(rows) != 10:
            raise RuntimeError("unexpected total SIP Ladder messages per call")
    return {"traces": trace_count, "messages": calls * 10, "diagnostic_messages": diagnostics}


def verify_counters(log, messages):
    reports = [line for line in log.read_text().splitlines() if " INFO SIP trace collector counters " in line]
    if not reports:
        raise RuntimeError("SIP Ladder collector counters were not reported at shutdown")
    counters = {name: int(value) for name, value in re.findall(r"\b(\w+)=(\d+)\b", reports[-1])}
    fields = ("invalid", "queue_full", "trace_limit", "identity_rejected",
              "persist_errors", "prune_errors", "pruned", "profile_skipped")
    if counters.get("stored") != messages or any(counters.get(name) != 0 for name in fields):
        raise RuntimeError(f"unexpected SIP Ladder collector counters: {counters}")
    return {key: counters[key] for key in ("stored", *fields)}
