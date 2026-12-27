"""Compara a captura monotônica do socket com tcpdump em loopback isolado."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import struct
import subprocess
import time
from contextlib import contextmanager

PORT = 39027
SNAP = 64
PACKETS = 16
PAYLOAD_OFFSET = 42
PAYLOAD_SIZE = 32
PCAP_MAGIC = {
    bytes.fromhex("d4c3b2a1"): ("<", 1000),
    bytes.fromhex("a1b2c3d4"): (">", 1000),
    bytes.fromhex("4d3cb2a1"): ("<", 1),
    bytes.fromhex("a1b23c4d"): (">", 1),
}


def payload(index):
    return b"LMRPROBE" + struct.pack("!I", index) + bytes(range(20))


def packet_index(frame, source_port):
    if (len(frame) < SNAP or frame[12:15] != b"\x08\x00\x45" or frame[23] != socket.IPPROTO_UDP
            or frame[26:34] != b"\x7f\x00\x00\x01" * 2):
        raise ValueError("datagrama Ethernet/IPv4 de loopback inválido")
    origin, target, udp_length = struct.unpack_from("!HHH", frame, 34)
    if (origin, target, udp_length) != (source_port, PORT, PAYLOAD_SIZE + 8):
        raise ValueError("tupla UDP ou comprimento inesperado")
    index = struct.unpack_from("!I", frame, PAYLOAD_OFFSET + 8)[0]
    if frame[PAYLOAD_OFFSET:SNAP] != payload(index)[:SNAP - PAYLOAD_OFFSET]:
        raise ValueError("identidade de datagrama inválida")
    return index


def pcap_records(path, *, minimum=SNAP, maximum=96, full=False):
    with path.open("rb") as pcap:
        try:
            endian, fraction_to_ns = PCAP_MAGIC[pcap.read(4)]
        except KeyError as error:
            raise ValueError("esperado um PCAP clássico") from error
        header = pcap.read(20)
        if len(header) != 20 or struct.unpack_from(endian + "I", header, 16)[0] != 1:
            raise ValueError("esperado DLT_EN10MB")
        while record := pcap.read(16):
            if len(record) != 16:
                raise ValueError("cabeçalho PCAP incompleto")
            seconds, fraction, captured, actual = struct.unpack(endian + "IIII", record)
            if (not minimum <= captured <= maximum or actual < captured or full and actual != captured
                    or fraction * fraction_to_ns >= 10**9):
                raise ValueError("comprimento ou timestamp PCAP inesperado")
            frame = pcap.read(captured)
            if len(frame) != captured:
                raise ValueError("datagrama PCAP incompleto")
            yield seconds * 10**9 + fraction * fraction_to_ns, frame


def monotonic_records(path, *, minimum=SNAP, maximum=SNAP):
    with path.open(encoding="ascii") as trace:
        if trace.readline().rstrip("\n") != "ready":
            raise ValueError("prova monotônica incompleta")
        for line in trace:
            if line == "dropped,0\n" and not trace.read(1):
                return
            if line.startswith("dropped,"):
                break
            timestamp, capture = line.split(",", 1)
            frame = bytes.fromhex(capture)
            if not minimum <= len(frame) <= maximum:
                raise ValueError("comprimento do datagrama monotônico incompatível")
            yield int(timestamp), frame
        raise ValueError("prova monotônica incompleta ou com descartes")


def verify(directory):
    evidence = json.loads((directory / "sender.json").read_bytes())
    sent, source_port = evidence["packets"], evidence["source_port"]
    log = (directory / "tcpdump.log").read_text(encoding="ascii")
    if "0 packets dropped by kernel" not in log.splitlines():
        raise ValueError("tcpdump sem estatística final ou com descartes")
    mono = list(monotonic_records(directory / "monotonic.log"))
    wall = list(pcap_records(directory / "wall.pcap"))
    if len(sent) != PACKETS or len(mono) != PACKETS or len(wall) != PACKETS:
        raise ValueError("a contagem de datagramas não fecha nas três fontes")
    wall_backsteps = 0
    offset_jumps = []
    previous_ns, previous_wall = 0, 0
    previous_offset = None
    for expected, (sender, mono_record, wall_record) in enumerate(zip(sent, mono, wall, strict=True)):
        ts, prefix = mono_record
        wall_ts, full_frame = wall_record
        if sender["index"] != expected or packet_index(prefix, source_port) != expected:
            raise ValueError("datagrama duplicado, ausente ou fora de ordem na captura monotônica")
        if (packet_index(full_frame, source_port) != expected or full_frame[:SNAP] != prefix
                or full_frame[PAYLOAD_OFFSET:PAYLOAD_OFFSET + PAYLOAD_SIZE] != payload(expected)):
            raise ValueError("as capturas divergem por tupla, ordem ou conteúdo")
        if ts <= previous_ns or not sender["before_ns"] <= ts <= sender["after_ns"]:
            raise ValueError("timestamp monotônico fora da ordem ou da janela confirmada pelo receptor")
        wall_backsteps += wall_ts < previous_wall
        previous_ns, previous_wall = ts, wall_ts
        offset = sender["before_realtime_ns"] - sender["before_ns"]
        if previous_offset is not None and abs(offset - previous_offset) >= 250_000:
            offset_jumps.append({"before_packet": expected, "change_ns": offset - previous_offset})
        previous_offset = offset
    paths = ["probe.json", "sender.json", "monotonic.log", "tcpdump.log", "wall.pcap"]
    hashes = {name: digest(directory / name) for name in paths}
    return {
        "status": "PASS",
        "packets": PACKETS,
        "snaplen_bpf": SNAP,
        "capture_realtime_backsteps": wall_backsteps,
        "sampled_realtime_offset_jumps": offset_jumps,
        "span_monotonic_ns": mono[-1][0] - mono[0][0],
        "inputs_sha256": hashes,
    }


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def capture(command, stdout, stderr):
    child = subprocess.Popen(command, stdout=stdout, stderr=stderr, env={**os.environ, "LC_ALL": "C"})
    try:
        yield child
    finally:
        if child.poll() is None:
            child.send_signal(signal.SIGINT)
        try:
            status = child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise RuntimeError(f"{command[0]} não encerrou")
        if status:
            raise RuntimeError(f"{command[0]} encerrou com status {status}")


def ready(child, log, marker):
    limit = time.monotonic() + 5
    while time.monotonic() < limit:
        if marker in log.read_bytes():
            return
        if child.poll() is not None:
            break
        time.sleep(0.01)
    raise RuntimeError(f"{log.name} não confirmou prontidão")


def run(directory, probe, spacing_ms):
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise ValueError("o canário exige namespace isolado e somente a interface lo")
    if not 0 <= spacing_ms <= 10000:
        raise ValueError("intervalo do canário fora da faixa de 0–10.000 ms")
    if any(directory.iterdir()):
        raise ValueError("o diretório de evidência precisa estar vazio")
    source = Path(__file__).with_name("socket_probe.c")
    (directory / "probe.json").write_text(json.dumps({
        "source_sha256": digest(source), "executable_sha256": digest(probe),
        "spacing_ms": spacing_ms,
    }, indent=2) + "\n", encoding="ascii")
    mono_log, tcp_log = directory / "monotonic.log", directory / "tcpdump.log"
    tcp = ["tcpdump", "-n", "-i", "lo", "-Q", "in", "-y", "EN10MB", "-U", "-s", "96",
           "-Z", "root", "-w", str(directory / "wall.pcap"), "udp", "dst", "port", str(PORT)]
    with (mono_log.open("xb") as mono, tcp_log.open("xb") as log,
          capture(tcp, subprocess.DEVNULL, log) as tcpdump, capture([str(probe)], mono, None) as filter_proc):
        ready(tcpdump, tcp_log, b"listening on lo")
        ready(filter_proc, mono_log, b"ready\n")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
            receiver.bind(("127.0.0.1", PORT))
            sender.bind(("127.0.0.1", 0))
            receiver.settimeout(2)
            records = []
            for index in range(PACKETS):
                frame = payload(index)
                before = time.monotonic_ns()
                before_realtime = time.time_ns()
                sender.sendto(frame, receiver.getsockname())
                received, source = receiver.recvfrom(PAYLOAD_SIZE + 1)
                after = time.monotonic_ns()
                if received != frame or source != sender.getsockname():
                    raise ValueError("o receptor não confirmou o datagrama enviado")
                records.append({"index": index, "before_ns": before, "before_realtime_ns": before_realtime,
                                "after_ns": after})
                if index < PACKETS - 1:
                    time.sleep(spacing_ms / 1000)
            (directory / "sender.json").write_text(json.dumps({
                "source_port": sender.getsockname()[1], "packets": records,
            }, indent=2) + "\n", encoding="ascii")
        time.sleep(0.25)
    return verify(directory)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    start = commands.add_parser("run")
    start.add_argument("directory", type=Path)
    start.add_argument("probe", type=Path)
    start.add_argument("--spacing-ms", type=int, default=20)
    replay = commands.add_parser("verify")
    replay.add_argument("directory", type=Path)
    args = cli.parse_args()
    try:
        if args.command == "run":
            result = run(args.directory.resolve(), args.probe.resolve(strict=True), args.spacing_ms)
        else:
            result = verify(args.directory)
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        cli.exit(1, f"{error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
