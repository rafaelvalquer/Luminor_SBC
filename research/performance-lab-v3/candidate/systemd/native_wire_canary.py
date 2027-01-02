"""Qualifica o gravador contínuo do controle no sandbox do pacote instalado."""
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
from docker_clock import digest, record_control
from native_sipp_canary import audit_media
from rtp_analysis import _ipv4_udp, _iter_pcap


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
    clock = root / "clock-control" if sys.argv[1:] == ["--clock"] else None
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
        deadline = time.monotonic() + 180
        while not stop.is_file():
            if time.monotonic() >= deadline:
                raise RuntimeError("canário excedeu a janela do gravador de cabeçalhos")
            time.sleep(0.1)
    if not result["complete"]:
        raise RuntimeError("gravador contínuo encerrou com erro ou descarte")
    proof = verify(root / "wire", marker_port, root / "sipp/signaling.json", clock)
    with (root / "wire-canary.json").open("x") as output:
        json.dump(proof, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
