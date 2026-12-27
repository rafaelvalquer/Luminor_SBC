"""Prova o isolamento entre dois sets P4 após perda abrupta de um daemon."""
from contextlib import ExitStack
from pathlib import Path
import os
import runpy
import select
import signal
import struct
import sys
import time

from bridge_capture import read_ng, sip_values, verify_capture_tail
from bridge_config import SBC_IP, peers_for
from bridge_lifecycle import LAB, added_session, query_generation, remove_confirmed, snapshot
from bridge_lifecycle_wire import confirm, finals, ng_operations, parse_sip, relay, require, step
from capacity_config import socket_inode
from system_sampler import process_start_ticks


def daemon_identity(proc, port):
    start = process_start_ticks(proc.pid)
    status = Path(f"/proc/{proc.pid}/status").read_text().splitlines()
    parent = next(line.split()[1] for line in status if line.startswith("PPid:"))
    namespace = os.readlink(f"/proc/{proc.pid}/ns/net")
    require(proc.poll() is None and start is not None and int(parent) == os.getpid()
            and os.getpid() == 1 and namespace == os.readlink("/proc/self/ns/net"),
            "daemon NG não é um filho vivo do launcher no namespace privado")
    return {"pid": proc.pid, "start_ticks": start, "inode": socket_inode(proc.pid, port), "netns": namespace}


def stop_owned_daemon(proc, port, identity):
    pidfd = os.pidfd_open(proc.pid)
    try:
        require(daemon_identity(proc, port) == identity, "identidade do daemon mudou antes da falha")
        signal.pidfd_send_signal(pidfd, signal.SIGKILL)
        require(proc.wait(timeout=4) == -signal.SIGKILL, "daemon não terminou com a falha injetada")
    finally:
        os.close(pidfd)
    assert_closed_ng(port)


def assert_closed_ng(port):
    endpoint = f"0100007F:{port:04X}"
    rows = Path("/proc/net/udp").read_text().splitlines()[1:]
    require(all(row.split()[1] != endpoint for row in rows), "socket NG do daemon perdido permanece aberto")


def assert_media_stopped(call):
    for index, leg in enumerate(call.legs):
        seq, ssrc = call.sequence, call.source_id(index)
        packet = struct.pack("!BBHII", 0x80, call.payload_type, seq, seq * 160, ssrc)
        leg.rtp.sendto(packet + bytes([call.samples[index]]) * 160, (SBC_IP, leg.relay_port))
        leg.rtcp.sendto(struct.pack("!BBHI", 0x80, 201, 1, ssrc), (SBC_IP, leg.relay_port + 1))
    sockets = [sock for leg in call.legs for sock in (leg.rtp, leg.rtcp)]
    require(not select.select(sockets, [], [], 0.35)[0], "chamada do set perdido ainda recebeu RTP ou RTCP")


def b2b_inventory(server):
    from opensips_statistics import request_mi

    require(server.name == "server.sock", "caminho MI fora da convenção do laboratório")
    return {command: request_mi(server.parent, command, max_response_bytes=65536)
            for command in ("b2be_list", "b2b_list")}


def inventory_keys(inventory):
    entities = inventory.get("b2be_list")
    logic = inventory.get("b2b_list")
    tuples = logic.get("Tuples") if isinstance(logic, dict) else None
    require(isinstance(entities, list) and isinstance(tuples, list)
            and all(isinstance(row, dict) and isinstance(row.get("callid"), str)
                    and row["callid"] and isinstance(row.get("logic_key"), str) for row in entities)
            and all(isinstance(row, dict) and isinstance(row.get("key"), str) and row["key"] for row in tuples),
            "formato de inventário MI B2BUA incompatível")
    keys = {row["callid"]: row["logic_key"] for row in entities}
    tuple_keys = {row["key"] for row in tuples}
    require(len(keys) == len(entities) and len(tuple_keys) == len(tuples),
            "inventário MI B2BUA contém identidades ambíguas")
    return keys, tuple_keys


