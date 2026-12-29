"""Prove the systemd switch and readiness-failure compensation with G.729 media."""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import time


FIXTURE = Path("/opt/luminor-rc1")
PROOF = Path("/proof")
sys.path[:0] = [str(FIXTURE / "repo/research/performance-lab-v3/multi-instance"),
               str(FIXTURE / "repo/benchmarks/capacity-cps10/generator"), str(FIXTURE / "repo/lab")]
if (FIXTURE / "rc1-lab.deb").is_file():
    sys.path.insert(0, "/usr/lib/luminor-rc1-lab/repo/research/performance-lab-v3/multi-instance")

from bridge_config import QUAD_PEERS
from media import ensure_g729
from p4_cdr import parse_journal
from rc1_admission import refuse_startup_invite
from rc1_drain import require_drained
import rc1_systemd
from rc1_systemd import RUNTIME, STATE, SystemdLab, guest_guard, systemctl
from rc1_transition import Transition, atomic_json
import ng


def g729_calls():
    suite = runpy.run_path(str(FIXTURE / "repo/lab/check-p2-deferred-reinvite-sip.py"))
    width = suite["WIDTH"]
    encoded = [ensure_g729(PROOF / f"{frequency}.g729", RUNTIME / "lab-bcg729.so",
                           frequency, 0.20, exact_rtp_packets=width).read_bytes() for frequency in (440, 660)]

    class G729Call(suite["Call"]):
        def payload(self, side, sequence):
            index = (sequence - 1000) % width * 20
            return encoded[side][index:index + 20]

    return G729Call, width


def start_call(call_factory, stack, index, row):
    uac, uas, number = QUAD_PEERS[index]
    port = row["ng_port"]
    call = call_factory(stack, (uac, uas), inventory=lambda: ng.list_calls(port=port)["calls"])
    caller = call.legs[0]
    caller.uri = f"sip:{number}@192.168.56.20:5060"
    caller.destination = f"<{caller.uri}>"
    call.setup("G729")
    return call


def end_call(call, origins):
    call.hangup()
    origins.add(hashlib.sha256(call.legs[0].call_id.encode("ascii")).hexdigest())


def sample(call, width, name):
    call.sample(name)
    if call.received[name] != [width, width]:
        raise RuntimeError(f"RTP bidirecional incompleto em {name}")
    return call.received[name]


def smoke(name, rows, origins):
    call_factory, width = g729_calls()
    result = []
    for index, row in enumerate(rows):
        with ExitStack() as stack:
            call = start_call(call_factory, stack, index, row)
            result.append({"ng_port": row["ng_port"], "rtp_packets": sample(call, width, name)})
            end_call(call, origins)
    return result


def interrupt_after_open(revision):
    class InterruptedOpen(SystemdLab):
        def open(self, target):
            super().open(target)
            # Leave the durable open intent without a receipt, as on process loss.
            os._exit(77)

    Transition(STATE, InterruptedOpen()).switch(revision)
    raise RuntimeError("a interrupção não aconteceu após a abertura")


def recover_live_call(backend, controller, old, new, origins):
    interruption = subprocess.run(
        [sys.executable, "-B", str(Path(__file__).resolve()), "interrupt-open", new], timeout=110
    )
    if interruption.returncode != 77 or backend.selected() != new or backend.mi("read") != 1:
        raise RuntimeError("interrupção não deixou a geração candidata aberta")
    journal_path, journal = controller.pending()
    open_intent = {"effect": "open", "generation": new, "confirmed": False}
    if journal["previous"] != old or journal["events"][-1] != open_intent:
        raise RuntimeError("diário não preservou a intenção de abertura sem confirmação")

    base, rows = backend.validate(new)
    call_factory, width = g729_calls()
    with ExitStack() as stack:
        call = start_call(call_factory, stack, 0, rows[0])
        initial = sample(call, width, "before-recovery")
        active = backend.ready(base, rows)
        log = PROOF / "live-recovery.log"
        with log.open("x") as stderr, subprocess.Popen(
            [sys.executable, "-B", rc1_systemd.__file__, "recover"],
            text=True, stdout=subprocess.PIPE, stderr=stderr
        ) as recovery:
            try:
                deadline = time.monotonic() + 20
                while backend.mi("read") != 0:
                    if recovery.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("retomada não fechou a admissão em tempo hábil")
                    time.sleep(0.1)
                refuse_startup_invite(QUAD_PEERS[1][0], QUAD_PEERS[1][2])
                while "RC.1 aguarda drenagem" not in log.read_text(encoding="utf-8"):
                    if recovery.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("retomada não testemunhou a chamada ativa")
                    sample(call, width, "waiting-for-drain")
                gated = sample(call, width, "after-recovery-close")
                observed = json.loads(journal_path.read_bytes())
                if (recovery.poll() is not None or backend.selected() != new or backend.ready(base, rows) != active
                        or observed["events"][-1] != {"effect": "quiesce", "generation": new, "confirmed": False}):
                    raise RuntimeError("retomada avançou ou mudou invocações enquanto a chamada estava ativa")
                end_call(call, origins)
                stdout, _ = recovery.communicate(timeout=100)
                if recovery.returncode != 0:
                    raise RuntimeError("retomada da transição não concluiu")
            finally:
                if recovery.poll() is None:
                    recovery.kill()
                    recovery.wait(timeout=5)
    receipt = json.loads(stdout)
    if receipt["status"] != "restored" or backend.selected() != old or backend.mi("read") != 1:
        raise RuntimeError("retomada não restaurou e reabriu a revisão anterior")
    resumed = receipt["events"][len(journal["events"]):]
    if ([event["effect"] for event in resumed] != ["quiesce", "stop", "select", "start_closed", "open"]
            or not all(event["confirmed"] for event in resumed)):
        raise RuntimeError("retomada não confirmou a sequência integral de restauração")
    quiesce = resumed[0]["proof"]
    if (quiesce["identity"] != active or quiesce["first_busy"]["media"]["22250"]["sessions"] != 1
            or quiesce["first_busy"]["sip_before"]["tuples"] != 1):
        raise RuntimeError("a parada não foi precedida pela drenagem da mesma invocação")
    require_drained(quiesce["drain"])
    return {
        "interrupted_exit": interruption.returncode, "closed_invite_status": 503,
        "rtp_before_close": initial, "rtp_after_close": gated, "active_effect": observed["events"][-1],
        "receipt": receipt,
    }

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
    result["live_recovery"] = recover_live_call(backend, controller, old, new, origins)
    result["recovered_1x4"] = smoke("recovered", old_rows, origins)
    result["final_drain"] = backend.quiesce(old)
    result["final_stop"] = backend.stop(old)
    result["cdr"] = cdr_proof(origins)
    result["status"] = "PASS"
    atomic_json(PROOF / "transition-result.json", result)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "interrupt-open":
        guest_guard()
        interrupt_after_open(sys.argv[2])
    elif len(sys.argv) == 1:
        main()
    else:
        raise SystemExit("argumentos inválidos para a fixture RC.1")
