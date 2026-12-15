"""Confira quatro sentidos PCMA de um piloto roteado, sem exportar áudio."""
import argparse
from collections import Counter, defaultdict
from hashlib import file_digest, sha256
import json
from pathlib import Path
import runpy
import struct
import subprocess

LEG = {
    ("192.168.56.10", "192.168.56.20"): ("uac_sbc", 20000, 20399, 440),
    ("192.168.56.30", "192.168.56.20"): ("uas_sbc", 20000, 20399, 880),
    ("192.168.56.20", "192.168.56.10"): ("sbc_uac", 21000, 21099, 880),
    ("192.168.56.20", "192.168.56.30"): ("sbc_uas", 22000, 22099, 440),
}
PYTHON_LAB = Path(__file__).resolve().parents[1]


def in_rtp_order(frames):
    first = next(iter(frames.values()))[0]
    return sorted(frames, key=lambda seq: (frames[seq][0] - first + (1 << 31)) % (1 << 32))


def verify(path, calls):
    command = ["tshark", "-n", "-r", str(path), "-Y", "udp.dstport >= 20000 && udp.dstport <= 22099",
               "-T", "fields", "-e", "ip.src", "-e", "ip.dst", "-e", "udp.dstport", "-e", "udp.payload"]
    streams = defaultdict(dict)
    samples = defaultdict(dict)
    first_flow = {}
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as reader:
        for line in reader.stdout:
            src, dst, port, payload = line.strip().split("\t")
            info = LEG.get((src, dst))
            if info is None:
                continue
            name, low, high, _ = info
            packet = bytes.fromhex(payload)
            if not low <= int(port) <= high or len(packet) != 172 or packet[0] != 0x80:
                continue
            if packet[1] & 0x7f != 8:
                continue
            seq, stamp, ssrc = struct.unpack_from("!HII", packet, 2)
            flow = (int(port), ssrc)
            frames = streams[name].setdefault(flow, {})
            if seq in frames:
                raise ValueError(f"duplicata RTP em {name}")
            frames[seq] = stamp, sha256(packet[12:]).digest()
            if first_flow.setdefault(name, flow) == flow:
                samples[name][seq] = packet[12:]
        if reader.wait():
            raise ValueError("tshark não conseguiu ler a captura")
    tone = runpy.run_path(str(PYTHON_LAB / "verify-mixed-cdr-rtp.py"))["check_tone"]
    fraction = runpy.run_path(str(PYTHON_LAB / "sipp/check-pcma-tones.py"))["tone_fraction"]
    report = {}
    digest_by_tone = defaultdict(Counter)
    digest_by_leg = defaultdict(Counter)
    for name, _, _, hz in LEG.values():
        if len(streams[name]) != calls:
            raise ValueError(f"{name}: {len(streams[name])} fluxos para {calls} chamadas")
        reordered = 0
        for frames in streams[name].values():
            order = in_rtp_order(frames)
            if len(frames) != 100:
                raise ValueError(f"{name}: {len(frames)} quadros no fluxo, esperados 100")
            for previous, current in zip(order, order[1:]):
                timestamp_delta = (frames[current][0] - frames[previous][0]) % (1 << 32)
                if (current - previous) % 65536 != 1 or timestamp_delta != 160:
                    raise ValueError(f"{name}: quebra de cadência RTP")
            reordered += list(frames) != order
            packet_hash = sha256(b"".join(frames[seq][1] for seq in order)).hexdigest()
            digest_by_tone[hz][packet_hash] += 1
            digest_by_leg[name][packet_hash] += 1
        reference = streams[name][first_flow[name]]
        audio = b"".join(samples[name][seq] for seq in in_rtp_order(reference))
        report[name] = {"fluxos": calls, "quadros": calls * 100, "fluxos_com_reordenacao": reordered,
                        "tom_amostrado": tone(audio, 8, hz, fraction)}
    for name, _, _, hz in LEG.values():
        reference = digest_by_tone[hz].most_common(1)[0][0]
        report[name]["fluxos_com_payload_divergente"] = calls - digest_by_leg[name][reference]
        report[name]["payload_sha256_referencia"] = reference
    with path.open("rb") as capture:
        report["sha256"] = file_digest(capture, "sha256").hexdigest()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("calls", type=int, choices=range(1, 481), metavar="CHAMADAS")
    args = parser.parse_args()
    try:
        report = verify(args.capture, args.calls)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        if any(report[name]["fluxos_com_payload_divergente"] for name, *_ in LEG.values()):
            parser.exit(1, "fluxos com payload divergente do tom de referência\n")
    except (RuntimeError, OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