def verify_cleanup_inventory(cleanup, lost, healthy):
    before, before_tuples = inventory_keys(cleanup["before"])
    after, after_tuples = inventory_keys(cleanup["after"])

    def pair_key(lane):
        left, right = (before.get(call_id) for call_id in lane["sip_call_ids"])
        require(left and left == right and left in before_tuples,
                "MI não confirmou as duas pernas na mesma tupla B2BUA antes do BYE")
        return left

    lost_key = pair_key(lost)
    healthy_keys = {pair_key(lane) for lane in healthy}
    require(lost_key not in healthy_keys and len(healthy_keys) == len(healthy),
            "diálogos do ensaio compartilham tupla B2BUA")
    require(not any(call_id in after for call_id in lost["sip_call_ids"])
            and lost_key not in after_tuples, "diálogo afetado ainda consta no inventário MI B2BUA")
    require(all(after.get(call_id) == before[call_id] for lane in healthy for call_id in lane["sip_call_ids"])
            and healthy_keys <= after_tuples, "fechamento da chamada afetada alterou o inventário saudável")


def observe_cleanup(call, server, lost, healthy):
    report = {}
    try:
        report["before"] = b2b_inventory(server)
    except (OSError, RuntimeError, ValueError) as error:
        report["before_error"] = str(error)
    try:
        outgoing_bye, final = call.hangup()
        report["sip"] = {"status": final.status, "outgoing_cseq": outgoing_bye.fields["cseq"]}
    except (AssertionError, OSError, ValueError) as error:
        report["sip_error"] = {"type": type(error).__name__, "detail": str(error)}

    polling_started = time.monotonic()
    deadline = polling_started + 5
    while True:
        try:
            report["after"] = b2b_inventory(server)
            require("before" in report, "inventário anterior ao BYE indisponível")
            verify_cleanup_inventory(report, lost, healthy)
        except (OSError, RuntimeError, ValueError) as error:
            report["inventory_error"] = str(error)
            if time.monotonic() >= deadline or "before" not in report:
                break
            time.sleep(0.1)
        else:
            report.pop("inventory_error", None)
            break
    report["inventory_poll_seconds"] = time.monotonic() - polling_started
    return report


def verify_affected_bye(cleanup, legs, invites, established, fault_at, lost, healthy):
    report = dict(cleanup)
    report["wire_final_statuses"] = [sorted({m.status for m in leg if m.method == b"BYE" and m.status >= 200})
                                     for leg in legs]
    try:
        byes = [step(leg, b"BYE", 0) for leg in legs]
        for leg, bye, invite, reply in zip(legs, byes, invites, established, strict=True):
            require(bye.tags == reply.tags and bye.cseq > invite.cseq and not bye.body,
                    "BYE pós-falha fora do diálogo SIP afetado")
            finals(leg, bye, 200)
        require(fault_at < byes[0].packet.time <= byes[1].packet.time,
                "BYEs do diálogo afetado fora da ordem da falha")
        report["wire_bye_at"] = [bye.packet.time for bye in byes]
    except ValueError as error:
        report["wire_error"] = str(error)
    try:
        require("before" in cleanup and "after" in cleanup, "inventário MI antes e depois do BYE indisponível")
        verify_cleanup_inventory(cleanup, lost, healthy)
    except ValueError as error:
        report["inventory_error"] = str(error)
    report["status"] = "FAIL" if any(key in report for key in ("wire_error", "inventory_error", "sip_error")) else "PASS"
    return report


