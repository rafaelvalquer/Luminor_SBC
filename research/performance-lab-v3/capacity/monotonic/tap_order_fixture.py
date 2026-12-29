"""Compara dois pontos de captura da mesma troca UDP causal em loopback.

Execute com a trava nativa e um novo namespace de rede. Exemplo no Linux de
laboratório, com diretório de evidências novo e CPUs efetivas em grupos SMT
distintos já reservados:

    parent_net=$(readlink /proc/self/ns/net)
    flock -n /dev/shm/luminor-native-profile-f.lock unshare --net \\
        python3 -B tap_order_fixture.py run "$out" --parent-net "$parent_net" \\
        --cpus "$ng_cpu" "$worker_cpu" "$collector_cpu"

Use o modo verify para recalcular os totais a partir do diretório de evidências.
"""

from contextlib import ExitStack
import argparse
import json
import multiprocessing as mp
import os
from pathlib import Path
import socket
import subprocess
import time

from canary import capture, digest, pcap_records, ready
from protocol_canary import control_records, index_records, parse_udp


NG = ("127.0.0.1", 22252)
ACK = ("127.0.0.1", 22300)
SBC = ("192.168.56.20", 5060)
PEER = ("192.168.56.10", 5060)
SELECTOR = ("--ng-port", str(NG[1]), "--marker-port", "31998")
MAX_ROUNDS = 4096


def token(index):
    return index.to_bytes(4, "big")


def now():
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC)


def responder(cpu, rounds, channel):
    os.sched_setaffinity(0, {cpu})
    with channel, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as ingress, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as egress:
        ingress.settimeout(2)
        ingress.bind(ACK)
        egress.bind(SBC)
        channel.send("ready")
        stamps = []
        for index in range(rounds):
            payload, peer = ingress.recvfrom(16)
            received = now()
            if peer != NG or payload != b"N" + token(index):
                raise ValueError("ACK sintético diferente do esperado")
            response = b"S" + payload[1:]
            start = now()
            egress.sendto(response, PEER)
            stamps.append([received, start, now()])
        channel.send(stamps)


def exchanges(ng_cpu, worker_cpu, rounds):
    context = mp.get_context("fork")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as ng, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
        ng.bind(NG)
        peer.bind(PEER)
        peer.settimeout(2)
        rx, tx = context.Pipe(duplex=False)
        with rx, tx:
            worker = context.Process(target=responder, args=(worker_cpu, rounds, tx))
            worker.start()
            tx.close()
            affinity = os.sched_getaffinity(0)
            try:
                if not rx.poll(3) or rx.recv() != "ready":
                    raise RuntimeError("worker UDP não ficou pronto")
                os.sched_setaffinity(0, {ng_cpu})
                stamps = []
                for index in range(rounds):
                    before = now()
                    ng.sendto(b"N" + token(index), ACK)
                    result, sender = peer.recvfrom(16)
                    confirmed = now()
                    if result != b"S" + token(index) or sender != SBC:
                        raise ValueError("resposta causal não confirmada pelo receptor")
                    stamps.append([before, confirmed])
                    # Não acumula chamadas e limita a cadência a uma troca por milissegundo.
                    time.sleep(0.001)
                if not rx.poll(3):
                    raise RuntimeError("worker UDP não entregou os timestamps")
                process = rx.recv()
                worker.join(3)
                if worker.exitcode != 0 or len(process) != rounds:
                    raise RuntimeError("worker UDP não encerrou ou não cobriu todos os pares")
                return [entry + reply for entry, reply in zip(stamps, process, strict=True)]
            finally:
                os.sched_setaffinity(0, affinity)
                if worker.is_alive():
                    worker.terminate()
                    worker.join(3)
                if worker.is_alive():
                    worker.kill()
                    worker.join()


