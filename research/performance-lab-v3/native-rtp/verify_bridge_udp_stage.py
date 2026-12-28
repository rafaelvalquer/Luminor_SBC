#!/usr/bin/env python3
"""Canário PCMA para distinguir espera antes de recvmsg do encaminhamento no RTPengine."""

import argparse
from collections import Counter
from contextlib import ExitStack
import ctypes
import fcntl
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import time

from audit_bridge_udp_stage import WALL_TOLERANCE_NS, audit, rtp_id, summarize, wire_packets

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "multi-instance"))
from verify_ng_deferred_cleanup import Daemon, Session
from verify_ng_deferred_cleanup_wire import (
    FIRST_MEDIA, HOST, LAST_MEDIA, NG_PORT, PROOF_SET, bind_peer, describe, exchange,
    identity, namespace_pids, netns, ng_socket_inodes, observed_session, relay_port, require_loopback,
    require_no_default, stop_owned,
)
from verify_p6_rtp_wire import (
    OwnershipError, assert_proof, binary_sha, capture_inventory, close_child, frame, start_capture,
)

FRAMES_PER_PHASE = 12
HOLD_S = 0.015
BUFFER_BYTES = 32 + 8192 * 216
STEADY_MAX = 900
STEADY_OVERFLOW_LIMIT = 2100
LIFECYCLE_CALLS = 6
CALL = {"call-id": "bridge-udp-stage", "from-tag": "stage-left"}
TAGS = {**CALL, "to-tag": "stage-right"}


def wait_for_daemon(child, binary):
    limit = time.monotonic() + 6
    while time.monotonic() < limit:
        assert_proof(child.poll() is None, "O daemon encerrou antes da prontidão.")
        sockets = ng_socket_inodes()
        if sockets:
            root = Path(f"/proc/{child.pid}")
            assert_proof(len(sockets) == 1 and (root / "exe").resolve(strict=True) == binary
                         and netns(child.pid) == netns("self"), "Listener NG sem daemon próprio.")
            for fd in (root / "fd").iterdir():
                try:
                    if os.readlink(fd) == f"socket:[{sockets[0]}]":
                        return identity(child.pid)
                except FileNotFoundError:
                    continue
        time.sleep(0.03)
    raise OwnershipError("O daemon não confirmou prontidão.")


def wait_for_stop(pid):
    limit = time.monotonic() + 3
    while time.monotonic() < limit:
        observed, status = os.waitpid(pid, os.WNOHANG | os.WUNTRACED)
        if observed:
            assert_proof(os.WIFSTOPPED(status) and os.WSTOPSIG(status) == signal.SIGSTOP,
                         "O daemon não confirmou SIGSTOP.")
            return
        time.sleep(0.001)
    raise OwnershipError("Tempo esgotado aguardando SIGSTOP.")


def process_clock(pid):
    get_clock = ctypes.CDLL(None).clock_getcpuclockid
    get_clock.argtypes = (ctypes.c_int, ctypes.POINTER(ctypes.c_int))
    get_clock.restype = ctypes.c_int
    clock = ctypes.c_int()
    error = get_clock(pid, ctypes.byref(clock))
    if error:
        raise OSError(error, os.strerror(error))
    return clock.value


def media_phase(peers, ports, ordinal, pidfd, child, queued, expected, count=FRAMES_PER_PHASE):
    packets = [[frame(leg, ordinal + step) for step in range(count)] for leg in range(2)]
    if queued:
        signal.pidfd_send_signal(pidfd, signal.SIGSTOP)
    try:
        if queued:
            wait_for_stop(child.pid)
        for pair in zip(*packets, strict=True):
            for leg, data in enumerate(pair):
                peers[leg].sendto(data, (HOST, ports[leg]))
                expected[peers[leg].getsockname()[1], ports[leg], data] += 1
                expected[ports[leg ^ 1], peers[leg ^ 1].getsockname()[1], data] += 1
        queued_from = time.monotonic_ns()
        if queued:
            time.sleep(HOLD_S)
        queued_until = time.monotonic_ns()
    finally:
        if queued:
            signal.pidfd_send_signal(pidfd, signal.SIGCONT)
    for leg, outgoing in enumerate(packets):
        for expected_data in outgoing:
            data, address = peers[leg ^ 1].recvfrom(2048)
            assert_proof((data, address) == (expected_data, (HOST, ports[leg ^ 1])),
                         "PCMA alterado, reordenado ou entregue à perna incorreta.")
    return queued_until - queued_from if queued else 0