def exercise_failure(layout, daemons, mark_failure, *, mi_server=None, record_cleanup=None):
    require(len(layout) == 2 and tuple(d.set_id for d in layout) == (43, 44),
            "a prova de falha exige P4 2×2 nos sets 43 e 44")
    sys.path.append(str(LAB))
    sip = runpy.run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
    peers = peers_for(layout, 4)
    ports = tuple(daemon.ng_port for daemon in layout)
    failed, healthy = ports
    identities = {port: daemon_identity(proc, port) for port, proc in zip(ports, daemons, strict=True)}
    expected = snapshot(ports)
    require(not any(expected.values()), "inventário inicial de falha precisa estar vazio")

    with ExitStack() as stack:
        def make_call(index, port):
            uac, uas, number = peers[index]
            call = sip["Call"](stack, (uac, uas), ssrc_base=0x12340000 + 4 * index,
                               inventory=lambda: sorted(snapshot((port,))[port]))
            caller = call.legs[0]
            caller.uri = f"sip:{number}@{SBC_IP}:5060"
            caller.destination = f"<{caller.uri}>"
            return call

        def establish(index, daemon):
            port = daemon.ng_port
            call = make_call(index, port)
            call.establish()
            observed = snapshot(expected)
            session = added_session(expected, observed, port)
            expected.update(observed)
            lane = {"ng_port": port, "pool": [daemon.port_min, daemon.port_max],
                    "ng_call_id": session, "generation": query_generation(port, session),
                    "sip_call_ids": [leg.call_id for leg in call.legs],
                    "peer_addresses": [leg.address for leg in call.legs],
                    "rtp_ports": [leg.rtp.getsockname()[1] for leg in call.legs],
                    "relay_ports": [leg.relay_port for leg in call.legs],
                    "ssrcs": [call.source_id(index) for index in range(2)],
                    "probe_sequence": call.sequence + sip["WIDTH"]}
            return call, lane

        def sample(call, port, name):
            call.session_ids = sorted(expected[port])
            call.sample(name)
            require(call.received[name] == [sip["WIDTH"]] * 2, f"amostra PCMA incompleta: {name}")

        original, lost = establish(0, layout[0])
        survivor, kept = establish(1, layout[1])
        sample(original, failed, "antes-da-falha")
        sample(survivor, healthy, "antes-da-falha")
        stop_owned_daemon(daemons[0], failed, identities[failed])
        del expected[failed]
        marker_port, marker = mark_failure()
        assert_media_stopped(original)
        sample(survivor, healthy, "apos-a-falha")

        denied = make_call(2, failed).legs[0]
        seq, branch = denied.send_request("INVITE", body=denied.sdp("sendrecv"))
        response = sip["expect"](denied.sip, "SIP/2.0", cseq=f"{seq} INVITE", call_id=denied.call_id)
        require(500 <= response.status < 600 and not response.body, "set perdido não devolveu recusa SIP 5xx")
        denied.destination = response.fields["to"]
        denied.send_request("ACK", cseq=seq, branch=branch)

        newcomer, new = establish(3, layout[1])
        sample(newcomer, healthy, "nova-chamada-no-set-vivo")
        sample(survivor, healthy, "apos-a-nova-chamada")
        require(daemon_identity(daemons[1], healthy) == identities[healthy]
                and query_generation(healthy, kept["ng_call_id"]) == kept["generation"],
                "daemon ou geração da chamada sobrevivente mudou")
        if mi_server is not None:
            lost["sip_cleanup"] = observe_cleanup(original, mi_server, lost, (kept, new))
            if record_cleanup is not None:
                record_cleanup(lost["sip_cleanup"])
        for call, lane in ((newcomer, new), (survivor, kept)):
            call.hangup()
            expected.update(remove_confirmed(expected, healthy, lane["ng_call_id"]))
            lane["rtp_samples"] = call.received
        lost["rtp_samples"] = original.received
        assert_closed_ng(failed)
        return {"lost": lost, "survivor": kept, "new": new, "initial_daemons": identities,
                "lost_daemon_exit": daemons[0].returncode,
                "rejected_sip": {"caller": denied.address, "target": peers[2][1],
                                 "call_id": denied.call_id, "status": response.status},
                "fault_marker": {"port": marker_port, "payload_hex": marker.hex()}}


