"""Qualifica o gravador contínuo do controle no sandbox do pacote instalado."""
from collections import Counter
from contextlib import ExitStack
import json
from pathlib import Path
import runpy
import sys
import time


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path[:0] = [str(HERE.parent), str(REPO / "benchmarks/capacity-cps10/generator"),
               str(REPO / "research/performance-lab-v3/multi-instance")]

from audit_p4_rtp_headers import recorder_evidence
from docker_clock import digest, record_control, recording
from experiment import rtp_sample_offsets
from native_sipp_canary import audit_media
from rtp_analysis import _ipv4_udp, _iter_pcap


SAMPLE_CPU = 14
SAMPLE_DURATION = 1.2
SAMPLE_GUARD = 0.25
SAMPLE_DRAIN = 1.1
SAMPLE_BUFFER_KIB = 131_072
SAMPLE_PACKET_CAP = 2_000_000
SAMPLE_FILTER = "udp and not port 5060 and not port 15060 and not net 127.0.0.0/8"


def record_samples(root, stop, deadline):
    trigger = root / "sample-media-ready"
    while not trigger.is_file():
        if stop.is_file() or time.monotonic() >= deadline:
            raise RuntimeError("chamadas SIPp ausentes para os recortes")
        time.sleep(0.05)
    directory = root / "rtp-samples"
    directory.mkdir()
    duration = SAMPLE_DURATION + 2 * SAMPLE_GUARD
    origin = time.monotonic()
    captures = []
    for index, offset in enumerate(rtp_sample_offsets(11.0, duration, 3), 1):
        time.sleep(max(0, origin + offset - time.monotonic()))
        captures.append(record_sample(directory, index, drain=SAMPLE_DRAIN))
    return captures


def record_sample(directory, index, *, drain=0):
    pcap = directory / f"rtp-{index}.pcap"
    log_path = directory / f"rtp-{index}.log"
    argv = ["taskset", "-c", str(SAMPLE_CPU), "tcpdump", "-i", "lo", "-n", "-s", "256",
            "-Z", "root", "-B", str(SAMPLE_BUFFER_KIB), "-U", "-c", str(SAMPLE_PACKET_CAP),
            "-w", str(pcap), SAMPLE_FILTER]
    with log_path.open("xb") as log, recording(argv, None, log) as process:
        ready = time.monotonic() + 3
        while b"listening on lo" not in log_path.read_bytes():
            if process.poll() is not None or time.monotonic() >= ready:
                raise RuntimeError("tcpdump não confirmou prontidão para o recorte")
            time.sleep(0.02)
        started = time.time()
        time.sleep(SAMPLE_DURATION + 2 * SAMPLE_GUARD + drain)
        if process.poll() is not None:
            raise RuntimeError("recorte RTP encerrou antes do prazo")
    if b"0 packets dropped by kernel" not in log_path.read_bytes().splitlines():
        raise RuntimeError("recorte RTP sem contador final de zero descartes")
    return pcap, log_path, started + SAMPLE_GUARD, started + SAMPLE_GUARD + SAMPLE_DURATION


def record_load_samples(root, stop, deadline):
    window_file = root / "load-window.json"
    while not window_file.is_file():
        if stop.is_file():
            return []
        if time.monotonic() >= deadline:
            raise RuntimeError("janela sustentada ausente")
        time.sleep(0.05)
    plan = json.loads(window_file.read_bytes())
    if (plan["offsets"] != [1.0, 298.65, 596.3]
            or plan["sampling"] != {"payload_seconds": SAMPLE_DURATION, "guard_seconds": SAMPLE_GUARD,
                                    "packet_caps": [SAMPLE_PACKET_CAP] * 3, "buffer_kib": [SAMPLE_BUFFER_KIB] * 3}):
        raise RuntimeError("cronograma de recortes diverge do controle selado")
    directory = root / "rtp-samples"
    directory.mkdir()
    reports = []

    def preserve():
        status = "CAPTURED_PENDING_REPLAY" if len(reports) == 3 else "INTERRUPTED"
        (directory / "report.json").write_text(json.dumps({
            "status": status, "samples": reports}, indent=2) + "\n")
        return reports

    for index, offset in enumerate(plan["offsets"], 1):
        scheduled = plan["start_epoch"] + offset
        while time.time() < scheduled:
            if stop.is_file():
                return preserve()
            if time.monotonic() >= deadline:
                raise RuntimeError("campanha interrompida antes do recorte")
            time.sleep(min(0.05, max(0, scheduled - time.time())))
        pcap, log, start, end = record_sample(directory, index)
        if end > plan["end_epoch"]:
            raise RuntimeError("recorte fora da janela sustentada")
        reports.append({"capture_file": {"path": pcap.name, "sha256": digest(pcap), "bytes": pcap.stat().st_size},
                        "payload_window_epoch": [start, end], "capture_log_dropped": 0,
                        "capture_log_sha256": digest(log), "packet_cap": SAMPLE_PACKET_CAP,
                        "scheduled_epoch": scheduled})
        preserve()
    return reports


def sample_rtp(path, start, end):
    for at, frame, linktype in _iter_pcap(path, strict_records=True):
        if not start <= at <= end:
            continue
        packet = _ipv4_udp(frame, linktype)
        if packet and len(packet[4]) == 32 and packet[4][0] == 0x80 and packet[4][1] & 127 == 18:
            yield at, frame, packet[:4]