def media_sockets(pid, ports):
    proc = Path(f"/proc/{pid}")
    by_inode = {}
    for line in (proc / "net/udp").read_text().splitlines()[1:]:
        columns = line.split()
        host, hex_port = columns[1].split(":")
        port = int(hex_port, 16)
        if host == "0100007F" and port in ports:
            by_inode[columns[9]] = port
    sockets = []
    for fd in (proc / "fd").iterdir():
        try:
            target = os.readlink(fd)
        except FileNotFoundError:
            continue
        if target.startswith("socket:[") and target[8:-1] in by_inode:
            inode = target[8:-1]
            sockets.append({"port": by_inode[inode], "fd": int(fd.name), "inode": int(inode)})
    return sorted(sockets, key=lambda row: row["port"])


def wait_media_released(pid, sockets):
    retired_inodes = {row["inode"] for row in sockets}
    ports = {row["port"] for row in sockets}
    limit = time.monotonic() + 4
    while time.monotonic() < limit:
        if retired_inodes.isdisjoint(row["inode"] for row in media_sockets(pid, ports)):
            return
        time.sleep(0.02)
    raise OwnershipError("O mesmo inode de mídia permanece aberto após DELETE.")


def lifecycle_media(stack, child, pidfd, ng, result, expected):
    batches = result.setdefault("lifecycle_batches", [])
    retired = {}
    reused = []
    options = {"flags": ["trust address", "port-latching", "no-jitter-buffer"], "endpoint-learning": "off"}
    all_peers = []
    owner = Daemon(netns(child.pid), child.pid, identity(child.pid), NG_PORT, PROOF_SET)

    def negotiate(peers, offer_fields, answer_fields, version):
        def sdp(peer):
            return describe(*peer.getsockname()).replace("o=- 1 1 ", f"o=- 1 {version} ", 1)

        offer = ng("offer", sdp=sdp(peers[0]), **options, **offer_fields)
        answer = ng("answer", sdp=sdp(peers[1]), **options, **answer_fields)
        ports = (relay_port(answer), relay_port(offer))
        assert_proof(ports[0] != ports[1], "As duas pernas NG compartilham uma porta.")
        return ports

    def record(label, call_id, media_generation, peers, ports):
        sockets = media_sockets(child.pid, ports)
        assert_proof([row["port"] for row in sockets] == sorted(ports),
                     "As duas portas NG não vinculam univocamente FD e inode no daemon.")
        first = len(batches) * FRAMES_PER_PHASE
        queued = label == "reoffer"
        held = media_phase(peers, ports, first, pidfd, child, queued, expected)
        assert_proof(not select.select(all_peers, [], [], 0.05)[0],
                     "RTP adicional ou entregue a um endpoint de fase anterior.")
        batches.append({"label": label, "call_id": call_id, "ng_created": media_generation,
                        "peer_ports": [p.getsockname()[1] for p in peers],
                        "relay_ports": list(ports), "expected_per_direction": FRAMES_PER_PHASE,
                        "first_ordinal": first, "sockets": sockets, "queued_hold_ns": held})
        return sockets

    assert_proof(ng("list", limit=4).get("calls") == [], "O daemon não iniciou vazio.")
    for index in range(LIFECYCLE_CALLS):
        peers = [bind_peer(stack, HOST) for _ in range(2)]
        all_peers.extend(peers)
        fields = {**CALL, "call-id": f"bridge-udp-lifecycle-{index}"}
        tags = {**fields, "to-tag": TAGS["to-tag"]}
        ports = negotiate(peers, fields, tags, 1)
        session = Session(owner, tags["call-id"], index + 1, tags["from-tag"], tags["to-tag"], None, ports)
        generation = observed_session(ng("query", **tags), session, peers)
        sockets = record("initial" if index == 0 else f"recycle-{index}",
                         session.call_id, generation, peers, ports)
        for new in sockets:
            old = retired.get(new["fd"])
            if old and old["inode"] != new["inode"] and old["port"] != new["port"]:
                reused.append({"call_id": fields["call-id"], "before": old, "after": new})
        if index == 0:
            replacement = bind_peer(stack, HOST)
            all_peers.append(replacement)
            peers[1] = replacement
            assert_proof(negotiate(peers, tags, tags, 2) == ports, "A reoferta alterou as portas locais.")
            assert_proof(observed_session(ng("query", **tags), session, peers) == generation,
                         "A reoferta alterou a geração da sessão NG.")
            current = record("reoffer", session.call_id, generation, peers, ports)
            assert_proof(current == sockets, "A reoferta alterou FD ou inode das pernas.")
        assert_proof(ng("delete", **{"call-id": fields["call-id"], "delete delay": 0}).get("result") == "ok",
                     "NG recusou DELETE.")
        assert_proof(ng("query", **tags).get("error-reason") == "Unknown call-id"
                     and ng("list", limit=4).get("calls") == [], "Drenagem NG incompleta.")
        wait_media_released(child.pid, sockets)
        retired.update((row["fd"], row) for row in sockets)
    result["fd_recycles"] = reused
    assert_proof(reused, "Nenhum FD de mídia reutilizado com inode e porta diferentes.")


