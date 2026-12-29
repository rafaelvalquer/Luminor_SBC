"""Prove the systemd switch and readiness-failure compensation with G.729 media."""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import runpy
import sys


FIXTURE = Path("/opt/luminor-rc1")
PROOF = Path("/proof")
sys.path[:0] = [str(FIXTURE / "repo/research/performance-lab-v3/multi-instance"),
               str(FIXTURE / "repo/benchmarks/capacity-cps10/generator"), str(FIXTURE / "repo/lab")]

from bridge_config import QUAD_PEERS
from media import ensure_g729
from p4_cdr import parse_journal
from rc1_admission import refuse_startup_invite
from rc1_systemd import RUNTIME, STATE, SystemdLab, guest_guard, systemctl
from rc1_transition import Transition, atomic_json
import ng


def smoke(name, rows, origins):
    suite = runpy.run_path(str(FIXTURE / "repo/lab/check-p2-deferred-reinvite-sip.py"))
    width = suite["WIDTH"]
    encoded = [ensure_g729(PROOF / f"{frequency}.g729", RUNTIME / "lab-bcg729.so",
                           frequency, 0.20, exact_rtp_packets=width).read_bytes() for frequency in (440, 660)]

    class G729Call(suite["Call"]):
        def payload(self, side, sequence):
            index = (sequence - 1000) % width * 20
            return encoded[side][index:index + 20]

    result = []
    for index, row in enumerate(rows):
        uac, uas, number = QUAD_PEERS[index]
        port = row["ng_port"]
        with ExitStack() as stack:
            call = G729Call(stack, (uac, uas), inventory=lambda: ng.list_calls(port=port)["calls"])
            caller = call.legs[0]
            caller.uri = f"sip:{number}@192.168.56.20:5060"
            caller.destination = f"<{caller.uri}>"
            call.setup("G729")
            call.sample(name)
            if call.received[name] != [width, width]:
                raise RuntimeError(f"RTP bidirecional incompleto em {name}, NG {port}")
            call.hangup()
            origins.add(hashlib.sha256(caller.call_id.encode("ascii")).hexdigest())
            result.append({"ng_port": port, "rtp_packets": call.received[name]})
    return result


def cdr_proof(origins):
    raw = (PROOF / "cdr/calls.log").read_bytes()
    _, rows = parse_journal(raw)
    recorded = {}
    for row in rows:
        recorded.setdefault(row["origin"], []).append((row["attempt"], row["phase"], row["sip_response"]))
    if set(recorded) != origins:
        raise RuntimeError("origens SIP divergem do journal CDR após as transições")
    phases = {(0, "cdr.started", None), (0, "cdr.answered", 200), (0, "cdr.ended", 200),
              (1, "cdr.started", None), (1, "cdr.ended", 200)}
    if any(len(events) != len(phases) or set(events) != phases for events in recorded.values()):
        raise RuntimeError("journal CDR incompleto após as transições")
    return {"origins": len(origins), "records": len(rows), "sha256": hashlib.sha256(raw).hexdigest()}


def main():
    guest_guard()
    backend = SystemdLab()
    controller = Transition(STATE, backend)
    ids = json.loads((FIXTURE / "revisions.json").read_bytes())
    old, new = ids["1"], ids["4"]
    _, old_rows = backend.validate(old)
    _, new_rows = backend.validate(new)
    backend.select(old)
    backend.start_closed(old)
    refuse_startup_invite(QUAD_PEERS[0][0], QUAD_PEERS[0][2])
    backend.open(old)
    origins = set()
    result = {"initial_1x4": smoke("initial", old_rows, origins)}
    fault = Path("/run/systemd/system/luminor-rc1-lab-media@53.service.d")
    fault.mkdir()
    override = fault / "failure.conf"
    override.write_text("[Service]\nExecStartPre=/bin/false\n")
    systemctl("daemon-reload")
    try:
        compensation = controller.switch(new)
        if (compensation["status"] != "restored" or backend.selected() != old
                or not any(e["effect"] == "start_closed" and e["generation"] == new and not e["confirmed"]
                           for e in compensation["events"])):
            raise RuntimeError("falha de set não levou à restauração de 1×4")
        result["compensation"] = compensation
        result["restored_1x4"] = smoke("restored", old_rows, origins)
    finally:
        override.unlink()
        fault.rmdir()
        systemctl("daemon-reload")
    applied = controller.switch(new)
    if applied["status"] != "applied":
        raise RuntimeError(f"ativação saudável falhou: {applied.get('failure')}")
    result["applied"] = applied
    result["active_4x1"] = smoke("active", new_rows, origins)
    rollback = controller.switch(old)
    if rollback["status"] != "applied":
        raise RuntimeError(f"retorno explícito falhou: {rollback.get('failure')}")
    result["returned_1x4"] = smoke("returned", old_rows, origins)
    result["rollback"] = rollback
    result["final_drain"] = backend.quiesce(old)
    result["final_stop"] = backend.stop(old)
    result["cdr"] = cdr_proof(origins)
    result["status"] = "PASS"
    atomic_json(PROOF / "transition-result.json", result)


if __name__ == "__main__":
    main()
