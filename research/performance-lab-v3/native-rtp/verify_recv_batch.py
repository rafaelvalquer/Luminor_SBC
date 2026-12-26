#!/usr/bin/env python3
"""Confere a recepção serial e em lotes em RTPengine com NG e PCMA reais."""

import argparse
from collections import Counter
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "multi-instance"))
from verify_ng_deferred_cleanup import Daemon, OwnershipError, Session
from verify_ng_deferred_cleanup_wire import (
    FIRST_MEDIA, HOST, LAST_MEDIA, NG_PORT, PROOF_SET, bind_peer, describe,
    exchange, identity, netns, ng_socket_inodes, observed_session, relay_port,
    require_loopback, require_no_default,
)
from verify_p6_rtp_wire import assert_proof, binary_sha, capture_inventory, close_child, frame, start_capture


def wait_until(condition, detail):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(0.02)
    raise OwnershipError(detail)


def original_daemon(tracer, binary, namespace):
    def find():
        if tracer.poll() is not None:
            raise OwnershipError("O tracer encerrou antes da prontidão.")
        if not ng_socket_inodes():
            return None
        children = Path(f"/proc/{tracer.pid}/task/{tracer.pid}/children").read_text().split()
        for value in children:
            pid = int(value)
            if Path(f"/proc/{pid}/exe").resolve() == binary and netns(pid) == namespace:
                return Daemon(namespace, pid, identity(pid), NG_PORT, PROOF_SET)
        return None

    return wait_until(find, "Daemon rastreado sem identidade ou listener NG.")


def stop_confirmation(out, pid):
    marker = "--- stopped by SIGSTOP ---"
    traces = [out / f"syscall.{task.name}" for task in Path(f"/proc/{pid}/task").iterdir()]
    previous = {path: path.read_text().count(marker) if path.exists() else 0 for path in traces}

    def confirm():
        wait_until(lambda: all(path.exists() and path.read_text().count(marker) > old
                               for path, old in previous.items()),
                   "O daemon isolado não confirmou a pausa para preencher o lote ou mapear os TIDs.")

    return confirm


def syscall_histogram(output, active, ports):
    batch = Counter()
    requests = Counter()
    residual = Counter()
    media = Counter()
    port_pattern = re.compile(r"^recv(?:mmsg|msg)\(\d+<UDP:\[127\.0\.0\.1:(\d+)\]>")
    batch_pattern = re.compile(r",\s*(\d+), MSG_DONTWAIT, NULL\)\s+=\s+(-?\d+)")
    for path in sorted(output.glob("syscall.*")):
        for line in path.read_text().splitlines():
            if line.startswith("recvmmsg("):
                assert_proof(active, "Modo desligado executou recvmmsg.")
            port = port_pattern.match(line)
            if not port or int(port[1]) not in ports:
                continue
            port = int(port[1])
            if not active and line.startswith("recvmsg(") and re.search(r"\)\s+=\s+172(?:\s|$)", line):
                media[port] += 1
            if active and (match := batch_pattern.search(line)):
                limit, received = map(int, match.groups())
                assert_proof(1 <= limit <= 7 and received <= limit, "Lote acima do orçamento configurado.")
                if received > 0:
                    requests[limit] += 1
                    batch[received] += 1
                    media[port] += received
                if received < 0 and "EAGAIN" in line:
                    residual[limit] += 1
    assert_proof(media == Counter(dict(zip(ports, (12, 12, 18, 18), strict=True))),
                 f"O trace não conciliou os quadros das quatro portas: {dict(media)}.")
    assert_proof(not active or (max(batch, default=0) >= 2 and residual[1] > 0),
                 "O trace não demonstrou lote múltiplo e tentativa residual de um datagrama.")
    return {"media_by_port": dict(sorted(media.items())), "recvmmsg_positive": dict(sorted(batch.items())),
            "recvmmsg_requested_for_positive": dict(sorted(requests.items())), "recvmmsg_eagain": dict(sorted(residual.items()))}


