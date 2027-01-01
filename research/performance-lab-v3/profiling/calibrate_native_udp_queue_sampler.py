"""Mede custo e cobertura do sampler UDP em um namespace de rede isolado."""

import argparse
import json
from multiprocessing import get_context
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import time


def socket_holder(address, daemon, count, ready, done, seed_drops):
    sockets = []
    try:
        for host, port in [("127.0.0.1", daemon.ng_port)] + [
            (address, daemon.port_min + index) for index in range(count)
        ]:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sockets.append(sock)
            if seed_drops and host == address and port == daemon.port_min:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
            sock.bind((host, port))
        ready.send(True)
        done.wait(25)
    finally:
        ready.close()
        for sock in sockets:
            sock.close()


def calibrate(source, parent_namespace, *, socket_diag=False, focus_ng_port=None, seed_drops=False):
    if Path("/proc/self/ns/net").readlink() == Path(parent_namespace):
        raise ValueError("A calibração exige um namespace de rede descartável")
    interfaces = subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()
    if len(interfaces) != 1 or interfaces[0].split(":")[1].strip() != "lo":
        raise ValueError("A calibração exige apenas a interface loopback")

    sys.path.insert(0, str(source.resolve().parent))
    observer = runpy.run_path(str(source))
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    address = observer["SBC_IP"]
    subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)
    daemons = observer["capacity_layout"]([16, 18, 20, 22], 4, 2000, shards=4, rc1_ports=True).daemons

    count = 2000
    seed_count = 3
    context = get_context("fork")
    done = context.Event()
    children, relays = [], []
    udp_read_cpu_ns = 0
    udp_parse_cpu_ns = 0
    observe = observer["observe"]
    originals = observe.__globals__
    read_at, udp_rows = originals["read_at"], originals["udp_rows"]

    def measured_read(directory, name):
        nonlocal udp_read_cpu_ns
        start = time.process_time_ns()
        data = read_at(directory, name)
        if name == "net/udp":
            udp_read_cpu_ns += time.process_time_ns() - start
        return data

    def measured_parse(data, ports):
        nonlocal udp_parse_cpu_ns
        start = time.process_time_ns()
        rows = udp_rows(data, ports)
        udp_parse_cpu_ns += time.process_time_ns() - start
        return rows

    originals["read_at"] = measured_read
    originals["udp_rows"] = measured_parse
    try:
        for daemon in daemons:
            reader, writer = context.Pipe(duplex=False)
            child = context.Process(target=socket_holder, args=(address, daemon, count, writer, done, seed_drops))
            child.start()
            children.append(child)
            writer.close()
            with reader:
                if not reader.poll(5) or not reader.recv():
                    raise RuntimeError("A fixture não abriu o conjunto de sockets esperado")
            stat = Path(f"/proc/{child.pid}/stat").read_text().rsplit(")", 1)[1].split()
            relays.append(observer["Relay"](child.pid, int(stat[19]), daemon.ng_port,
                                             daemon.port_min, daemon.port_max))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            for daemon in daemons:
                for offset in range(seed_count):
                    sender.sendto(b"fixture-udp", (address, daemon.port_min + offset))
                if seed_drops:
                    for _ in range(128):
                        sender.sendto(b"fixture-udp", (address, daemon.port_min))
        if socket_diag:
            ports = {port: daemon.ng_port for daemon in daemons
                     for port in range(daemon.port_min, daemon.port_max + 1)}
            source_rows = observer["udp_rows"](Path("/proc/net/udp").read_text(), ports)
            if source_rows != observer["diag_rows"](ports):
                raise ValueError("SOCK_DIAG e /proc divergem em identidade ou fila dos sockets da fixture")
            if focus_ng_port is not None:
                focus = next(daemon for daemon in daemons if daemon.ng_port == focus_ng_port)
                expected = {inode: row for inode, row in source_rows[0].items()
                            if focus.port_min <= int(row.local.rsplit(":", 1)[-1], 16) <= focus.port_max}
                if (expected, 0) != observer["diag_rows"](ports, (focus.port_min, focus.port_max)):
                    raise ValueError("O filtro SOCK_DIAG não preservou o pool UDP selecionado")
        start_cpu = time.process_time_ns()
        start_wall = time.monotonic_ns()
        report = observe(relays, socket_diag=socket_diag, focus_ng_port=focus_ng_port)
        wall_ns = time.monotonic_ns() - start_wall
        cpu_ns = time.process_time_ns() - start_cpu
    finally:
        done.set()
        for child in children:
            child.join(2)
            if child.is_alive():
                child.terminate()
                child.join()

    if report["samples"] == 0 or any(item["stable_sockets"] != count for item in report["by_ng_port"].values()):
        raise ValueError("A calibração perdeu sockets estáveis")
    queue_samples = [item for sample in report["observations"] for item in sample["by_ng_port"].values()]
    if any(item["rx_nonzero_sockets"] != seed_count or (item["drops"] > 0) != seed_drops
           for item in queue_samples):
        raise ValueError("O sampler não observou as filas UDP locais esperadas")
    scans = sorted(sample["scan_ns"] for sample in report["observations"])
    return {
        "scope": "isolated_loopback_udp_queue_sampler_calibration",
        "socket_table_source": report["socket_table_source"],
        "focus_ng_port": report["focus_ng_port"],
        "sbc_capacity_eligible": False,
        "sockets_per_relay": count,
        "seeded_nonzero_rx_sockets_per_relay": seed_count,
        "seeded_drops": seed_drops,
        "minimum_observed_drops": min(item["drops"] for item in queue_samples),
        "interval_ms": report["interval_ns"] / 1e6,
        "samples": report["samples"],
        "missed_slots": report["missed_slots"],
        "max_gap_ms": report["max_gap_ns"] / 1e6,
        "p95_scan_ms": scans[(95 * len(scans) + 99) // 100 - 1] / 1e6,
        "max_scan_ms": report["max_scan_ns"] / 1e6,
        "observer_wall_ms_including_socket_ownership_checks": wall_ns / 1e6,
        "observer_cpu_ms": cpu_ns / 1e6,
        "observer_cpu_pct_of_one_core": round(100 * cpu_ns / wall_ns, 2),
        "udp_table_read_cpu_ms": udp_read_cpu_ns / 1e6,
        "udp_table_parse_cpu_ms": udp_parse_cpu_ns / 1e6,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sampler", type=Path)
    parser.add_argument("parent_namespace")
    parser.add_argument("--socket-diag", action="store_true")
    parser.add_argument("--focus-ng-port", choices=(22250, 22251, 22252, 22253), type=int)
    parser.add_argument("--seed-drops", action="store_true")
    args = parser.parse_args()
    print(json.dumps(calibrate(args.sampler, args.parent_namespace, socket_diag=args.socket_diag,
                               focus_ng_port=args.focus_ng_port, seed_drops=args.seed_drops), indent=2))