def timing_by_payload(indexed, rounds):
    observed = {}
    for frame, (stamp, _) in indexed.items():
        packet = parse_udp(frame)
        payload = packet.payload
        if len(payload) != 5 or payload[:1] not in {b"N", b"S"}:
            raise ValueError("payload não pertence à fixture")
        endpoints = (packet.src, packet.sport), (packet.dst, packet.dport)
        expected = (NG, ACK) if payload[:1] == b"N" else (SBC, PEER)
        if endpoints != expected or int.from_bytes(payload[1:], "big") >= rounds or payload in observed:
            raise ValueError("tupla, sequência ou unicidade do payload inválida")
        observed[payload] = stamp
    if len(observed) != 2 * rounds:
        raise ValueError("faltam datagramas sintéticos")
    return observed


def summarize(values):
    ordered = sorted(values)
    return {
        "min_ns": ordered[0], "median_low_ns": ordered[(len(ordered) - 1) // 2], "max_ns": ordered[-1],
        "negative": sum(value < 0 for value in ordered), "ties": sum(value == 0 for value in ordered),
    }


def verify(directory):
    process = json.loads((directory / "process.json").read_text(encoding="ascii"))
    rounds = len(process)
    if not 1 <= rounds <= MAX_ROUNDS:
        raise ValueError("contagem de trocas inválida")
    if "0 packets dropped by kernel" not in (directory / "tcpdump.log").read_text().splitlines():
        raise ValueError("PCAP sem confirmação de zero descartes")
    sources = {
        "eth_p_ip": index_records(control_records(directory / "eth_p_ip.bin"), "ETH_P_IP", limit=rounds * 2),
        "eth_p_all": index_records(control_records(directory / "eth_p_all.bin"), "ETH_P_ALL", limit=rounds * 2),
        "pcap": index_records(pcap_records(directory / "wall.pcap", minimum=42, maximum=8192, full=True),
                              "PCAP", limit=rounds * 2),
    }
    if not sources["eth_p_ip"].keys() == sources["eth_p_all"].keys() == sources["pcap"].keys():
        raise ValueError("as três capturas não contêm as mesmas tramas byte a byte")
    stamps = {key: timing_by_payload(rows, rounds) for key, rows in sources.items()}
    deltas = {key: [] for key in stamps}
    # Somente os taps monotônicos compartilham o domínio de relógio do processo.
    process_deltas = ("recv_minus_ack_tap_ns", "sip_tap_minus_send_start_ns")
    by_tap = {key: {metric: [] for metric in process_deltas} for key in ("eth_p_ip", "eth_p_all")}
    causal = []
    for index, (ng_start, confirmed, received, send_start, send_end) in enumerate(process):
        if not ng_start <= received <= send_start <= send_end or send_start > confirmed:
            raise ValueError("a aplicação não comprovou ACK antes do envio da resposta")
        seq = token(index)
        causal.append(send_start - received)
        for key, rows in stamps.items():
            ack, sip = rows[b"N" + seq], rows[b"S" + seq]
            deltas[key].append(sip - ack)
            if key in by_tap:
                by_tap[key]["recv_minus_ack_tap_ns"].append(received - ack)
                by_tap[key]["sip_tap_minus_send_start_ns"].append(sip - send_start)
    only_specific_tap = sum(
        specific < 0 <= early and wall > 0
        for specific, early, wall in zip(deltas["eth_p_ip"], deltas["eth_p_all"], deltas["pcap"], strict=True)
    )
    return {
        "scope": "diagnostico_udp_causal_sem_sbc_sem_medicao_de_capacidade",
        "rounds": rounds,
        "matched_frames_per_source": 2 * rounds,
        "process_send_start_minus_ack_recv": summarize(causal),
        "sip_minus_ack_observed": {key: summarize(values) for key, values in deltas.items()},
        "tap_vs_process": {key: {metric: summarize(values) for metric, values in metrics.items()}
                           for key, metrics in by_tap.items()},
        "inversions_only_eth_p_ip": only_specific_tap,
        "input_sha256": {name: digest(directory / name)
                         for name in ("process.json", "eth_p_ip.bin", "eth_p_all.bin", "wall.pcap", "tcpdump.log")},
    }


def run(directory, parent_net, cpus, rounds):
    if (not parent_net.startswith("net:[") or parent_net == os.readlink("/proc/self/ns/net")
            or {name for _, name in socket.if_nameindex()} != {"lo"}):
        raise ValueError("execute em um namespace de rede novo com somente lo")
    if not 1 <= rounds <= MAX_ROUNDS:
        raise ValueError("contagem de trocas inválida")
    for family in ("-4", "-6"):
        if subprocess.check_output(["ip", family, "route", "show", "default"]).strip():
            raise ValueError("a fixture exige namespace sem rota padrão")
    if len(set(cpus)) != 3 or not set(cpus) <= os.sched_getaffinity(0):
        raise ValueError("emissor, worker e coletores exigem três CPUs efetivas distintas")
    siblings = [Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list").read_text().strip()
                for cpu in cpus]
    if len(set(siblings)) != 3:
        raise ValueError("as três CPUs não podem compartilhar grupos SMT expostos")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for address in (SBC[0], PEER[0]):
        subprocess.run(["ip", "address", "add", f"{address}/32", "dev", "lo"], check=True)

    directory.mkdir(mode=0o700)
    source = Path(__file__).with_name("socket_probe.c")
    probes = {key: directory / f"probe_{key}" for key in ("eth_p_ip", "eth_p_all")}
    compile_args = ["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-DCONTROL_ONLY"]
    subprocess.run([*compile_args, str(source), "-o", str(probes["eth_p_ip"])], check=True)
    subprocess.run([*compile_args, "-DEARLY_INGRESS_TAP_EXPERIMENT", str(source), "-o", str(probes["eth_p_all"])],
                   check=True)
    selectors = {subprocess.check_output([str(probe), *SELECTOR, "--print-filter"], text=True).strip()
                 for probe in probes.values()}
    if len(selectors) != 1:
        raise ValueError("seletores divergentes entre posições de captura")
    selector, = selectors
    ng_cpu, worker_cpu, collector_cpu = cpus
    affinity = os.sched_getaffinity(0)
    os.sched_setaffinity(0, {collector_cpu})
    try:
        with ExitStack() as stack:
            log_path = directory / "tcpdump.log"
            tcp = ["tcpdump", "-n", "-i", "lo", "-Q", "in", "-y", "EN10MB", "--immediate-mode", "-U",
                   "-s", "0", "-Z", "root", "-w", str(directory / "wall.pcap"), selector]
            wall = stack.enter_context(capture(tcp, subprocess.DEVNULL, stack.enter_context(log_path.open("xb"))))
            ready(wall, log_path, b"listening on lo")
            for key, probe in probes.items():
                log_path = directory / f"{key}.log"
                output = stack.enter_context((directory / f"{key}.bin").open("xb"))
                log = stack.enter_context(log_path.open("xb"))
                collector = stack.enter_context(capture([str(probe), *SELECTOR], output, log))
                ready(collector, log_path, b"ready\n")
            process = exchanges(ng_cpu, worker_cpu, rounds)
            (directory / "process.json").write_text(json.dumps(process) + "\n", encoding="ascii")
            time.sleep(0.1)
        report = verify(directory)
    finally:
        os.sched_setaffinity(0, affinity)
    report["environment"] = {
        "kernel": os.uname().release, "cpu_ng_worker_collectors": cpus, "guest_smt_groups": siblings,
        "selector": selector, "sensor_source_sha256": digest(source),
        "sensor_executable_sha256": {key: digest(probe) for key, probe in probes.items()},
    }
    (directory / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    execute = sub.add_parser("run")
    execute.add_argument("directory", type=Path)
    execute.add_argument("--parent-net", required=True)
    execute.add_argument("--cpus", nargs=3, type=int, metavar=("NG", "WORKER", "CAPTURE"), required=True)
    execute.add_argument("--rounds", type=int, default=256)
    audit = sub.add_parser("verify")
    audit.add_argument("directory", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "run":
        report = run(args.directory.resolve(), args.parent_net, args.cpus, args.rounds)
    else:
        report = verify(args.directory.resolve(strict=True))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