def exercise(args, binary, namespace):
    out = args.out
    result = {"status": "FAIL", "mode": args.mode, "rtpengine_sha256": binary_sha(binary), "ng": []}
    expected = Counter()
    try:
        with ExitStack() as stack:
            capture = start_capture(stack, out, buffer_kib=32768, snapshot=16384)
            argv = [str(binary), "--config-file=none", "--foreground", "--log-stderr", "--interface=127.0.0.1",
                    f"--listen-ng={HOST}:{NG_PORT}", "--table=-1", f"--port-min={FIRST_MEDIA}",
                    f"--port-max={LAST_MEDIA}", "--num-threads=1", "--delete-delay=0", "--max-recv-iters=7"]
            if args.mode == "on":
                argv.append("--luminor-p6-recv-batch")
            result["argv"] = argv
            env = {key: value for key, value in os.environ.items() if not key.startswith("LD_")}
            env["LD_LIBRARY_PATH"] = str(binary.parent.parent / "lib")
            log = stack.enter_context((out / "rtpengine.log").open("xb"))
            tracer = subprocess.Popen([str(args.strace), "-qq", "-ff", "-yy", "-s", "0", "-e", "trace=recvmsg,recvmmsg",
                                       "-o", str(out / "syscall"), *argv], env=env, stdout=log, stderr=subprocess.STDOUT)
            stack.callback(close_child, tracer)
            owner = original_daemon(tracer, binary, namespace)
            pidfd = os.pidfd_open(owner.pid)
            stack.callback(os.close, pidfd)
            result["identity"] = {"pid": owner.pid, "start_ticks": owner.start_ticks, "netns": namespace}

            def ng(operation, accepted=True, **fields):
                assert_proof(tracer.poll() is None and identity(owner.pid) == owner.start_ticks,
                             "Mudou a identidade do daemon.")
                reply = exchange({"command": operation, **fields}, port=NG_PORT)
                result["ng"].append({"operation": operation, "fields": fields, "reply": reply})
                if accepted:
                    assert_proof(reply.get("result") == "ok", f"Operação NG recusada: {operation}.")
                return reply

            peers = [bind_peer(stack, HOST) for _ in range(4)]
            ports = []
            sessions = []
            assert_proof(ng("list", limit=8)["calls"] == [], "O daemon não iniciou vazio.")
            tracefs_event = None
            if args.tracefs:
                import recv_tracefs
                tracefs_event = stack.enter_context(
                    recv_tracefs.observe(owner.pid, namespace, args.tracefs, args.tid_helper, out,
                                         stop_confirmation(out, owner.pid)))
            for index in range(2):
                fields = {"call-id": f"p6-native-{index}", "from-tag": f"left-{index}"}
                tags = {**fields, "to-tag": f"right-{index}"}
                offer = ng("offer", sdp=describe(*peers[2 * index].getsockname()), flags=["trust address"], **fields)
                answer = ng("answer", sdp=describe(*peers[2 * index + 1].getsockname()), flags=["trust address"], **tags)
                routed = relay_port(answer), relay_port(offer)
                ports.extend(routed)
                session = Session(owner, fields["call-id"], index + 1, fields["from-tag"], tags["to-tag"], None, routed)
                creation = observed_session(ng("query", **{"call-id": session.call_id}), session, peers[2*index:2*index+2])
                sessions.append((session, creation))

            def burst(legs, start):
                sent = {leg: [frame(leg, i) for i in range(start, start + 6)] for leg in legs}
                confirm_stop = stop_confirmation(out, owner.pid)
                signal.pidfd_send_signal(pidfd, signal.SIGSTOP)
                try:
                    confirm_stop()
                    for leg, packets in sent.items():
                        for data in packets:
                            peers[leg].sendto(data, (HOST, ports[leg]))
                            expected[peers[leg].getsockname()[1], ports[leg], data] += 1
                            expected[ports[leg ^ 1], peers[leg ^ 1].getsockname()[1], data] += 1
                finally:
                    signal.pidfd_send_signal(pidfd, signal.SIGCONT)
                for leg, packets in sent.items():
                    for data in packets:
                        received, sender = peers[leg ^ 1].recvfrom(2048)
                        assert_proof((received, sender) == (data, (HOST, ports[leg ^ 1])), "RTP nativo divergente.")
                assert_proof(not select.select(peers, [], [], 0.05)[0], "RTP nativo duplicado ou entrega cruzada.")

            burst(range(4), 0)
            burst(range(4), 6)
            call_a = sessions[0][0].call_id
            ng("delete", **{"call-id": call_a, "delete delay": 0})
            absent = ng("query", accepted=False, **{"call-id": call_a})
            assert_proof(absent.get("error-reason") == "Unknown call-id", "A continua consultável após DELETE.")
            for leg in (0, 1):
                data = frame(leg, 12)
                peers[leg].sendto(data, (HOST, ports[leg]))
                expected[peers[leg].getsockname()[1], ports[leg], data] += 1
            assert_proof(not select.select(peers, [], [], 0.1)[0], "RTP entregue após DELETE de A.")
            burst((2, 3), 12)
            call_b, creation = sessions[1]
            reply = ng("query", **{"call-id": call_b.call_id})
            assert_proof(observed_session(reply, call_b, peers[2:]) == creation, "B mudou de geração ou tuplas.")
            ng("delete", **{"call-id": call_b.call_id, "delete delay": 0})
            assert_proof(ng("list", limit=8)["calls"] == [], "Há diálogos residuais.")
            if tracefs_event is not None:
                result["tracefs_recvmmsg"] = recv_tracefs.finish(owner.pid, tracefs_event, out)
            signal.pidfd_send_signal(pidfd, signal.SIGTERM)
            assert_proof(tracer.wait(timeout=5) == 0 and not ng_socket_inodes(), "Teardown nativo incompleto.")
            capture.send_signal(signal.SIGINT)
            assert_proof(capture.wait(timeout=5) == 0, "Encerramento da captura veio com erro.")
            result["pcma_hops"] = capture_inventory(out / "wire.pcap", (out / "tcpdump.log").read_text(), expected)
            result["syscalls"] = syscall_histogram(out, args.mode == "on", ports)
            if tracefs_event is not None:
                recv_tracefs.compare(result["syscalls"], result["tracefs_recvmmsg"])
            result["frames"] = {"both_active": 48, "survivor": 12, "after_delete_probes": 2}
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
    parser.add_argument("--mode", choices=("on", "off"), required=True)
    parser.add_argument("--tracefs", type=Path)
    parser.add_argument("--tid-helper", type=Path)
    args = parser.parse_args()
    if bool(args.tracefs) != bool(args.tid_helper):
        parser.error("--tracefs e --tid-helper são usados juntos")
    namespace = netns("self")
    assert_proof(os.getpid() == 1 and namespace != args.outer_netns, "A prova exige PID e rede privados.")
    require_loopback()
    require_no_default("ip")
    subprocess.run(["ip", "link", "set", "dev", "lo", "up"], check=True, timeout=2)
    runtime = args.runtime.resolve(strict=True)
    binary = (runtime / "bin" / "rtpengine").resolve(strict=True)
    assert_proof(binary.is_relative_to(runtime) and (runtime / "lib").is_dir(), "Runtime RTPengine inválido.")
    args.out.mkdir(mode=0o700, exist_ok=False)
    return exercise(args, binary, namespace)


if __name__ == "__main__":
    raise SystemExit(main())