def verify_samples(captures, wire):
    _, _, _, continuous = recorder_evidence(wire)
    reports = []
    for pcap, log, start, end in captures:
        sample = Counter(sample_rtp(pcap, start, end))
        full = Counter(sample_rtp(continuous, start, end))
        flows = Counter(flow for _, _, flow in sample.elements())
        if sample != full or len(flows) != 16 or min(flows.values()) < 45:
            raise RuntimeError("recorte RTP sem correspondência integral ou mídia nos 16 sentidos por perna")
        reports.append({"payload_window_epoch": [start, end], "rtp_datagrams": sample.total(),
                        "flows": len(flows), "minimum_per_flow": min(flows.values()),
                        "pcap_sha256": digest(pcap), "log_sha256": digest(log), "drops": 0})
    return {"status": "PASS", "capture_cpu": SAMPLE_CPU, "buffer_kib": SAMPLE_BUFFER_KIB,
            "snaplen": 256, "packet_cap": SAMPLE_PACKET_CAP, "drain_seconds": SAMPLE_DRAIN,
            "samples": reports}


def verify(directory, marker_port, signaling, clock_directory=None):
    expected, hashes, _, pcap = recorder_evidence(directory)
    markers = []
    anchors = []
    media = 0
    records = 0
    last_timestamp = 0
    for at, frame, linktype in _iter_pcap(pcap, strict_records=True):
        records += 1
        if at < last_timestamp or len(frame) > 96:
            raise RuntimeError("registro contínuo fora de ordem ou acima do snaplen")
        last_timestamp = at
        packet = _ipv4_udp(frame, linktype)
        if packet is None:
            raise RuntimeError("registro contínuo sem datagrama UDP/IPv4 válido")
        src, dst, _, port, payload, _ = packet
        if src == dst == "127.0.0.1" and port == marker_port:
            markers.append((records, payload))
            anchors.append((at, frame))
        elif len(payload) >= 12 and payload[0] >> 6 == 2 and payload[1] & 127 == 18:
            media += 1
    if (records != expected or not media or
            markers != [(1, b"LUMINOR-P4-WIRE-BEGIN"), (records, b"LUMINOR-P4-WIRE-END")]):
        raise RuntimeError("marcadores, contagem ou RTP G.729 contínuo divergentes")
    replay = audit_media(pcap, json.loads(signaling.read_bytes()))
    proof = {"status": "PASS_NATIVE_WIRE_CANARY", "records": records, "g729_records": media,
            "markers": len(markers), "capture_drops": 0, "hashes": hashes,
            "calls_replayed": len(replay["rtp_pairs"]),
            "rtp_pairs": sum(sum(row.values()) for row in replay["rtp_pairs"].values()),
            "capacity_eligible": False}
    if clock_directory is not None:
        wall_anchors = []
        for at, frame, linktype in _iter_pcap(clock_directory / "wall.pcap", strict_records=True):
            packet = _ipv4_udp(frame, linktype)
            if packet and packet[0] == packet[1] == "127.0.0.1" and packet[3] == marker_port:
                wall_anchors.append((at, frame))
        if len(wall_anchors) != 2 or any(
            a_frame != b_frame or abs(a_time - b_time) > 2e-6
            for (a_time, a_frame), (b_time, b_frame) in zip(anchors, wall_anchors, strict=True)
        ):
            raise RuntimeError("marcadores de controle e de mídia divergentes")
        report = clock_directory / "protocol-report.json"
        audit = json.loads(report.read_bytes())
        if audit["status"] != "PASS" or audit["markers"][str(marker_port)]["count"] != 2:
            raise RuntimeError("relatório monotônico sem os dois marcadores")
        proof["clock_control"] = {"status": "PASS", "packets": audit["packets"],
                                  "report_sha256": digest(report), "shared_markers": 2}
    return proof


def main():
    recorder = runpy.run_path(str(HERE.parent / "docker-run.py"))
    root = Path("/proof")
    group = Path("/sys/fs/cgroup/luminoraux.slice/luminor-rc1-wire.service")
    ready = root / "wire-ready"
    stop = root / "wire-stop"
    load = sys.argv[1:] == ["--sustained"]
    clock = root / "clock-control" if load or sys.argv[1:] == ["--clock"] else None
    marker_port = recorder["MARKER_PORT"]
    with ExitStack() as stack:
        if clock is not None:
            stack.enter_context(record_control(4, marker_port, destination=clock,
                                               binary=Path("/run/luminor-rc1-native-clock")))
        result = stack.enter_context(recorder["record_wire"](
            1640, 600, True, clock_enabled=clock is not None, buffer_kib=131_072,
            compressed_root=root, cpu_set=group / "cpuset.cpus.effective",
        ))
        ready.touch(exist_ok=False)
        deadline = time.monotonic() + (1400 if load else 180)
        captures = []
        if load:
            captures = record_load_samples(root, stop, deadline)
        elif clock is not None:
            captures = record_samples(root, stop, deadline)
        while not stop.is_file():
            if time.monotonic() >= deadline:
                raise RuntimeError("canário excedeu a janela do gravador de cabeçalhos")
            time.sleep(0.1)
    if not result["complete"]:
        raise RuntimeError("gravador contínuo encerrou com erro ou descarte")
    if load:
        status = "CAPTURED_PENDING_REPLAY" if len(captures) == 3 else "INTERRUPTED"
        proof = {"status": status, "capacity_eligible": False}
        (root / "wire-canary.json").write_text(json.dumps(proof) + "\n")
        return
    if captures:
        samples = verify_samples(captures, root / "wire")
        (root / "rtp-samples" / "report.json").write_text(json.dumps(samples, indent=2) + "\n")
    proof = verify(root / "wire", marker_port, root / "sipp/signaling.json", clock)
    if captures:
        proof["payload_samples"] = samples
    with (root / "wire-canary.json").open("x") as output:
        json.dump(proof, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
