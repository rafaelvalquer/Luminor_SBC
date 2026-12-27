"""Exercita CANCEL inicial e re-INVITE Bridge nas instâncias P4 isoladas."""
from contextlib import ExitStack
from pathlib import Path
import runpy
import sys
import time

from bridge_capture import media_address
from bridge_config import SBC_IP, peers_for, set_by_trunk
from capacity_config import socket_inode
import ng
from system_sampler import process_start_ticks


LAB = Path(__file__).resolve().parents[3] / "lab"
DELETE_WAIT = 2.0


def snapshot(ports):
    active = {}
    for port in ports:
        item = ng.list_calls(port=port, limit=32, timeout=0.4)
        if item["limit_reached"]:
            raise ValueError(f"inventário NG incompleto na porta {port}")
        active[port] = set(item["calls"])
    return active


def added_session(before, after, port):
    added = after[port] - before[port]
    if (len(added) != 1 or after[port] != before[port] | added
            or any(before[key] != after[key] for key in before if key != port)):
        raise ValueError(f"mudança de inventário inesperada durante oferta em NG {port}")
    return next(iter(added))


def remove_confirmed(expected, port, call_id):
    inventory = {key: set(calls) for key, calls in expected.items()}
    inventory[port].remove(call_id)
    deadline = time.monotonic() + DELETE_WAIT
    while True:
        observed = snapshot(inventory)
        if observed == inventory:
            return inventory
        if observed != expected:
            raise ValueError(f"inventário mudou em outra sessão enquanto NG {port} liberava {call_id}")
        if time.monotonic() >= deadline:
            raise ValueError(f"encerramento não liberou {call_id} em NG {port} dentro de {DELETE_WAIT:g} s")
        time.sleep(0.025)


def query_generation(port, call_id):
    response = ng.query(call_id, port=port, timeout=0.4)
    tags = response.get("tags")
    created, micros = response.get("created"), response.get("created_us")
    if (not isinstance(tags, dict) or not tags or type(created) is not int
            or type(micros) is not int or not 0 <= micros < 1000000):
        raise ValueError(f"NG {port} não provou criação e tags de {call_id}")
    return {"tags": sorted(tags), "created": [created, micros]}


def cancel_on_channels(call, number, cancelled, expect, witness, *, transcode=False):
    caller, callee = call.legs
    attempt = cancelled["invite"](number, caller.address, media_port=23000)
    caller.sip.settimeout(4)
    callee.sip.settimeout(4)
    caller.sip.send(attempt[0])
    pending = callee.sip.recvfrom(65535)
    raw, remote = pending
    if remote != cancelled["SBC"] or not raw.startswith(b"INVITE "):
        raise ValueError("chamada a cancelar não chegou ao destino previsto")
    relay_ip, anchored = (media_address(raw, payload_type=18, rtpmap="G729/8000")
                          if transcode else media_address(raw))
    if relay_ip != SBC_IP:
        raise ValueError("a oferta a cancelar não anunciou o endereço de mídia do SBC")
    cancelled["answer"](callee.sip, raw, remote, "180 Ringing", tag=True)
    inbound = attempt[3].split(": ", 1)[1]
    response = expect(caller.sip, "SIP/2.0", cseq="1 INVITE", status=180, call_id=inbound)
    if response.body:
        raise ValueError("a chamada a cancelar recebeu SDP na resposta provisória")
    witness(anchored)
    outbound = cancelled["cancel_pending"](caller.sip, callee.sip, attempt, pending)
    return [inbound, outbound]