def verify_failure(packets, evidence, tail_at):
    marker = evidence["fault_marker"]
    fault_at = verify_capture_tail(packets, marker["port"], bytes.fromhex(marker["payload_hex"]))
    trace = [packet for packet in packets if packet.time < tail_at]
    require(fault_at < tail_at, "marcador da falha não antecede a barreira final")
    rejected = evidence["rejected_sip"]

    def messages(call_id, source, destination):
        selected = [p for p in trace if p.sport == p.dport == 5060
                    and call_id.encode() in sip_values(p.data, rb"Call-ID|i")]
        require(all(sip_values(p.data, rb"Call-ID|i") == [call_id.encode()] for p in selected),
                "Call-ID SIP ambíguo")
        parsed = [parse_sip(p) for p in selected]
        require(all((m.packet.src, m.packet.dst) == ((destination, source) if m.status else (source, destination))
                    for m in parsed), "diálogo SIP observado fora da perna registrada")
        return parsed

    denied = messages(rejected["call_id"], rejected["caller"], SBC_IP)
    invite = step(denied, b"INVITE", 0)
    response = finals(denied, invite, rejected["status"])
    ack = confirm(denied, invite, response, non_2xx=True)
    require(fault_at < invite.packet.time and not any(
        invite.packet.time <= p.time and p.src == SBC_IP and p.sport == p.dport == 5060
        and p.data.startswith(b"INVITE ") and (p.time <= ack.packet.time or p.dst == rejected["target"])
        for p in trace), "recusa SIP fora da falha ou com INVITE de egresso")

    healthy_port = evidence["survivor"]["ng_port"]
    for packet in trace:
        if (invite.packet.time <= packet.time <= ack.packet.time
                and packet.src == packet.dst == "127.0.0.1" and packet.dport == healthy_port):
            _, body = read_ng(packet.data)
            require(body.get(b"command") not in {b"offer", b"answer", b"delete"},
                    "recusa SIP acionou operação NG de sessão no set saudável")

    lanes = [evidence[name] for name in ("lost", "survivor", "new")]
    ids = {lane["ng_call_id"].encode() for lane in lanes}
    require(len(ids) == 3, "Call-ID NG reutilizado")
    lost, *healthy = lanes
    cleanup = lost.get("sip_cleanup")
    ng_trace = []
    failed_deletes = 0
    for packet in trace:
        if (cleanup is not None and packet.time > fault_at and packet.src == packet.dst == "127.0.0.1"
                and packet.dport == lost["ng_port"]):
            _, body = read_ng(packet.data)
            if body.get(b"command") == b"delete" and body.get(b"call-id") == lost["ng_call_id"].encode():
                failed_deletes += 1
                continue
        ng_trace.append(packet)
    operations = ng_operations(ng_trace, ids, {lane["ng_port"] for lane in lanes})
    for name, lane in zip(("lost", "survivor", "new"), lanes, strict=True):
        ops = operations.get(lane["ng_call_id"].encode(), [])
        commands = [op[1][b"command"] for op in ops]
        require(commands == ([b"offer", b"answer"] if name == "lost" else [b"offer", b"answer", b"delete"])
                and all(op[0].dport == lane["ng_port"] for op in ops),
                "ciclo NG da chamada não passou no set registrado")
        uac, uas = lane["peer_addresses"]
        left, right = [messages(call_id, *route) for call_id, route in zip(
            lane["sip_call_ids"], ((uac, SBC_IP), (SBC_IP, uas)), strict=True)]
        ingress, egress = (step(leg, b"INVITE", 0) for leg in (left, right))
        answered, confirmed = (finals(leg, request, 200) for leg, request in ((left, ingress), (right, egress)))
        for leg, invite, response in ((left, ingress, answered), (right, egress, confirmed)):
            confirm(leg, invite, response)
        if name != "lost":
            left_bye, right_bye = (step(leg, b"BYE", 0) for leg in (left, right))
            for leg, bye in ((left, left_bye), (right, right_bye)):
                finals(leg, bye, 200)
            delete, _, ok, _ = ops[2]
            require(fault_at < left_bye.packet.time <= right_bye.packet.time,
                    "BYEs do set saudável fora da ordem da falha")
            require(left_bye.packet.time <= delete.time <= ok.time,
                    "DELETE NG sem BYE precedente no set saudável")
        elif cleanup is not None:
            cleanup = verify_affected_bye(cleanup, (left, right), (ingress, egress), (answered, confirmed),
                                          fault_at, lost, healthy)
            cleanup["ng_delete_attempts_to_failed_daemon"] = failed_deletes
        require((ingress.packet.time > fault_at) == (name == "new"), "chamada no lado incorreto da falha")
        relay(ops[0], ingress, egress, lane["pool"])
        relay(ops[1], confirmed, answered, lane["pool"])

    for address, port, relay_port, ssrc in zip(lost["peer_addresses"], lost["rtp_ports"],
                                              lost["relay_ports"], lost["ssrcs"], strict=True):
        header = struct.pack("!BBHII", 0x80, 8, lost["probe_sequence"], lost["probe_sequence"] * 160, ssrc)
        require(any(p.time > fault_at and (p.src, p.sport, p.dst, p.dport) == (address, port, SBC_IP, relay_port)
                    and p.data.startswith(header) for p in trace), "sonda RTP pós-falha ausente da captura")
        report = struct.pack("!BBHI", 0x80, 201, 1, ssrc)
        require(any(p.time > fault_at and (p.src, p.sport, p.dst, p.dport)
                    == (address, port + 1, SBC_IP, relay_port + 1) and p.data == report
                    for p in trace), "sonda RTCP pós-falha ausente da captura")
        require(not any(p.time > fault_at and p.dst == address and p.dport in (port, port + 1)
                        for p in trace), "RTP ou RTCP de egresso observado após a falha")
    result = {**evidence, "fault_at": fault_at}
    if cleanup is not None:
        result["lost"] = {**lost, "sip_cleanup": cleanup}
    return result
