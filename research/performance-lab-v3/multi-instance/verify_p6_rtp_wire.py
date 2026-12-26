#!/usr/bin/env python3
"""Prova duas sessões PCMA em um relay experimental, em série com RTPengine real."""

import argparse
from collections import Counter
from contextlib import ExitStack
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import struct
import subprocess
import sys
import time

from verify_ng_deferred_cleanup import Daemon, OwnershipError, Session
from verify_ng_deferred_cleanup_wire import (
    FIRST_MEDIA, HOST, LAST_MEDIA, NG_PORT, PROOF_SET, bind_peer, describe,
    exchange, identity, netns, ng_socket_inodes, observed_session, relay_port,
    require_loopback, require_no_default, stop_owned,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from rtp_analysis import _ipv4_udp, _iter_pcap


def assert_proof(condition, message):
    if not condition:
        raise OwnershipError(message)


def binary_sha(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def command(control, text):
    control.sendall(text.encode("ascii"))
    assert_proof(control.recv(64) == b"ok", f"Comando wire recusado: {text}.")


def close_child(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=4)


def start_capture(stack, output, *, buffer_kib=None, snapshot=0):
    log = stack.enter_context((output / "tcpdump.log").open("xb"))
    options = ["-B", str(buffer_kib)] if buffer_kib is not None else []
    proc = subprocess.Popen(["tcpdump", "-Z", "root", "-i", "lo", "--immediate-mode", "-n", "-U", "-s", str(snapshot),
                             *options, "-w", str(output / "wire.pcap"), "udp"],
                            stdout=log, stderr=subprocess.STDOUT)
    stack.callback(close_child, proc)
    until = time.monotonic() + 5
    while time.monotonic() < until:
        if b"listening on lo" in (output / "tcpdump.log").read_bytes() and proc.poll() is None:
            return proc
        time.sleep(0.025)
    raise OwnershipError("A captura de loopback não ficou pronta.")


def frame(leg, ordinal):
    header = struct.pack("!BBHII", 0x80, 8, (65530 + ordinal) & 0xffff,
                         (0xffffff00 + 160 * ordinal) & 0xffffffff, 0x50433600 + leg)
    return header + struct.pack("!H", ordinal) + bytes((leg * 41 + ordinal * 17 + i * 29) % 256 for i in range(158))


def sender_port(sock):
    return sock.getsockname()[1]


def capture_inventory(path, log, expected):
    # O inventário usa portas e datagramas inteiros; NG/ICMP ficam fora dele.
    counts = re.findall(r"^(\d+) packets captured$", log, re.M)
    assert_proof(len(counts) == 1 and int(counts[0]) > 0 and log.splitlines().count("0 packets dropped by kernel") == 1,
                 "Captura de loopback vazia ou com descarte.")
    actual = Counter()
    records = 0
    for records, (_, raw, linktype) in enumerate(_iter_pcap(path, strict_records=True), 1):
        packet = _ipv4_udp(raw, linktype)
        if packet is None:
            continue
        src, dst, sport, dport, payload, _ = packet
        if len(payload) >= 12 and payload[0] >> 6 == 2 and payload[1] & 127 == 8:
            assert_proof(src == dst == HOST, "Quadro PCMA fora do loopback.")
            actual[sport, dport, payload] += 1
    assert_proof(records == int(counts[0]), "Registros do PCAP divergem do log de captura.")
    missing = expected - actual
    extra = actual - expected
    assert_proof(not missing and not extra,
                 f"Inventário PCMA: {missing.total()} saltos ausentes e {extra.total()} inesperados.")
    return actual.total()


def verify_counts(report, mode):
    assert_proof(report["mode"] == mode and [leg["leg"] for leg in report["legs"]] == list(range(4)),
                 "O candidato não informou o caminho e as quatro pernas esperados.")
    for i, leg in enumerate(report["legs"]):
        delivery = 12 if i < 2 else 18
        permitted = delivery + (i < 2)  # uma sonda ainda encaminhada ao RTPengine após o DELETE
        required = {"from_endpoint": permitted, "to_engine": permitted,
                    "from_engine": delivery, "to_endpoint": delivery, "foreign": int(i == 0),
                    "invalid": int(i == 0), "inactive": int(i < 2), "stale": 0,
                    "overflow": 0, "send_errors": 0,
                    "queued": permitted + delivery if mode == "sharded" else 0}
        assert_proof(all(leg[key] == value for key, value in required.items()), f"Contadores da perna {i} divergentes: {leg}.")
    workers = [leg["worker"] for leg in report["legs"]]
    assert_proof(workers == ([0, 0, 1, 1] if mode == "sharded" else [-1] * 4), "Shards wire divergentes.")


def run(args, binary, relay, out, namespace):
    result = {"status": "FAIL", "scope": "external_wire_relay_with_real_ng", "mode": args.mode,
              "namespace": namespace, "rtpengine_sha256": binary_sha(binary), "fastpath_sha256": binary_sha(relay),
              "ng": [], "phases": {}}
    expected = Counter()
    inventory = []
    try:
        with ExitStack() as stack:
            env = {k: v for k, v in os.environ.items() if not k.startswith("LD_")}
            env["LD_LIBRARY_PATH"] = str(binary.parent.parent / "lib")
            argv = [str(binary), "--config-file=none", "--foreground", "--log-stderr", "--interface=127.0.0.1",
                    f"--listen-ng={HOST}:{NG_PORT}", "--table=-1", f"--port-min={FIRST_MEDIA}",
                    f"--port-max={LAST_MEDIA}", "--delete-delay=0", "--num-threads=1"]
            result["rtpengine_argv"] = argv
            assert_proof(not ng_socket_inodes(), "Listener NG preexistente.")
            log = stack.enter_context((out / "rtpengine.log").open("xb"))
            daemon = subprocess.Popen(argv, env=env, cwd=out, stdout=log, stderr=subprocess.STDOUT)
            stack.callback(close_child, daemon)
            pidfd = os.pidfd_open(daemon.pid)
            stack.callback(os.close, pidfd)
            owner = Daemon(namespace, daemon.pid, identity(daemon.pid), NG_PORT, PROOF_SET)

            def ng(op, ok=True, **fields):
                assert_proof(daemon.poll() is None and identity(daemon.pid) == owner.start_ticks
                             and netns(daemon.pid) == owner.namespace, "Mudou a identidade do daemon NG.")
                sockets = ng_socket_inodes()
                owned = set()
                for fd in Path(f"/proc/{daemon.pid}/fd").iterdir():
                    try:
                        owned.add(os.readlink(fd))
                    except FileNotFoundError:
                        continue  # descritor transitório do mesmo processo
                assert_proof(len(sockets) == 1 and f"socket:[{sockets[0]}]" in owned,
                             "Listener NG sem vínculo com o daemon próprio.")
                reply = exchange({"command": op, **fields}, port=NG_PORT)
                result["ng"].append({"operation": op, "request": fields, "reply": reply, "accepted_epoch_ns": time.time_ns()})
                if ok:
                    assert_proof(reply.get("result") == "ok", f"Operação NG recusada: {op}.")
                return reply

            until = time.monotonic() + 10
            while time.monotonic() < until and not ng_socket_inodes():
                time.sleep(0.025)
            assert_proof(ng("list", limit=10)["calls"] == [], "O daemon próprio não iniciou vazio.")
            control, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            stack.enter_context(control)
            control.settimeout(5)
            relay_output = stack.enter_context((out / "relay.stdout").open("x"))
            relay_log = stack.enter_context((out / "relay.stderr").open("x"))
            with child:
                relay_process = subprocess.Popen([str(relay), "rtp-wire", str(child.fileno()), args.mode],
                                                 pass_fds=(child.fileno(),), stdout=relay_output, stderr=relay_log)
            stack.callback(close_child, relay_process)
            assert_proof(netns(relay_process.pid) == namespace, "Relay fora da rede do canário.")
            ready = control.recv(96).decode("ascii").split()
            assert_proof(len(ready) == 5 and ready[0] == "ports", "Relay sem quatro portas de mídia.")
            relay_ticks = identity(relay_process.pid)
            assert_proof(Path(f"/proc/{relay_process.pid}/exe").resolve(strict=True) == relay,
                         "O executável do relay não corresponde ao candidato.")
            result["relay_process"] = {"pid": relay_process.pid, "start_ticks": relay_ticks, "netns": namespace}
            proxy_ports = tuple(map(int, ready[1:]))
            endpoint = tuple(bind_peer(stack, HOST) for _ in proxy_ports)
            engine_ports = []
            sessions = []
            creations = []
            capture = start_capture(stack, out)
            for index in range(2):
                fields = {"call-id": f"p6-wire-{index}", "from-tag": f"left-{index}"}
                tags = {**fields, "to-tag": f"right-{index}"}
                offer = ng("offer", sdp=describe(HOST, proxy_ports[index * 2]), flags=["trust address"], **fields)
                answer = ng("answer", sdp=describe(HOST, proxy_ports[index * 2 + 1]), flags=["trust address"], **tags)
                ports = relay_port(answer), relay_port(offer)
                engine_ports.extend(ports)
                session = Session(owner, fields["call-id"], index + 1, tags["from-tag"], tags["to-tag"], None, ports)
                advertised = [AdvertisedPeer(HOST, port) for port in proxy_ports[index * 2:index * 2 + 2]]
                creation = observed_session(ng("query", **{"call-id": session.call_id}), session, advertised)
                sessions.append((session, advertised))
                creations.append(creation)
                left, right = map(sender_port, endpoint[index * 2:index * 2 + 2])
                command(control, f"open {index} {left} {right} {ports[0]} {ports[1]}")

            def send_leg(leg, ordinal, phase, hops, *, source=None, payload=None):
                source = endpoint[leg] if source is None else source
                payload = frame(leg, ordinal) if payload is None else payload
                other = leg ^ 1
                route = (sender_port(source), proxy_ports[leg], engine_ports[leg],
                         engine_ports[other], proxy_ports[other], sender_port(endpoint[other]))
                edges = [(route[0], route[1]), (route[1], route[2]), (route[3], route[4]), (route[4], route[5])]
                expected.update((src, dst, payload) for src, dst in edges[:hops])
                inventory.append({"phase": phase, "call_id": sessions[leg // 2][0].call_id, "leg": leg % 2,
                                  "ordinal": ordinal, "payload_hex": payload.hex(), "hops": edges[:hops],
                                  "sent_epoch_ns": time.time_ns()})
                source.sendto(payload, (HOST, proxy_ports[leg]))
                return payload

            def send_stream(legs, start, count, phase):
                for ordinal in range(start, start + count):
                    sent = [(leg ^ 1, send_leg(leg, ordinal, phase, 4)) for leg in legs]
                    for other, data in sent:
                        packet, address = endpoint[other].recvfrom(2048)
                        assert_proof(packet == data and address == (HOST, proxy_ports[other]),
                                     f"RTP/PCMA divergente em {phase}, perna {other}, ordinal {ordinal}.")
                    time.sleep(0.02)
                assert_proof(not select.select(endpoint, [], [], 0.04)[0], f"Datagrama extra em {phase}.")
                result["phases"][phase] = len(legs) * count

            send_stream(range(4), 0, 12, "both_active")
            call_a, _ = sessions[0]
            ng("delete", **{"call-id": call_a.call_id, "delete delay": 0})
            deleted = ng("query", ok=False, **{"call-id": call_a.call_id})
            assert_proof(deleted.get("result") == "error" and deleted.get("error-reason") == "Unknown call-id",
                         "A permaneceu consultável após DELETE.")
            for leg in (0, 1):
                send_leg(leg, 12, "engine_after_delete", 2)
            assert_proof(not select.select(endpoint, [], [], 0.15)[0], "O RTPengine entregou mídia após DELETE de A.")
            command(control, "close 0")
            for leg in (0, 1):
                send_leg(leg, 13, "relay_after_close", 1)
            foreign = bind_peer(stack, HOST)
            send_leg(0, 14, "foreign_source", 1, source=foreign)
            send_leg(0, 15, "invalid_frame", 1, payload=frame(0, 15)[:-1])
            assert_proof(not select.select(endpoint, [], [], 0.15)[0], "O relay entregou sonda rejeitada.")
            send_stream((2, 3), 12, 6, "survivor")
            call_b, advertised = sessions[1]
            queried = ng("query", **{"call-id": call_b.call_id})
            assert_proof(observed_session(queried, call_b, advertised) == creations[1],
                         "Geração ou tuplas de B mudaram após DELETE de A.")
            ng("delete", **{"call-id": call_b.call_id, "delete delay": 0})
            command(control, "close 1")
            assert_proof(ng("list", limit=10)["calls"] == [], "Há sessões residuais após os dois DELETEs.")
            assert_proof(relay_process.poll() is None and identity(relay_process.pid) == relay_ticks
                         and netns(relay_process.pid) == namespace, "Mudou a identidade do relay durante o canário.")
            command(control, "stop")
            assert_proof(relay_process.wait(timeout=4) == 0, "Relay wire encerrou com erro.")
            report = json.loads((out / "relay.stdout").read_text(encoding="utf-8"))
            verify_counts(report, args.mode)
            capture.send_signal(signal.SIGINT)
            assert_proof(capture.wait(timeout=4) == 0, "Encerramento inesperado da captura.")
            result["pcma_hops"] = capture_inventory(out / "wire.pcap", (out / "tcpdump.log").read_text(), expected)
            result["relay"] = report
            stop_owned(daemon, pidfd)
            assert_proof(not ng_socket_inodes(), "Há socket NG residual após o teardown.")
        result["status"] = "PASS"
    except (OSError, ValueError, KeyError, TypeError, OwnershipError, subprocess.SubprocessError) as exc:
        result["error"] = str(exc)
    (out / "inventory.json").write_text(json.dumps(inventory, indent=2) + "\n", encoding="utf-8")
    (out / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return int(result["status"] != "PASS")


class AdvertisedPeer(tuple):
    def __new__(cls, host, port):
        return super().__new__(cls, (host, port))

    def getsockname(self):
        return self


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--relay", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mode", choices=("direct", "sharded"), required=True)
    parser.add_argument("--outer-netns", required=True)
    args = parser.parse_args()
    namespace = netns("self")
    assert_proof(os.getpid() == 1 and namespace != args.outer_netns and netns(1) == namespace,
                 "O executor precisa ser PID 1 em namespace de rede privado.")
    require_loopback()
    require_no_default("ip")
    subprocess.run(["ip", "link", "set", "dev", "lo", "up"], check=True, timeout=2)
    runtime = args.runtime.resolve(strict=True)
    binary = (runtime / "bin" / "rtpengine").resolve(strict=True)
    assert_proof(binary.is_relative_to(runtime) and (runtime / "lib").is_dir(), "Bundle RTPengine inválido.")
    out = args.out.resolve()
    out.mkdir(mode=0o700, exist_ok=False)
    return run(args, binary, args.relay.resolve(strict=True), out, namespace)


if __name__ == "__main__":
    raise SystemExit(main())