def exercise(layout, processes, *, dialogs, media=None):
    if media is not None:
        from bridge_rc2 import establish, renegotiate
    sys.path.append(str(LAB))
    sip = runpy.run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
    cancelled = runpy.run_path(str(LAB / "sip_cancel.py"))
    peers = peers_for(layout, dialogs)
    trunk_sets = set_by_trunk(layout, dialogs)
    daemons = {daemon.set_id: daemon for daemon in layout}
    ports = tuple(daemon.ng_port for daemon in layout)
    processes = dict(zip(ports, processes, strict=True))
    identities = {}
    for port, proc in processes.items():
        start = process_start_ticks(proc.pid)
        if start is None:
            raise ValueError(f"daemon sem identidade: NG {port}")
        identities[port] = {"pid": proc.pid, "start_ticks": start, "inode": socket_inode(proc.pid, port)}

    def check_identity(port):
        proc, identity = processes[port], identities[port]
        if (proc.poll() is not None or process_start_ticks(proc.pid) != identity["start_ticks"]
                or socket_inode(proc.pid, port) != identity["inode"]):
            raise ValueError(f"identidade de daemon mudou na porta NG {port}")

    expected = snapshot(ports)
    if any(expected.values()):
        raise ValueError("inventário NG inicial não vazio no ensaio de ciclo SIP")
    participants, lanes = [], []
    with ExitStack() as stack:
        for index, (uac, uas, number) in enumerate(peers):
            daemon = daemons[trunk_sets[f"pbx_{index}"]]
            port = daemon.ng_port
            call = sip["Call"](stack, (uac, uas), ssrc_base=0x12340000 + 4 * index,
                               inventory=lambda port=port: sorted(snapshot((port,))[port]))
            caller = call.legs[0]
            caller.uri = f"sip:{number}@{sip['SBC'][0]}:{sip['SBC'][1]}"
            caller.destination = f"<{caller.uri}>"
            if media is None:
                call.establish()
            else:
                establish(call, sip)
            check_identity(port)
            after = snapshot(ports)
            active = added_session(expected, after, port)
            expected = after
            generation = query_generation(port, active)
            participants.append((call, daemon, number))
            lanes.append({"uac": uac, "uas": uas, "ng_port": port, "identity": identities[port],
                          "media_ports": [daemon.port_min, daemon.port_max],
                          "active_sip": [leg.call_id for leg in call.legs],
                          "active_ng": active, "active_generation": generation})

        active_calls = list(enumerate(call for call, _, _ in participants))
        for call, daemon, _ in participants:
            call.session_ids = sorted(expected[daemon.ng_port])
            if media is None:
                call.sample("before-cancel")
        if media is not None:
            media.sample("before-cancel", active_calls)

        for (call, daemon, number), lane in zip(participants, lanes, strict=True):
            port = daemon.ng_port

            def witness(anchored):
                check_identity(port)
                if anchored % 2 or not daemon.port_min <= anchored < daemon.port_max:
                    raise ValueError("oferta inicial a cancelar está fora do pool do daemon")
                state = snapshot(ports)
                pending = added_session(expected, state, port)
                lane["cancelled_ng"] = pending
                query_generation(port, pending)

            lane["cancelled_sip"] = cancel_on_channels(call, number, cancelled, sip["expect"], witness,
                                                       transcode=media is not None)
            pending_snapshot = {key: set(calls) for key, calls in expected.items()}
            pending_snapshot[port].add(lane["cancelled_ng"])
            expected = remove_confirmed(pending_snapshot, port, lane["cancelled_ng"])
            response = ng.exchange({"command": "query", "call-id": lane["cancelled_ng"]}, port=port, timeout=0.4)
            if response.get("result") != "error" or response.get("error-reason") != "Unknown call-id":
                raise ValueError(f"consulta NG não confirmou remoção de {lane['cancelled_ng']}")
            check_identity(port)
            for (other, assigned, _), survivor in zip(participants, lanes, strict=True):
                check_identity(assigned.ng_port)
                if query_generation(assigned.ng_port, survivor["active_ng"]) != survivor["active_generation"]:
                    raise ValueError("CANCEL alterou a geração de uma sessão sobrevivente")
                if media is None:
                    other.sample(f"after-cancel-{lane['uac']}")
            if media is not None:
                media.sample(f"after-cancel-{lane['uac']}", active_calls)

        for (call, daemon, _), lane in zip(participants, lanes, strict=True):
            port = daemon.ng_port
            if media is None:
                call.renegotiate(0, "resume")
            else:
                renegotiate(call, sip, lambda: media.sample(f"reoffer-pending-{lane['uac']}", active_calls))
            check_identity(port)
            if query_generation(port, lane["active_ng"]) != lane["active_generation"] or snapshot(ports) != expected:
                raise ValueError("re-INVITE alterou a identidade ou o inventário da sessão sobrevivente")
            if media is None:
                lane["media_samples"] = call.received
                if any(hits != [sip["WIDTH"], sip["WIDTH"]] for hits in call.received.values()):
                    raise ValueError("amostra RTP PCMA perdeu payload em uma das pernas")
            else:
                media.sample(f"after-reoffer-{lane['uac']}", active_calls)

        retired = []
        for index, ((call, daemon, _), lane) in enumerate(zip(participants, lanes, strict=True)):
            call.hangup()
            expected = remove_confirmed(expected, daemon.ng_port, lane["active_ng"])
            if media is not None:
                retired.append((index, call))
                for survivor in lanes[index + 1:]:
                    assigned = survivor["ng_port"]
                    check_identity(assigned)
                    if query_generation(assigned, survivor["active_ng"]) != survivor["active_generation"]:
                        raise ValueError("BYE alterou a geração de uma sessão sobrevivente")
                media.sample(f"after-bye-{lane['uac']}", active_calls[index + 1:], retired)
        for port in ports:
            check_identity(port)
        if any(snapshot(ports).values()):
            raise ValueError("sessões NG residuais após BYE no ensaio de ciclo SIP")
    return lanes
