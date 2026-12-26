#!/usr/bin/env python3
"""Suspende um lote real já recebido enquanto NG altera o diálogo."""

import argparse
from collections import Counter
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import subprocess
import time

from verify_recv_batch import (
    FIRST_MEDIA, HOST, LAST_MEDIA, NG_PORT, OwnershipError, Session,
    assert_proof, binary_sha, bind_peer, capture_inventory, close_child, describe,
    exchange, frame, identity, netns, ng_socket_inodes, observed_session,
    original_daemon, relay_port, require_loopback, require_no_default, start_capture, wait_until,
)


def prefill(owner, pidfd, out, submit):
    marker = "--- stopped by SIGSTOP ---"
    paths = [out / f"syscall.{item.name}" for item in Path(f"/proc/{owner.pid}/task").iterdir()]
    previous = {path: path.read_text().count(marker) if path.exists() else 0 for path in paths}
    signal.pidfd_send_signal(pidfd, signal.SIGSTOP)
    try:
        wait_until(lambda: all(path.exists() and path.read_text().count(marker) > old for path, old in previous.items()),
                   "A pausa inicial do daemon próprio não foi confirmada.")
        submit()
    finally:
        signal.pidfd_send_signal(pidfd, signal.SIGCONT)


def exercise(args, binary, ns):
    out = args.out
    result = {"case": args.case, "status": "FAIL", "ng": [], "binary_sha256": binary_sha(binary)}
    expected = Counter()
    try:
        with ExitStack() as stack:
            capture = start_capture(stack, out, buffer_kib=32768, snapshot=16384)
            channel, inherited = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            stack.enter_context(channel)
            channel.settimeout(6)
            argv = [str(binary), "--config-file=none", "--foreground", "--log-stderr", "--interface=127.0.0.1",
                    f"--listen-ng={HOST}:{NG_PORT}", "--table=-1", f"--port-min={FIRST_MEDIA}",
                    f"--port-max={LAST_MEDIA}", "--num-threads=1", "--poller-per-thread", "--delete-delay=0",
                    "--max-recv-iters=7", "--luminor-p6-recv-batch"]
            result["argv"] = argv
            env = {k: v for k, v in os.environ.items() if not k.startswith("LD_")}
            env.update(LD_LIBRARY_PATH=str(binary.parent.parent / "lib"), LUMINOR_P6_TEST_FD=str(inherited.fileno()),
                       ASAN_OPTIONS="detect_leaks=0:halt_on_error=1", UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1")
            log = stack.enter_context((out / "rtpengine.log").open("xb"))
            with inherited:
                process = subprocess.Popen([str(args.strace), "-ff", "-qq", "-yy", "-s", "0", "-e", "trace=recvmmsg",
                                            "-o", str(out / "syscall"), *argv], pass_fds=(inherited.fileno(),),
                                           env=env, stdout=log, stderr=subprocess.STDOUT)
            stack.callback(close_child, process)
            owner = original_daemon(process, binary, ns)
            pidfd = os.pidfd_open(owner.pid)
            stack.callback(os.close, pidfd)

            def ng(op, ok=True, **fields):
                assert_proof(process.poll() is None and identity(owner.pid) == owner.start_ticks,
                             "A identidade do daemon mudou.")
                reply = exchange({"command": op, **fields}, port=NG_PORT)
                result["ng"].append({"command": op, "fields": fields, "reply": reply})
                if ok:
                    assert_proof(reply.get("result") == "ok", f"NG recusou {op}: {reply}.")
                return reply

            options = {"flags": ["trust address", "port-latching", "no-jitter-buffer"], "endpoint-learning": "off"}
            peers = [bind_peer(stack, HOST) for _ in range(5)]
            assert_proof(not ng("list", limit=8)["calls"], "O daemon não iniciou vazio.")
            sessions = []
            for call in range(2):
                fields = {"call-id": f"p6-lifecycle-{call}", "from-tag": f"left-{call}", "to-tag": f"right-{call}"}
                offer = ng("offer", sdp=describe(*peers[2*call].getsockname()), **options,
                           **{k: v for k, v in fields.items() if k != "to-tag"})
                answer = ng("answer", sdp=describe(*peers[2*call+1].getsockname()), **options, **fields)
                ports = relay_port(answer), relay_port(offer)
                session = Session(owner, fields["call-id"], call + 1, fields["from-tag"], fields["to-tag"], None, ports)
                created = observed_session(ng("query", **{"call-id": session.call_id}), session, peers[2*call:2*call+2])
                sessions.append((session, created, fields))

            def send(source, ingress, data):
                source.sendto(data, (HOST, ingress))
                expected[source.getsockname()[1], ingress, data] += 1

            def receive(target, egress, data=None):
                actual, address = target.recvfrom(2048)
                assert_proof(address == (HOST, egress) and (data is None or actual == data), "Egresso RTP divergente.")
                expected[egress, target.getsockname()[1], actual] += 1
                return actual

            (call_a, created_a, fields_a), (call_b, created_b, _) = sessions
            a_left, a_right = call_a.ports
            batch = [frame(0, ordinal) for ordinal in range(6)]

            def submit_batch():
                for data in batch:
                    send(peers[0], a_left, data)

            prefill(owner, pidfd, out, submit_batch)
            event = re.fullmatch(rb"pending (\d+) (\d+) (\d+)", channel.recv(80))
            assert_proof(event and tuple(map(int, event.groups()[1:])) == (6, 1), "A barreira não viu cinco itens pendentes.")
            result["checkpoint"] = {"fd": int(event[1]), "received": 6, "processed": 1}
            receive(peers[1], a_right, batch[0])
            if args.case == "delete":
                ng("delete", **{"call-id": call_a.call_id, "delete delay": 0})
                gone = ng("query", ok=False, **{"call-id": call_a.call_id})
                assert_proof(gone.get("error-reason") == "Unknown call-id", "Sessão A ainda consultável.")
            else:
                def sdp_next(peer):
                    return describe(*peer.getsockname()).replace("o=- 1 1 ", "o=- 1 2 ", 1)

                offer = ng("offer", sdp=sdp_next(peers[0]), **options, **fields_a)
                answer = ng("answer", sdp=sdp_next(peers[4]), **options, **fields_a)
                assert_proof((relay_port(answer), relay_port(offer)) == call_a.ports,
                             "Reoferta trocou a porta local em vez de apenas o destino.")
                current = ng("query", **{"call-id": call_a.call_id})
                assert_proof(observed_session(current, call_a, [peers[0], peers[4]]) == created_a,
                             "Reoferta alterou a identidade do diálogo.")
            channel.sendall(b"release")

            unexpected = []
            deadline = time.monotonic() + 0.25
            for _ in batch:
                ready = select.select(peers, [], [], max(0, deadline - time.monotonic()))[0]
                if not ready:
                    break
                target = ready[0]
                data = receive(target, a_right)
                unexpected.append({"endpoint": peers.index(target), "ordinal": batch.index(data) if data in batch else None})
            result["stale_egress"] = unexpected

            for leg in (0, 1):
                data = frame(leg + 2, 20)
                send(peers[2 + leg], call_b.ports[leg], data)
                receive(peers[3 - leg], call_b.ports[1 - leg], data)
            assert_proof(observed_session(ng("query", **{"call-id": call_b.call_id}), call_b, peers[2:4]) == created_b,
                         "A sessão sobrevivente B mudou de geração ou tuplas.")
            if args.case == "reoffer":
                send(peers[0], a_left, frame(0, 20))
                receive(peers[4], a_right, frame(0, 20))
                send(peers[4], a_right, frame(1, 20))
                receive(peers[0], a_left, frame(1, 20))
                ng("delete", **{"call-id": call_a.call_id, "delete delay": 0})
            assert_proof(not select.select(peers, [], [], 0.1)[0], "RTP adicional fora do inventário.")
            ng("delete", **{"call-id": call_b.call_id, "delete delay": 0})
            assert_proof(not ng("list", limit=8)["calls"], "Restaram sessões no daemon.")
            signal.pidfd_send_signal(pidfd, signal.SIGTERM)
            assert_proof(process.wait(timeout=5) == 0 and not ng_socket_inodes(), "Teardown ou sanitizador falhou.")
            capture.send_signal(signal.SIGINT)
            assert_proof(capture.wait(timeout=5) == 0, "Encerramento inesperado da captura.")
            result["pcma_hops"] = capture_inventory(out / "wire.pcap", (out / "tcpdump.log").read_text(), expected)
            proof = re.compile(rf"^recvmmsg\({int(event[1])}<UDP:\[127\.0\.0\.1:{a_left}\]>.*MSG_DONTWAIT, NULL\)\s+=\s+6$")
            assert_proof(any(proof.search(line) for path in out.glob("syscall.*") for line in path.read_text().splitlines()),
                         "A barreira não foi vinculada ao recvmmsg de A no trace.")
            result["survivor_frames"] = 2
            assert_proof(not unexpected, "Houve egresso de quadros que já estavam no lote antes da mutação.")
        result["status"] = "PASS"
    except (OSError, ValueError, KeyError, OwnershipError, subprocess.SubprocessError) as exc:
        result["error"] = str(exc)
    (out / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return int(result["status"] != "PASS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--strace", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--outer-netns", required=True)
    parser.add_argument("--case", choices=("delete", "reoffer"), required=True)
    args = parser.parse_args()
    namespace = netns("self")
    assert_proof(os.getpid() == 1 and namespace != args.outer_netns, "A prova exige PID e rede privados.")
    require_loopback()
    require_no_default("ip")
    subprocess.run(["ip", "link", "set", "dev", "lo", "up"], check=True, timeout=2)
    runtime = args.runtime.resolve(strict=True)
    binary = (runtime / "bin" / "rtpengine").resolve(strict=True)
    assert_proof(binary.is_relative_to(runtime) and (runtime / "lib").is_dir(), "Runtime inválido.")
    args.out.mkdir(mode=0o700, exist_ok=False)
    return exercise(args, binary, namespace)


if __name__ == "__main__":
    raise SystemExit(main())