def lifecycle_proof(result, out):
    from audit_bridge_udp_stage import audit_lifecycle

    batches = result["lifecycle_batches"]
    report = audit_lifecycle(out / "wire.pcap", out / "events.bin", batches,
                             capture_log=out / "tcpdump.log")
    by_batch = {batch["label"]: batch for batch in batches}
    tids = set()
    for packet in report["packets"]:
        batch = by_batch[packet["batch"]]
        side = batch["peer_ports"].index(packet["source_peer_port"])
        fds = {row["port"]: row["fd"] for row in batch["sockets"]}
        ingress, egress = batch["relay_ports"][side], batch["relay_ports"][side ^ 1]
        assert_proof((packet["recv_fd"], packet["send_fd"]) == (fds[ingress], fds[egress]),
                     "Os FDs registrados não correspondem aos sockets da geração NG.")
        tids.update((packet["recv_tid"], packet["send_tid"]))
        if batch["queued_hold_ns"]:
            assert_proof(packet["delays_ns"]["ingress_to_recv_return"] >= batch["queued_hold_ns"] - WALL_TOLERANCE_NS,
                         "A espera induzida não acompanhou a perna reofertada.")
    if "tid_binding" in result:
        tid_binding = result["tid_binding"]
        assert_proof(tids and tids <= tid_binding["local_to_guest"].keys(), "TID de mídia fora da calibração.")
        tid_binding["packet_local_tids"] = sorted(tids)
        tid_binding["packet_guest_tids"] = sorted(tid_binding["local_to_guest"][tid] for tid in tids)
    (out / "stage-audit.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def phase_proof(result, out):
    peers, ports = result["peer_ports"], result["relay_ports"]
    pcap = out / "wire.pcap"
    instrumented = result["collector"] != "off"
    if instrumented:
        events = out / ("events.bin" if result["collector"] == "memfd" else "events.tsv")
        report = audit(pcap, events, peers, ports, capture_log=out / "tcpdump.log",
                       expected_per_direction=sum(p["frames_per_direction"] for p in result["phases"]))
        (out / "stage-audit.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        rows = report["packets"]
    else:
        incoming, outgoing, _, _ = wire_packets(pcap, peers, ports)
        assert_proof(incoming.keys() == outgoing.keys(), "Controle com RTP sem ida e volta no PCAP.")
        rows = []
        for packet, (side, opened) in incoming.items():
            out_side, closed = outgoing[packet]
            duration = closed.realtime_ns - opened.realtime_ns
            assert_proof(out_side == side and closed.record > opened.record and duration >= 0,
                         "Controle com perna ou ordem RTP divergente no PCAP.")
            rows.append({"sequence": rtp_id(packet)[0], "source_peer_port": peers[side],
                         "delays_ns": {"ingress_to_egress": duration}})

    await_stage = "ingress_to_recv_return" if instrumented else "ingress_to_egress"
    for phase in result["phases"]:
        start = phase["ordinal_start"]
        count = phase["frames_per_direction"]
        sequences = {rtp_id(frame(0, index))[0] for index in range(start, start + count)}
        for peer in peers:
            records = [row["delays_ns"] for row in rows
                       if row["source_peer_port"] == peer and row["sequence"] in sequences]
            assert_proof(len(records) == count, "Cobertura da fase ou perna divergente.")
            stages = {stage: summarize([row[stage] for row in records]) for stage in records[0]}
            phase.setdefault("per_peer_ns", {})[peer] = stages
            if phase["queued_hold_ns"]:
                assert_proof(stages[await_stage]["min"] >= phase["queued_hold_ns"] - WALL_TOLERANCE_NS,
                             "O estágio observado não explica a espera induzida.")
                if instrumented:
                    assert_proof(stages["recv_return_to_send_entry"]["p50"] < 5_000_000,
                                 "O trecho instrumentado após recvmsg não distinguiu a espera induzida.")
            else:
                assert_proof(stages[await_stage]["p50"] < 5_000_000,
                             "A fase sem parada não distinguiu a espera induzida.")


def steady_media(args, stack, child, pidfd, ng, result, expected):
    peers = [bind_peer(stack, HOST) for _ in range(2)]
    assert_proof(ng("list", limit=4).get("calls") == [], "O daemon não iniciou vazio.")
    offer = ng("offer", sdp=describe(*peers[0].getsockname()), flags=["trust address"], **CALL)
    answer = ng("answer", sdp=describe(*peers[1].getsockname()), flags=["trust address"], **TAGS)
    ports = (relay_port(answer), relay_port(offer))
    assert_proof(ports[0] != ports[1] and ng("query", **TAGS).get("result") == "ok",
                 "A sessão NG não está ativa nas duas pernas.")
    result.update(relay_ports=ports, peer_ports=[peer.getsockname()[1] for peer in peers])
    for index, queued in enumerate((False, True, False)):
        ordinal = index * FRAMES_PER_PHASE
        held = media_phase(peers, ports, ordinal, pidfd, child, queued, expected)
        assert_proof(not select.select(peers, [], [], 0.05)[0], "Entrega PCMA extra.")
        result["phases"].append({"ordinal_start": ordinal, "frames_per_direction": FRAMES_PER_PHASE,
                                 "queued_hold_ns": held})
    if args.steady_frames:
        first = 3 * FRAMES_PER_PHASE
        clock = process_clock(child.pid)
        cpu_before = time.clock_gettime_ns(clock)
        wall_before = time.monotonic_ns()
        for step in range(0, args.steady_frames, FRAMES_PER_PHASE):
            count = min(FRAMES_PER_PHASE, args.steady_frames - step)
            media_phase(peers, ports, first + step, pidfd, child, False, expected, count)
        elapsed = time.monotonic_ns() - wall_before
        cpu = time.clock_gettime_ns(clock) - cpu_before
        assert_proof(not select.select(peers, [], [], 0.05)[0], "Entrega PCMA extra na série.")
        result["phases"].append({"ordinal_start": first, "frames_per_direction": args.steady_frames,
                                 "queued_hold_ns": 0, "daemon_cpu_ns": cpu, "elapsed_ns": elapsed})
    assert_proof(ng("delete", **{"call-id": CALL["call-id"], "delete delay": 0}).get("result") == "ok"
                 and ng("list", limit=4).get("calls") == [], "Drenagem NG incompleta.")


def exercise(args, runtime, binary):
    out = args.out
    result = {"status": "FAIL", "scope": "real_rtpengine_ng_pcma_loopback", "capacity_eligible": False,
              "rtpengine_sha256": binary_sha(binary), "ng": [], "phases": [],
              "collector": "memfd" if args.buffered else "tsv" if args.instrument else "off",
              "tracks_bound_ports": args.track_bound_ports,
              "harness_sha256": binary_sha(Path(__file__)),
              "auditor_sha256": binary_sha(Path(__file__).with_name("audit_bridge_udp_stage.py"))}
    try:
        with ExitStack() as stack:
            assert_proof(not ng_socket_inodes() and namespace_pids() == {1}, "Bancada privada ocupada.")
            capture = start_capture(stack, out, buffer_kib=32768)
            argv = [str(binary), "--config-file=none", "--foreground", "--log-stderr", "--interface=127.0.0.1",
                    f"--listen-ng={HOST}:{NG_PORT}", "--table=-1", f"--port-min={FIRST_MEDIA}",
                    f"--port-max={LAST_MEDIA}", "--num-threads=1", "--delete-delay=0"]
            result["rtpengine_argv"] = argv
            child_env = {key: value for key, value in os.environ.items()
                         if not key.startswith(("LD_", "LUMINOR_UDP_STAGE_"))}
            child_env["LD_LIBRARY_PATH"] = str(runtime / "lib")
            pass_fds = ()
            if args.instrument:
                child_env.update(LD_PRELOAD=str(args.instrument), LUMINOR_UDP_STAGE_EXE=str(binary))
                result["instrument_sha256"] = binary_sha(args.instrument)
                if args.buffered:
                    if args.track_bound_ports:
                        child_env["LUMINOR_UDP_STAGE_TRACK_PORTS"] = "1"
                    buffer_fd = os.memfd_create("luminor-udp-stage", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
                    stack.callback(os.close, buffer_fd)
                    os.ftruncate(buffer_fd, BUFFER_BYTES)
                    fcntl.fcntl(buffer_fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SEAL)
                    child_env["LUMINOR_UDP_STAGE_MEMFD"] = str(buffer_fd)
                    pass_fds = (buffer_fd,)
                else:
                    child_env["LUMINOR_UDP_STAGE_LOG"] = str(out / "events.tsv")
            log = stack.enter_context((out / "rtpengine.log").open("xb"))
            child = subprocess.Popen(argv, env=child_env, stdout=log, stderr=subprocess.STDOUT, pass_fds=pass_fds)
            try:
                pidfd = os.pidfd_open(child.pid)
            except OSError:
                child.kill()
                child.wait(timeout=4)
                raise
            stack.callback(os.close, pidfd)
            stack.callback(close_child, child)
            start_ticks = wait_for_daemon(child, binary)
            if args.tid_helper:
                sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "network"))
                from virtio_sched_trace import binding, calibrate
                initial_threads = binding(child.pid)
                mapping, pause_ns = calibrate(child.pid, initial_threads, args.tracefs, args.tid_helper)
                result["tid_binding"] = {"roster": initial_threads, "local_to_guest": mapping,
                                         "calibration_pause_ns": pause_ns}

            def ng(operation, **fields):
                assert_proof(child.poll() is None and identity(child.pid) == start_ticks,
                             "Mudou a identidade do processo RTPengine.")
                response = exchange({"command": operation, **fields}, port=NG_PORT)
                result["ng"].append({"operation": operation, "response": response.get("result")})
                return response

            expected = Counter()
            if args.lifecycle:
                lifecycle_media(stack, child, pidfd, ng, result, expected)
            else:
                steady_media(args, stack, child, pidfd, ng, result, expected)
            if args.tid_helper:
                assert_proof(binding(child.pid) == initial_threads, "A geração de TIDs mudou no ciclo de vida.")
            stop_owned(child, pidfd)
            assert_proof(child.returncode == 0 and not ng_socket_inodes(), "Encerramento do daemon inválido.")
            if args.buffered:
                with os.fdopen(os.dup(buffer_fd), "rb") as memory, (out / "events.bin").open("xb") as export:
                    shutil.copyfileobj(memory, export)
            capture.send_signal(signal.SIGINT)
            assert_proof(capture.wait(timeout=5) == 0, "Encerramento da captura inválido.")
            result["pcma_hops"] = capture_inventory(out / "wire.pcap", (out / "tcpdump.log").read_text(), expected)
        assert_proof(namespace_pids() == {1}, "Há processos residuais no namespace.")
        if args.lifecycle:
            lifecycle_proof(result, out)
        else:
            phase_proof(result, out)
        result["status"] = "PASS"
    except (OSError, ValueError, KeyError, OwnershipError, subprocess.SubprocessError) as exc:
        result["error"] = str(exc)
    (out / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return int(result["status"] != "PASS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--outer-netns", required=True)
    parser.add_argument("--instrument", type=Path)
    parser.add_argument("--buffered", action="store_true", help="registra binários em memfd e exporta após o daemon")
    parser.add_argument("--track-bound-ports", action="store_true", help="registra portas em bind para evitar lookup por pacote")
    parser.add_argument("--lifecycle", action="store_true", help="reoferta e recicla sessões e FDs de mídia")
    parser.add_argument("--tracefs", type=Path, help="montagem tracefs já acessível no canário")
    parser.add_argument("--tid-helper", type=Path, help="executável virtio_sched_tid para calibrar TIDs")
    parser.add_argument("--steady-frames", type=int, default=0, metavar="N",
                        help="quadros extras por direção para comparação de custo")
    args = parser.parse_args()
    if args.buffered and not args.instrument:
        parser.error("--buffered exige --instrument")
    if args.track_bound_ports and not args.buffered:
        parser.error("--track-bound-ports exige --buffered")
    if args.lifecycle and (not args.buffered or args.steady_frames):
        parser.error("--lifecycle exige --buffered e usa fases próprias")
    if bool(args.tracefs) != bool(args.tid_helper) or (args.tid_helper and not args.lifecycle):
        parser.error("--tracefs e --tid-helper são usados juntos com --lifecycle")
    limit = STEADY_OVERFLOW_LIMIT if args.buffered else STEADY_MAX
    if not 0 <= args.steady_frames <= limit:
        parser.error(f"--steady-frames exige 0 a {limit} quadros")
    assert_proof(os.getpid() == 1 and netns("self") != args.outer_netns, "Exige PID e rede privados.")
    require_loopback()
    require_no_default("ip")
    subprocess.run(["ip", "link", "set", "dev", "lo", "up"], check=True, timeout=2)
    runtime = args.runtime.resolve(strict=True)
    binary = (runtime / "bin" / "rtpengine").resolve(strict=True)
    assert_proof(binary.is_relative_to(runtime) and (runtime / "lib").is_dir(), "Runtime RTPengine inválido.")
    if args.instrument:
        args.instrument = args.instrument.resolve(strict=True)
    if args.tid_helper:
        args.tid_helper = args.tid_helper.resolve(strict=True)
        args.tracefs = args.tracefs.resolve(strict=True)
    args.out = args.out.resolve()
    args.out.mkdir(mode=0o700, exist_ok=False)
    return exercise(args, runtime, binary)


if __name__ == "__main__":
    raise SystemExit(main())
